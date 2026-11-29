"""UC13 – Xây dựng lịch sạc thông minh với khung giờ 4 tiếng & mức độ ưu tiên."""
from data import mock_data as db
from services import audit_service, notification_service
from services.errors import INVALID_PARAMETERS, ServiceError

FOUR_HOUR_SLOTS = (
    "08:00-12:00",
    "12:00-16:00",
    "16:00-20:00",
    "20:00-24:00",
    "00:00-04:00",
    "04:00-08:00",
)
VALID_PRIORITIES = ("HIGH", "MEDIUM", "LOW")


def _defaultPriority(batteryLevel):
    level = int(batteryLevel or 0)
    if level < 25:
        return "HIGH"
    if level < 55:
        return "MEDIUM"
    return "LOW"


def _slotForWave(wave):
    base = FOUR_HOUR_SLOTS[wave % len(FOUR_HOUR_SLOTS)]
    dayOffset = wave // len(FOUR_HOUR_SLOTS)
    return base if dayOffset == 0 else f"{base} (+{dayOffset}d)"


def generateSchedule(hubId):
    """Xếp xe pin thấp lên trước, chia vào các cổng AVAILABLE theo khung 4 tiếng."""
    with db.DATA_LOCK:
        hub = db.getHub(hubId)
        if not hub:
            raise ServiceError("HUB_NOT_FOUND")
        ports = [p for p in db.CHARGING_PORTS if p["hubId"] == hubId and p["status"] == "AVAILABLE"]

        if not ports:
            return []
        vehicles = [v for v in db.VEHICLES if v["hubId"] == hubId and v["status"] in ["AVAILABLE", "CHARGING"]]
        vehicles.sort(key=lambda v: v["batteryLevel"])
        schedule = []
        for i, vehicle in enumerate(vehicles):
            port = ports[i % len(ports)]
            wave = i // len(ports)
            schedule.append({
                "id": f"REG-{len(db.CHARGING_REGISTRATIONS) + i + 1:04d}",
                "userId": None,
                "hubId": hubId,
                "portId": port["id"],
                "vehicleId": vehicle["id"],
                "timeSlot": _slotForWave(wave),
                "batteryLevel": vehicle["batteryLevel"],
                "priority": _defaultPriority(vehicle["batteryLevel"]),
                "status": "PENDING",
            })
        if not validateSchedule(schedule):
            raise ServiceError("INVALID_SCHEDULE")
        return schedule


def validateSchedule(schedule):
    """Không trùng cổng trong cùng khung giờ, không dùng cổng OUT_OF_ORDER."""
    with db.DATA_LOCK:
        usedPorts = set()
        for item in schedule:
            port = db.findById(db.CHARGING_PORTS, item["portId"])
            if not port:
                return False
            if port["status"] == "OUT_OF_ORDER":
                return False
            if port["status"] != "AVAILABLE":
                return False
            if item["hubId"] != port["hubId"]:
                return False
            if "priority" in item and item["priority"] not in VALID_PRIORITIES:
                return False
            key = (item["portId"], item["timeSlot"])
            if key in usedPorts:
                return False
            usedPorts.add(key)
        return True


def editSchedule(schedule, changes):
    """Áp dụng chỉnh sửa của Operator (cổng, khung giờ, mức ưu tiên) rồi validateSchedule lại."""
    with db.DATA_LOCK:
        updatedSchedule = [item.copy() for item in schedule]
        for change in changes:
            registrationId = change.get("id")
            registration = next((item for item in updatedSchedule if item["id"] == registrationId), None)
            if not registration:
                raise ServiceError("RESOURCE_NOT_FOUND")
            for field in ["portId", "timeSlot", "priority"]:
                if field in change:
                    value = change[field]
                    if field == "priority":
                        value = str(value or "MEDIUM").strip().upper()
                        if value not in VALID_PRIORITIES:
                            raise ServiceError(INVALID_PARAMETERS, "Mức độ ưu tiên phải là HIGH, MEDIUM hoặc LOW.")
                    registration[field] = value
        if not validateSchedule(updatedSchedule):
            raise ServiceError("INVALID_SCHEDULE")
        return updatedSchedule


def approveSchedule(operatorId, schedule):
    """Phê duyệt và gọi saveSchedule."""
    with db.DATA_LOCK:
        if not validateSchedule(schedule):
            raise ServiceError("INVALID_SCHEDULE")
        approvedSchedule = [item.copy() for item in schedule]
        for item in approvedSchedule:
            item["status"] = "APPROVED"
            if item.get("priority") not in VALID_PRIORITIES:
                item["priority"] = _defaultPriority(item.get("batteryLevel", 50))
        savedSchedule = saveSchedule(approvedSchedule)
        audit_service.record(
            operatorId,
            "APPROVE_CHARGING_SCHEDULE",
            savedSchedule[0]["hubId"] if savedSchedule else "",
            f"Operator {operatorId} approved charging schedule",
        )
    notification_service.notifyOperators(
        f"Đã duyệt {len(savedSchedule)} lịch sạc",
        f"Operator {operatorId} đã phê duyệt lịch sạc khung 4 tiếng.",
        notifType="SCHEDULE",
        details={"Số mục đã duyệt": len(savedSchedule), "Người duyệt": operatorId},
        titleEn=f"Approved {len(savedSchedule)} charging item(s)",
        summaryEn=f"Operator {operatorId} approved 4-hour charging schedule items.",
        detailsEn={"Approved Count": len(savedSchedule), "Approved By": operatorId},
    )
    db.saveState()
    return savedSchedule


def saveSchedule(schedule):
    """Lưu lịch đã duyệt (cập nhật nếu đã tồn tại cùng id) và ghi xuống state.json."""
    with db.DATA_LOCK:
        if not validateSchedule(schedule):
            raise ServiceError("INVALID_SCHEDULE")
        for item in schedule:
            if item["status"] != "APPROVED":
                raise ServiceError("INVALID_SCHEDULE")
        existingById = {r.get("id"): idx for idx, r in enumerate(db.CHARGING_REGISTRATIONS) if r.get("id")}
        for item in schedule:
            copyItem = item.copy()
            itemId = copyItem.get("id")
            if itemId in existingById:
                db.CHARGING_REGISTRATIONS[existingById[itemId]] = copyItem
            else:
                db.CHARGING_REGISTRATIONS.append(copyItem)
                if itemId:
                    existingById[itemId] = len(db.CHARGING_REGISTRATIONS) - 1
    db.saveState()
    return schedule


def getSavedSchedule(hubId):
    """Lấy lịch sạc đã lưu của Hub cùng danh sách cổng khả dụng."""
    with db.DATA_LOCK:
        hub = db.getHub(hubId)
        if not hub:
            raise ServiceError("HUB_NOT_FOUND")
        saved = []
        for r in db.CHARGING_REGISTRATIONS:
            if r.get("hubId") == hubId and r.get("status") == "APPROVED" and r.get("vehicleId"):
                copyItem = r.copy()
                if copyItem.get("priority") not in VALID_PRIORITIES:
                    copyItem["priority"] = _defaultPriority(copyItem.get("batteryLevel", 50))
                saved.append(copyItem)
        availablePorts = [
            p["id"] for p in db.CHARGING_PORTS
            if p.get("hubId") == hubId and p.get("status") == "AVAILABLE"
        ]
        return {"schedule": saved, "availablePorts": availablePorts}


def deleteSavedScheduleItem(operatorId, registrationId):
    """Xóa một mục lịch sạc đã lưu khỏi danh sách đăng ký của hệ thống."""
    with db.DATA_LOCK:
        before = len(db.CHARGING_REGISTRATIONS)
        db.CHARGING_REGISTRATIONS[:] = [
            r for r in db.CHARGING_REGISTRATIONS if r.get("id") != registrationId
        ]
        removed = len(db.CHARGING_REGISTRATIONS) < before
        if removed:
            audit_service.record(
                operatorId,
                "DELETE_CHARGING_SCHEDULE_ITEM",
                registrationId,
                f"Operator {operatorId} removed schedule item {registrationId}",
            )
    if removed:
        db.saveState()
    return removed
