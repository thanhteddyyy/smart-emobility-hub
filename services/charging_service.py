"""UC7 – Đăng ký sạc (Submission 3, mục 2.5)."""
import math
from datetime import datetime

from data import mock_data as db
from services import audit_service, notification_service
from services.errors import INVALID_PARAMETERS, NO_PORT_AVAILABLE, RESOURCE_NOT_FOUND, ServiceError


def _distanceKm(a, b):
    lat1, lng1, lat2, lng2 = map(math.radians, (a["lat"], a["lng"], b["lat"], b["lng"]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def registerCharging(userId, hubId, portId, timeSlot, batteryLevel):
    """Đăng ký cổng sạc tại Hub theo khung giờ. Trùng cổng/khung giờ hoặc cổng lỗi -> NO_PORT_AVAILABLE."""
    if not userId or not hubId or not portId or not timeSlot:
        raise ServiceError(INVALID_PARAMETERS, "Thiếu thông tin đăng ký sạc.")
    if not isinstance(batteryLevel, (int, float)) or isinstance(batteryLevel, bool) or not (0 <= batteryLevel <= 100):
        raise ServiceError(INVALID_PARAMETERS, "Mức pin phải nằm trong khoảng 0 đến 100.")
    try:
        slotText = str(timeSlot)
        if "T" in slotText:
            slotTime = datetime.fromisoformat(slotText.replace("Z", "+00:00"))
            if slotTime.tzinfo:
                slotTime = slotTime.replace(tzinfo=None)
            if slotTime < datetime.now():
                raise ServiceError(INVALID_PARAMETERS, "Không thể đăng ký sạc trong quá khứ.")
    except ValueError:
        raise ServiceError(INVALID_PARAMETERS, "Thời gian đăng ký sạc không hợp lệ.")

    hub = db.getHub(hubId)
    if not hub:
        raise ServiceError(RESOURCE_NOT_FOUND, "Không tìm thấy Hub.")

    with db.DATA_LOCK:
        port = next((p for p in db.portsOfHub(hubId) if p["id"] == portId), None)
        if not port or port["status"] != "AVAILABLE":
            raise ServiceError(NO_PORT_AVAILABLE, "Cổng sạc không khả dụng.")

        duplicate = any(
            reg.get("portId") == portId
            and reg.get("timeSlot") == timeSlot
            and reg.get("status") != "CANCELLED"
            for reg in db.CHARGING_REGISTRATIONS
        )
        if duplicate:
            raise ServiceError(NO_PORT_AVAILABLE, "Cổng sạc đã có người đăng ký trong khung giờ này.")

        registration = {
            "id": f"CHG-{len(db.CHARGING_REGISTRATIONS) + 1:03d}",
            "userId": userId,
            "hubId": hubId,
            "portId": portId,
            "timeSlot": timeSlot,
            "batteryLevel": int(batteryLevel),
            "priority": "HIGH" if int(batteryLevel) < 25 else "MEDIUM" if int(batteryLevel) < 55 else "LOW",
            "status": "ACTIVE",
            "createdAt": datetime.now().isoformat(timespec="seconds"),
        }
        db.CHARGING_REGISTRATIONS.append(registration)

    enHub = notification_service.hubNameEn(hubId, hub["name"])
    notification_service.notifyStudent(
        userId,
        f"Đăng ký sạc thành công ({portId})",
        f"Đã đặt cổng sạc {portId} tại {hub['name']} cho khung giờ {timeSlot}.",
        notifType="CHARGING",
        details={
            "Mã đăng ký": registration["id"],
            "Trạm": f"{hub['name']} ({hubId})",
            "Cổng sạc": portId,
            "Khung giờ": str(timeSlot),
            "Pin hiện tại": f"{int(batteryLevel)}%",
        },
        titleEn=f"Charging registered ({portId})",
        summaryEn=f"Booked charging port {portId} at {enHub} for {timeSlot}.",
        detailsEn={
            "Registration ID": registration["id"],
            "Hub": f"{enHub} ({hubId})",
            "Charging Port": portId,
            "Time Slot": str(timeSlot),
            "Battery": f"{int(batteryLevel)}%",
        },
    )
    notification_service.notifyOperators(
        f"Đăng ký sạc mới {registration['id']}",
        f"Sinh viên {userId} đăng ký cổng {portId} ({hub['name']}) khung {timeSlot}.",
        notifType="USER_REQUEST",
        details={
            "Mã": registration["id"],
            "Sinh viên": userId,
            "Cổng": portId,
            "Khung giờ": str(timeSlot),
        },
        titleEn=f"New charging booking {registration['id']}",
        summaryEn=f"Student {userId} booked port {portId} ({enHub}) for {timeSlot}.",
        detailsEn={
            "ID": registration["id"],
            "Student": userId,
            "Port": portId,
            "Time Slot": str(timeSlot),
        },
    )
    audit_service.record(userId, "REGISTER_CHARGING", registration["id"], f"hub={hubId} port={portId} slot={timeSlot}")
    db.saveState()
    return registration


def suggestNearestHubWithPort(hubId):
    """Trả Hub gần hubId nhất còn cổng sạc AVAILABLE, hoặc None."""
    originHub = db.getHub(hubId)
    if not originHub:
        raise ServiceError(RESOURCE_NOT_FOUND, "Không tìm thấy Hub.")

    candidates = [
        h for h in db.HUBS
        if h["id"] != hubId
        and h.get("status") == "ACTIVE"
        and any(p["status"] == "AVAILABLE" for p in db.portsOfHub(h["id"]))
    ]
    if not candidates:
        return None

    candidates.sort(key=lambda h: _distanceKm(originHub, h))
    return candidates[0]
