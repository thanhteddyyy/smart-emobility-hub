"""UC12 – Xử lý các sự cố (Submission 3, mục 2.10)."""
from data import mock_data as db
from services import audit_service, notification_service
from services.errors import INCIDENT_NOT_FOUND, INVALID_PARAMETERS, ServiceError

_STATUS_ORDER = {"OPEN": 0, "IN_PROGRESS": 1, "RESOLVED": 2}
_PRIORITY_ORDER = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
_STATUS_DISPLAY = {"OPEN": "Unchecked", "IN_PROGRESS": "In Progress", "RESOLVED": "Done"}


def _resolveResourceStatus(incident):
    resourceType = incident.get("resourceType")
    resourceId = incident.get("resourceId")
    if resourceType == "VEHICLE":
        res = db.getVehicle(resourceId)
        return res["status"] if res else "UNKNOWN"
    if resourceType == "CHARGING_PORT":
        res = db.findById(db.CHARGING_PORTS, resourceId)
        return res["status"] if res else "UNKNOWN"
    if resourceType == "HUB":
        res = db.getHub(resourceId)
        return res["status"] if res else "UNKNOWN"
    return "UNKNOWN"


def _enrichIncident(incident):
    hub = db.getHub(incident.get("hubId"))
    item = dict(incident)
    item["hubName"] = hub["name"] if hub else incident.get("hubId", "")
    item["location"] = f"{hub['area']} ({incident.get('resourceId')})" if hub else incident.get("resourceId", "")
    item["resourceStatus"] = _resolveResourceStatus(incident)
    item["displayStatus"] = _STATUS_DISPLAY.get(incident.get("status"), incident.get("status"))
    item.setdefault("reason", "")
    item.setdefault("fixingMethod", "")
    item.setdefault("updateDetails", "")
    return item


def getPrioritizedIncidents():
    """Sắp xếp sự cố chưa xử lý lên trước và theo độ ưu tiên HIGH -> MEDIUM -> LOW."""
    enriched = [_enrichIncident(inc) for inc in db.INCIDENTS]
    enriched.sort(key=lambda inc: (
        _STATUS_ORDER.get(inc.get("status"), 9),
        _PRIORITY_ORDER.get(inc.get("priority"), 9),
        inc.get("id", ""),
    ))
    return enriched


def getIncidentById(incidentId):
    """Lấy chi tiết một sự cố kèm trạng thái tài nguyên liên quan."""
    inc = db.findById(db.INCIDENTS, incidentId)
    if not inc:
        raise ServiceError(INCIDENT_NOT_FOUND, "Không tìm thấy sự cố.")
    return _enrichIncident(inc)


def handlePauseResource(operatorId, incidentId, reason, fixingMethod):
    """Tạm ngưng tài nguyên liên quan, chuyển sự cố -> IN_PROGRESS, hủy đặt chỗ chờ."""
    inc = db.findById(db.INCIDENTS, incidentId)
    if not inc:
        raise ServiceError(INCIDENT_NOT_FOUND, "Không tìm thấy sự cố.")

    with db.DATA_LOCK:
        inc["status"] = "IN_PROGRESS"
        inc["operator"] = operatorId
        inc["reason"] = reason
        inc["fixingMethod"] = fixingMethod

        resType = inc.get("resourceType")
        resId = inc.get("resourceId")
        if resType == "VEHICLE":
            vehicle = db.getVehicle(resId)
            if vehicle:
                vehicle["status"] = "MAINTENANCE"
        elif resType == "CHARGING_PORT":
            port = db.findById(db.CHARGING_PORTS, resId)
            if port:
                port["status"] = "OUT_OF_ORDER"
        elif resType == "HUB":
            hub = db.getHub(resId)
            if hub:
                hub["status"] = "OFFLINE"

        for booking in db.BOOKINGS:
            if booking.get("status") == "HOLDING" and (
                booking.get("vehicleId") == resId or booking.get("hubId") == resId
            ):
                booking["status"] = "CANCELLED"
                notification_service.notifyStudent(
                    booking.get("userId"),
                    f"Lượt đặt #{booking['id']} bị hủy do bảo trì",
                    f"Tài nguyên {resId} vừa tạm ngưng để xử lý sự cố {incidentId}.",
                    notifType="BOOKING",
                    details={"Mã đặt": booking["id"], "Tài nguyên": resId, "Sự cố": incidentId},
                )

    notification_service.notifyOperators(
        f"Tạm ngưng {resId} ({incidentId})",
        f"{operatorId} đã chuyển sự cố {incidentId} sang đang xử lý.",
        notifType="INCIDENT",
        details={"Sự cố": incidentId, "Tài nguyên": resId, "Lý do": reason},
        titleEn=f"Paused {resId} ({incidentId})",
        summaryEn=f"{operatorId} moved incident {incidentId} to In Progress.",
        detailsEn={"Incident": incidentId, "Resource": resId, "Reason": reason},
    )
    audit_service.record(operatorId, "HANDLE_INCIDENT", incidentId, f"Tạm ngưng {resType}:{resId}")
    db.saveState()
    return _enrichIncident(inc)


def completeIncident(
    operatorId,
    incidentId,
    resourceStatus="AVAILABLE",
    updateDetails="",
    incidentStatus=None,
    reason=None,
    fixingMethod=None,
):
    """Cập nhật tiến độ xử lý sự cố (Đang xử lý / Đã xử lý) và trạng thái tài nguyên (Bảo trì / Sẵn sàng / Khóa)."""
    inc = db.findById(db.INCIDENTS, incidentId)
    if not inc:
        raise ServiceError(INCIDENT_NOT_FOUND, "Không tìm thấy sự cố.")

    normalizedStatus = (resourceStatus or "AVAILABLE").strip().upper()
    normIncStatus = (incidentStatus or "").strip().upper()
    with db.DATA_LOCK:
        inc["operator"] = operatorId
        if updateDetails is not None:
            inc["updateDetails"] = updateDetails
        if reason is not None:
            inc["reason"] = reason
        if fixingMethod is not None:
            inc["fixingMethod"] = fixingMethod

        resType = inc.get("resourceType")
        resId = inc.get("resourceId")
        if normalizedStatus == "AVAILABLE":
            if resType == "VEHICLE":
                vehicle = db.getVehicle(resId)
                if vehicle:
                    vehicle["status"] = "AVAILABLE"
            elif resType == "CHARGING_PORT":
                port = db.findById(db.CHARGING_PORTS, resId)
                if port:
                    port["status"] = "AVAILABLE"
            elif resType == "HUB":
                hub = db.getHub(resId)
                if hub:
                    hub["status"] = "ACTIVE"
        elif normalizedStatus == "LOCKED":
            if resType == "VEHICLE":
                vehicle = db.getVehicle(resId)
                if vehicle:
                    vehicle["status"] = "LOCKED"
            elif resType == "CHARGING_PORT":
                port = db.findById(db.CHARGING_PORTS, resId)
                if port:
                    port["status"] = "OUT_OF_ORDER"
            elif resType == "HUB":
                hub = db.getHub(resId)
                if hub:
                    hub["status"] = "OFFLINE"
        else:
            if resType == "VEHICLE":
                vehicle = db.getVehicle(resId)
                if vehicle:
                    vehicle["status"] = "MAINTENANCE"
            elif resType == "CHARGING_PORT":
                port = db.findById(db.CHARGING_PORTS, resId)
                if port:
                    port["status"] = "OUT_OF_ORDER"
            elif resType == "HUB":
                hub = db.getHub(resId)
                if hub:
                    hub["status"] = "OFFLINE"

        if normalizedStatus != "AVAILABLE":
            for booking in db.BOOKINGS:
                if booking.get("status") == "HOLDING" and (
                    booking.get("vehicleId") == resId or booking.get("hubId") == resId
                ):
                    booking["status"] = "CANCELLED"
                    notification_service.notifyStudent(
                        booking.get("userId"),
                        f"Lượt đặt #{booking['id']} bị hủy do bảo trì",
                        f"Tài nguyên {resId} vừa chuyển sang {normalizedStatus}.",
                        notifType="BOOKING",
                        details={"Mã đặt": booking["id"], "Tài nguyên": resId, "Sự cố": incidentId},
                        titleEn=f"Booking #{booking['id']} cancelled for maintenance",
                        summaryEn=f"Resource {resId} changed to {normalizedStatus}.",
                        detailsEn={"Booking ID": booking["id"], "Resource": resId, "Incident": incidentId},
                    )

        if normIncStatus in ("IN_PROGRESS", "RESOLVED"):
            inc["status"] = normIncStatus
        else:
            inc["status"] = "RESOLVED" if normalizedStatus == "AVAILABLE" else "IN_PROGRESS"

    actionName = "RESOLVE_INCIDENT" if inc["status"] == "RESOLVED" else "UPDATE_INCIDENT"
    notification_service.notifyOperators(
        f"Cập nhật sự cố {incidentId}",
        f"{operatorId} đã cập nhật sự cố {incidentId} ({inc['status']}, tài nguyên -> {normalizedStatus}).",
        notifType="INCIDENT",
        details={"Sự cố": incidentId, "Tài nguyên": inc.get("resourceId"), "Tiến độ": inc["status"], "Trạng thái": normalizedStatus},
        titleEn=f"Updated incident {incidentId}",
        summaryEn=f"{operatorId} updated {incidentId} ({inc['status']}, resource -> {normalizedStatus}).",
        detailsEn={"Incident": incidentId, "Resource": inc.get("resourceId"), "Progress": inc["status"], "Status": normalizedStatus},
    )
    audit_service.record(
        operatorId,
        actionName,
        incidentId,
        f"Tiến độ={inc['status']} · Tài nguyên -> {normalizedStatus}",
    )
    db.saveState()
    return _enrichIncident(inc)


def updateIncidentPriority(operatorId, incidentId, priority):
    """Operator chỉnh mức độ ưu tiên (HIGH / MEDIUM / LOW) cho sự cố."""
    normPriority = (priority or "").strip().upper()
    if normPriority not in _PRIORITY_ORDER:
        raise ServiceError(INVALID_PARAMETERS, "Mức độ ưu tiên phải là HIGH, MEDIUM hoặc LOW.")

    with db.DATA_LOCK:
        inc = db.findById(db.INCIDENTS, incidentId)
        if not inc:
            raise ServiceError(INCIDENT_NOT_FOUND, "Không tìm thấy sự cố.")
        prevPriority = inc.get("priority", "MEDIUM")
        inc["priority"] = normPriority

    notification_service.notifyOperators(
        f"Đổi ưu tiên sự cố {incidentId}",
        f"{operatorId} đã đổi mức ưu tiên từ {prevPriority} sang {normPriority}.",
        notifType="INCIDENT",
        details={"Mã sự cố": incidentId, "Mức cũ": prevPriority, "Mức mới": normPriority},
        titleEn=f"Changed priority for {incidentId}",
        summaryEn=f"{operatorId} changed priority from {prevPriority} to {normPriority}.",
        detailsEn={"Incident ID": incidentId, "Previous Priority": prevPriority, "New Priority": normPriority},
    )
    audit_service.record(
        operatorId,
        "UPDATE_INCIDENT_PRIORITY",
        incidentId,
        f"{prevPriority} -> {normPriority}",
    )
    db.saveState()
    return _enrichIncident(inc)


def isolateDisconnectedHub(hubId):
    """Hub mất kết nối: status -> OFFLINE, hủy các đặt chỗ HOLDING liên quan (NFR05)."""
    hub = db.getHub(hubId)
    if not hub:
        raise ServiceError(INCIDENT_NOT_FOUND, "Không tìm thấy Hub.")
    with db.DATA_LOCK:
        hub["status"] = "OFFLINE"
        for booking in db.BOOKINGS:
            if booking.get("hubId") == hubId and booking.get("status") == "HOLDING":
                booking["status"] = "CANCELLED"
    audit_service.record("SYSTEM", "ISOLATE_HUB", hubId, "Cô lập Hub mất kết nối")
    db.saveState()
    return hub
