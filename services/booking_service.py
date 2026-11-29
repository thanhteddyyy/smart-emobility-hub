"""UC3 – Đặt xe, UC4 – Đặt chỗ đỗ (Submission 3, mục 2.3).

DEMO BẮT BUỘC – race condition: hai yêu cầu cùng đặt một xe, chỉ MỘT yêu cầu thành công.
Toàn bộ bước kiểm tra -> đổi trạng thái -> tạo booking được bọc trong `with db.DATA_LOCK:`.
Thử bằng: python scripts/race_demo.py
"""
from datetime import datetime, time, timedelta

import config
from data import mock_data as db
from services import audit_service, notification_service
from services.errors import (
    BOOKING_NOT_FOUND,
    HOLD_EXPIRED,
    HUB_FULL,
    INVALID_PARAMETERS,
    RESOURCE_NOT_FOUND,
    VEHICLE_CONFLICT,
    ServiceError,
)


def isBookingValid(booking):
    """UC3: Booking.isValid() – còn hạn giữ và chưa bị hủy. Hết hạn -> HOLD_EXPIRED (Hình 5)."""
    if not booking:
        raise ServiceError(BOOKING_NOT_FOUND, "Không tìm thấy lượt đặt.")
    if booking.get("status") in ("CANCELLED", "EXPIRED", "COMPLETED"):
        raise ServiceError(HOLD_EXPIRED, "Lượt đặt không còn hiệu lực.")
    expiresAt = booking.get("expiresAt")
    if expiresAt and datetime.now() > datetime.fromisoformat(expiresAt):
        with db.DATA_LOCK:
            booking["status"] = "EXPIRED"
            if booking.get("type") == "VEHICLE" and booking.get("vehicleId"):
                vehicle = db.getVehicle(booking["vehicleId"])
                if vehicle and vehicle["status"] == "RESERVED":
                    vehicle["status"] = "AVAILABLE"
            elif booking.get("type") == "PARKING" and booking.get("spotId"):
                spot = db.findById(db.PARKING_SPOTS, booking["spotId"])
                if spot and spot["status"] == "RESERVED":
                    spot["status"] = "FREE"
        db.saveState()
        raise ServiceError(HOLD_EXPIRED, "Đã hết thời gian giữ xe (15 phút).")
    return True


def bookVehicle(userId, vehicleId):
    """UC3: Xe không còn AVAILABLE -> ServiceError(VEHICLE_CONFLICT) (Hình 3).
    Thành công: xe -> RESERVED, thêm booking HOLDING với expiresAt = now + HOLD_TIME_MINUTES."""
    with db.DATA_LOCK:
        vehicle = db.getVehicle(vehicleId)
        if not vehicle:
            raise ServiceError(RESOURCE_NOT_FOUND, "Không tìm thấy phương tiện.")
        if vehicle["status"] != "AVAILABLE":
            raise ServiceError(VEHICLE_CONFLICT, "Xe vừa được người khác đặt hoặc không sẵn sàng.")

        now = datetime.now()
        vehicle["status"] = "RESERVED"
        vehicle["lastUpdatedAt"] = now.isoformat(timespec="seconds")

        booking = {
            "id": f"BK-{len(db.BOOKINGS) + 1:04d}",
            "type": "VEHICLE",
            "userId": userId,
            "vehicleId": vehicle["id"],
            "hubId": vehicle["hubId"],
            "status": "HOLDING",
            "createdAt": now.isoformat(timespec="seconds"),
            "expiresAt": (now + timedelta(minutes=config.HOLD_TIME_MINUTES)).isoformat(timespec="seconds"),
        }
        db.BOOKINGS.append(booking)
        hub = db.getHub(vehicle["hubId"])
        hubName = hub["name"] if hub else vehicle["hubId"]

    enHub = notification_service.hubNameEn(vehicle["hubId"], hubName)
    notification_service.notifyStudent(
        userId,
        f"Đặt xe {vehicle['id']} thành công",
        f"Xe được giữ trong {config.HOLD_TIME_MINUTES} phút tại {hubName}.",
        notifType="BOOKING",
        details={
            "Mã đặt xe": booking["id"],
            "Phương tiện": f"{vehicle['id']} ({vehicle.get('model', '')})",
            "Trạm": f"{hubName} ({vehicle['hubId']})",
            "Giữ chỗ đến": booking["expiresAt"],
        },
        titleEn=f"Booked vehicle {vehicle['id']}",
        summaryEn=f"Vehicle reserved for {config.HOLD_TIME_MINUTES} minutes at {enHub}.",
        detailsEn={
            "Booking ID": booking["id"],
            "Vehicle": f"{vehicle['id']} ({vehicle.get('model', '')})",
            "Hub": f"{enHub} ({vehicle['hubId']})",
            "Hold until": booking["expiresAt"],
        },
    )
    notification_service.notifyOperators(
        f"Yêu cầu đặt xe mới {booking['id']}",
        f"Sinh viên {userId} đã đặt xe {vehicle['id']} tại {hubName}.",
        notifType="USER_REQUEST",
        details={
            "Mã đặt": booking["id"],
            "Sinh viên": userId,
            "Xe": vehicle["id"],
            "Trạm": hubName,
        },
        titleEn=f"New vehicle booking {booking['id']}",
        summaryEn=f"Student {userId} booked {vehicle['id']} at {enHub}.",
        detailsEn={
            "Booking ID": booking["id"],
            "Student": userId,
            "Vehicle": vehicle["id"],
            "Hub": enHub,
        },
    )
    audit_service.record(userId, "BOOK_VEHICLE", booking["id"], f"vehicle={vehicle['id']} hub={vehicle['hubId']}")
    db.saveState()
    return booking


def bookParking(userId, hubId, timeSlot):
    """UC4: Hub hết chỗ FREE -> ServiceError(HUB_FULL) (Hình 4)."""
    if not timeSlot:
        raise ServiceError(INVALID_PARAMETERS, "Thiếu thời gian đặt chỗ.")
    try:
        slotText = str(timeSlot).strip()
        if len(slotText) == 5 and slotText[2] == ":":
            datetime.strptime(slotText, "%H:%M")
            slotTime = None
        else:
            slotTime = datetime.fromisoformat(slotText.replace("Z", "+00:00"))
        if slotTime is not None and slotTime.tzinfo:
            slotTime = slotTime.astimezone().replace(tzinfo=None)
        if slotTime is not None and slotTime < datetime.now():
            raise ServiceError(INVALID_PARAMETERS, "Không thể đặt chỗ trong quá khứ.")
    except ValueError:
        raise ServiceError(INVALID_PARAMETERS, "Thời gian đặt chỗ không hợp lệ.")
    with db.DATA_LOCK:

        hub = db.getHub(hubId)
        if not hub or hub["status"] != "ACTIVE":
            raise ServiceError(RESOURCE_NOT_FOUND, "Không tìm thấy Hub đang hoạt động.")

        freeSpot = next((s for s in db.spotsOfHub(hubId) if s["status"] == "FREE"), None)
        if not freeSpot:
            raise ServiceError(HUB_FULL, "Trạm hiện đã hết chỗ đỗ xe trống.")

        now = datetime.now()
        freeSpot["status"] = "RESERVED"

        booking = {
            "id": f"BK-{len(db.BOOKINGS) + 1:04d}",
            "type": "PARKING",
            "userId": userId,
            "hubId": hubId,
            "spotId": freeSpot["id"],
            "timeSlot": timeSlot,
            "status": "HOLDING",
            "createdAt": now.isoformat(timespec="seconds"),
            "expiresAt": (now + timedelta(minutes=config.HOLD_TIME_MINUTES)).isoformat(timespec="seconds"),
        }
        db.BOOKINGS.append(booking)

    enHub = notification_service.hubNameEn(hubId, hub["name"])
    notification_service.notifyStudent(
        userId,
        f"Đặt chỗ đỗ {freeSpot['id']} thành công",
        f"Chỗ đỗ tại {hub['name']} sẵn sàng cho khung giờ {timeSlot}.",
        notifType="BOOKING",
        details={
            "Mã đặt chỗ": booking["id"],
            "Vị trí": freeSpot["id"],
            "Trạm": f"{hub['name']} ({hubId})",
            "Thời gian": str(timeSlot),
        },
        titleEn=f"Reserved parking spot {freeSpot['id']}",
        summaryEn=f"Spot at {enHub} reserved for {timeSlot}.",
        detailsEn={
            "Booking ID": booking["id"],
            "Spot": freeSpot["id"],
            "Hub": f"{enHub} ({hubId})",
            "Time": str(timeSlot),
        },
    )
    notification_service.notifyOperators(
        f"Yêu cầu đặt chỗ đỗ {booking['id']}",
        f"Sinh viên {userId} đặt chỗ {freeSpot['id']} tại {hub['name']}.",
        notifType="USER_REQUEST",
        details={"Mã đặt": booking["id"], "Sinh viên": userId, "Chỗ đỗ": freeSpot["id"], "Trạm": hub["name"]},
        titleEn=f"New parking reservation {booking['id']}",
        summaryEn=f"Student {userId} reserved spot {freeSpot['id']} at {enHub}.",
        detailsEn={"Booking ID": booking["id"], "Student": userId, "Spot": freeSpot["id"], "Hub": enHub},
    )
    audit_service.record(userId, "BOOK_PARKING", booking["id"], f"hub={hubId} spot={freeSpot['id']} slot={timeSlot}")
    db.saveState()
    return booking


def cancelBooking(userId, bookingId):
    """UC3/UC4: Hủy booking, trả tài nguyên về trạng thái trống."""
    with db.DATA_LOCK:
        booking = next(
            (b for b in db.BOOKINGS if b["id"] == bookingId and b["userId"] == userId),
            None,
        )
        if not booking:
            raise ServiceError(BOOKING_NOT_FOUND, "Không tìm thấy lượt đặt.")

        if booking["status"] == "HOLDING":
            if booking.get("type") == "VEHICLE" and booking.get("vehicleId"):
                vehicle = db.getVehicle(booking["vehicleId"])
                if vehicle and vehicle["status"] == "RESERVED":
                    vehicle["status"] = "AVAILABLE"
                    vehicle["lastUpdatedAt"] = datetime.now().isoformat(timespec="seconds")
            elif booking.get("type") == "PARKING" and booking.get("spotId"):
                spot = db.findById(db.PARKING_SPOTS, booking["spotId"])
                if spot and spot["status"] == "RESERVED":
                    spot["status"] = "FREE"

        booking["status"] = "CANCELLED"

    notification_service.notifyStudent(
        userId,
        f"Đã hủy lượt đặt #{bookingId}",
        "Lượt đặt của bạn đã được hủy và tài nguyên đã được giải phóng.",
        notifType="BOOKING",
        details={"Mã đặt": bookingId, "Trạng thái": "CANCELLED"},
        titleEn=f"Cancelled booking #{bookingId}",
        summaryEn="Your booking was cancelled and the resource has been released.",
        detailsEn={"Booking ID": bookingId, "Status": "CANCELLED"},
    )
    audit_service.record(userId, "CANCEL_BOOKING", bookingId)
    db.saveState()
    return booking
