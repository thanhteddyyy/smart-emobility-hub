"""Dịch vụ Thông báo (Chuông User/Operator) và Yêu cầu từ Sinh viên (hỗ trợ song ngữ VN/EN)."""
from datetime import datetime

from data import mock_data as db
from services import audit_service
from services.errors import INVALID_PARAMETERS, RESOURCE_NOT_FOUND, ServiceError

_VALID_REQUEST_CATEGORIES = ("SUPPORT", "VEHICLE", "CHARGING", "PARKING", "OTHER")
_VALID_REQUEST_STATUSES = ("OPEN", "IN_PROGRESS", "RESOLVED")
_EN_HUB_NAMES = {
    "H1": "VNU-HCM Metro Station",
    "H2": "Dorm A",
    "H3": "Dorm B",
    "H4": "HCMUT Campus 2",
    "H5": "Student Cultural House",
}


def hubNameEn(hubId, fallback=""):
    return _EN_HUB_NAMES.get(hubId, fallback or hubId or "All Network")


def _nextNotificationId():
    maxNum = 0
    for item in db.NOTIFICATIONS:
        nid = str(item.get("id", ""))
        if nid.startswith("NTF-") and nid[4:].isdigit():
            maxNum = max(maxNum, int(nid[4:]))
    return f"NTF-{max(maxNum, len(db.NOTIFICATIONS)) + 1:04d}"


def _nextRequestId():
    maxNum = 0
    for item in db.USER_REQUESTS:
        rid = str(item.get("id", ""))
        if rid.startswith("REQ-") and rid[4:].isdigit():
            maxNum = max(maxNum, int(rid[4:]))
    return f"REQ-{max(maxNum, len(db.USER_REQUESTS)) + 1:03d}"


def _addNotification(
    audience,
    targetUserId,
    notifType,
    title,
    summary,
    details=None,
    titleEn=None,
    summaryEn=None,
    detailsEn=None,
):
    entry = {
        "id": _nextNotificationId(),
        "audience": audience,
        "targetUserId": targetUserId,
        "type": notifType,
        "title": title,
        "titleEn": titleEn or title,
        "summary": summary,
        "summaryEn": summaryEn or summary,
        "details": details or {},
        "detailsEn": detailsEn or details or {},
        "isRead": False,
        "createdAt": datetime.now().isoformat(timespec="seconds"),
    }
    with db.DATA_LOCK:
        db.NOTIFICATIONS.append(entry)
    return entry


def notifyStudent(
    userId,
    title,
    summary,
    notifType="SYSTEM",
    details=None,
    titleEn=None,
    summaryEn=None,
    detailsEn=None,
):
    """Gửi thông báo song ngữ tới một sinh viên cụ thể."""
    if not userId:
        return None
    return _addNotification(
        "STUDENT", userId, notifType, title, summary, details,
        titleEn=titleEn, summaryEn=summaryEn, detailsEn=detailsEn,
    )


def notifyOperators(
    title,
    summary,
    notifType="SYSTEM",
    details=None,
    titleEn=None,
    summaryEn=None,
    detailsEn=None,
):
    """Gửi thông báo song ngữ tới Đơn vị vận hành (Operator)."""
    return _addNotification(
        "OPERATOR", None, notifType, title, summary, details,
        titleEn=titleEn, summaryEn=summaryEn, detailsEn=detailsEn,
    )


def _matchesUser(notif, user):
    if not user:
        return False
    role = user.get("role")
    if role == "OPERATOR":
        return notif.get("audience") == "OPERATOR"
    if role == "STUDENT":
        return notif.get("audience") == "STUDENT" and notif.get("targetUserId") in (None, user.get("id"))
    return False


def getNotifications(user, limit=30):
    """Lấy danh sách thông báo của người dùng hiện tại (mới nhất lên đầu)."""
    if not user:
        return {"items": [], "unreadCount": 0}
    with db.DATA_LOCK:
        matched = [dict(n) for n in db.NOTIFICATIONS if _matchesUser(n, user)]
    matched.sort(key=lambda n: (n.get("createdAt", ""), n.get("id", "")), reverse=True)
    unreadCount = sum(1 for n in matched if not n.get("isRead"))
    if limit is not None:
        matched = matched[:limit]
    return {"items": matched, "unreadCount": unreadCount}


def markRead(user, notifId):
    """Đánh dấu một thông báo đã đọc."""
    with db.DATA_LOCK:
        target = next(
            (n for n in db.NOTIFICATIONS if n.get("id") == notifId and _matchesUser(n, user)),
            None,
        )
        if not target:
            raise ServiceError(RESOURCE_NOT_FOUND, "Không tìm thấy thông báo.")
        target["isRead"] = True
        result = dict(target)
    db.saveState()
    return result


def markAllRead(user):
    """Đánh dấu tất cả thông báo của user đã đọc."""
    updated = 0
    with db.DATA_LOCK:
        for n in db.NOTIFICATIONS:
            if _matchesUser(n, user) and not n.get("isRead"):
                n["isRead"] = True
                updated += 1
    if updated:
        db.saveState()
    return updated


def createStudentRequest(user, hubId, category, message):
    """Sinh viên gửi yêu cầu hỗ trợ / phản hồi tới Đơn vị vận hành."""
    if not user:
        raise ServiceError(INVALID_PARAMETERS, "Cần đăng nhập để gửi yêu cầu.")
    cleanMsg = (message or "").strip()
    if len(cleanMsg) < 3:
        raise ServiceError(INVALID_PARAMETERS, "Vui lòng nhập nội dung yêu cầu (tối thiểu 3 ký tự).")
    cleanCat = (category or "SUPPORT").strip().upper()
    if cleanCat not in _VALID_REQUEST_CATEGORIES:
        cleanCat = "SUPPORT"

    hub = db.getHub(hubId) if hubId else None
    hubName = hub["name"] if hub else "Toàn mạng lưới"
    enHub = hubNameEn(hub["id"], hubName) if hub else "All Network"

    with db.DATA_LOCK:
        req = {
            "id": _nextRequestId(),
            "userId": user["id"],
            "userName": user.get("name") or user["id"],
            "userEmail": user.get("email") or "",
            "hubId": hub["id"] if hub else "",
            "category": cleanCat,
            "message": cleanMsg,
            "messageEn": cleanMsg,
            "status": "OPEN",
            "operatorReply": "",
            "operatorReplyEn": "",
            "createdAt": datetime.now().isoformat(timespec="seconds"),
        }
        db.USER_REQUESTS.append(req)

    notifyOperators(
        f"Yêu cầu mới #{req['id']} từ {req['userName']}",
        cleanMsg,
        notifType="USER_REQUEST",
        details={
            "Mã yêu cầu": req["id"],
            "Sinh viên": req["userName"],
            "Trạm": f"{hubName} ({hub['id']})" if hub else hubName,
            "Phân loại": cleanCat,
        },
        titleEn=f"New request #{req['id']} from {req['userName']}",
        summaryEn=cleanMsg,
        detailsEn={
            "Request ID": req["id"],
            "Student": req["userName"],
            "Hub": f"{enHub} ({hub['id']})" if hub else enHub,
            "Category": cleanCat,
        },
    )
    notifyStudent(
        user["id"],
        f"Đã gửi yêu cầu #{req['id']}",
        f"Hệ thống đã tiếp nhận yêu cầu tại {hubName}.",
        notifType="REQUEST_SENT",
        details={
            "Mã yêu cầu": req["id"],
            "Trạm": f"{hubName} ({hub['id']})" if hub else hubName,
            "Phân loại": cleanCat,
            "Nội dung": cleanMsg,
        },
        titleEn=f"Submitted request #{req['id']}",
        summaryEn=f"Your request for {enHub} has been received.",
        detailsEn={
            "Request ID": req["id"],
            "Hub": f"{enHub} ({hub['id']})" if hub else enHub,
            "Category": cleanCat,
            "Message": cleanMsg,
        },
    )
    audit_service.record(user["id"], "CREATE_USER_REQUEST", req["id"], cleanMsg)
    db.saveState()
    return req


def listStudentRequests(userId):
    """Danh sách yêu cầu hỗ trợ mà sinh viên đã gửi."""
    with db.DATA_LOCK:
        hubNameById = {h["id"]: h["name"] for h in db.HUBS}
        items = [dict(r) for r in db.USER_REQUESTS if r.get("userId") == userId]
    for item in items:
        hid = item.get("hubId")
        item["hubName"] = hubNameById.get(hid, "Toàn mạng lưới" if not hid else hid)
        item["hubNameEn"] = hubNameEn(hid, item["hubName"])
    items.sort(key=lambda r: (r.get("createdAt", ""), r.get("id", "")), reverse=True)
    return items


def listOperatorUserRequests(limit=None):
    """Tổng hợp tất cả yêu cầu từ Sinh viên (Yêu cầu hỗ trợ + Đặt xe/chỗ + Đăng ký sạc)."""
    with db.DATA_LOCK:
        usersById = {u["id"]: u for u in db.USERS}
        hubsById = {h["id"]: h["name"] for h in db.HUBS}
        combined = []

        for r in db.USER_REQUESTS:
            u = usersById.get(r.get("userId"), {})
            hid = r.get("hubId") or ""
            hVi = hubsById.get(hid, "Toàn mạng lưới" if not hid else hid)
            combined.append({
                "id": r["id"],
                "kind": "SUPPORT",
                "category": r.get("category", "SUPPORT"),
                "userId": r.get("userId"),
                "userName": r.get("userName") or u.get("name") or r.get("userId") or "Sinh viên",
                "userEmail": r.get("userEmail") or u.get("email") or "",
                "hubId": hid,
                "hubName": hVi,
                "hubNameEn": hubNameEn(hid, hVi),
                "summary": r.get("message", ""),
                "summaryEn": r.get("messageEn") or r.get("message", ""),
                "status": r.get("status", "OPEN"),
                "operatorReply": r.get("operatorReply", ""),
                "operatorReplyEn": r.get("operatorReplyEn") or r.get("operatorReply", ""),
                "repliedBy": r.get("repliedBy", ""),
                "createdAt": r.get("createdAt", ""),
                "details": {
                    "Phân loại": r.get("category", "SUPPORT"),
                    "Trạm": hVi,
                    "Nội dung": r.get("message", ""),
                },
            })

        for b in db.BOOKINGS:
            u = usersById.get(b.get("userId"), {})
            hid = b.get("hubId") or ""
            hVi = hubsById.get(hid, hid)
            hEn = hubNameEn(hid, hVi)
            bType = b.get("type", "VEHICLE")
            target = b.get("vehicleId") or b.get("spotId") or ""
            summary = (
                f"Đặt xe {target} tại {hVi}"
                if bType == "VEHICLE"
                else f"Đặt chỗ đỗ {target} ({b.get('timeSlot', '')})"
            )
            summaryEn = (
                f"Booked EV {target} at {hEn}"
                if bType == "VEHICLE"
                else f"Booked parking spot {target} ({b.get('timeSlot', '')})"
            )
            combined.append({
                "id": b["id"],
                "kind": "BOOKING",
                "category": bType,
                "userId": b.get("userId"),
                "userName": u.get("name") or b.get("userId") or "Sinh viên",
                "userEmail": u.get("email") or "",
                "hubId": hid,
                "hubName": hVi,
                "hubNameEn": hEn,
                "summary": summary,
                "summaryEn": summaryEn,
                "status": b.get("status", "HOLDING"),
                "operatorReply": b.get("operatorReply", ""),
                "operatorReplyEn": b.get("operatorReplyEn") or b.get("operatorReply", ""),
                "repliedBy": b.get("repliedBy", ""),
                "createdAt": b.get("createdAt", ""),
                "details": {
                    "Loại đặt": bType,
                    "Tài nguyên": target,
                    "Trạm": hVi,
                    "Hạn giữ": b.get("expiresAt", "—"),
                },
            })

        for c in db.CHARGING_REGISTRATIONS:
            if not c.get("userId"):
                continue
            u = usersById.get(c.get("userId"), {})
            hid = c.get("hubId") or ""
            hVi = hubsById.get(hid, hid)
            combined.append({
                "id": c["id"],
                "kind": "CHARGING",
                "category": "CHARGING",
                "userId": c.get("userId"),
                "userName": u.get("name") or c.get("userId") or "Sinh viên",
                "userEmail": u.get("email") or "",
                "hubId": hid,
                "hubName": hVi,
                "hubNameEn": hubNameEn(hid, hVi),
                "summary": f"Đăng ký sạc cổng {c.get('portId')} · khung {c.get('timeSlot')} (pin {c.get('batteryLevel')}%)",
                "summaryEn": f"Charging booking port {c.get('portId')} · slot {c.get('timeSlot')} ({c.get('batteryLevel')}% battery)",
                "status": c.get("status", "ACTIVE"),
                "operatorReply": c.get("operatorReply", ""),
                "operatorReplyEn": c.get("operatorReplyEn") or c.get("operatorReply", ""),
                "repliedBy": c.get("repliedBy", ""),
                "createdAt": c.get("createdAt", ""),
                "details": {
                    "Cổng sạc": c.get("portId", ""),
                    "Khung giờ": c.get("timeSlot", ""),
                    "Mức pin": f"{c.get('batteryLevel', '')}%",
                    "Trạm": hVi,
                },
            })

    combined.sort(key=lambda item: (item.get("createdAt", ""), item.get("id", "")), reverse=True)
    if limit is not None:
        combined = combined[:limit]
    return combined


def replyUserRequest(operator, requestId, replyMessage, status="RESOLVED"):
    """Operator phản hồi yêu cầu và tự động gửi thông báo lại cho Sinh viên."""
    cleanReply = (replyMessage or "").strip()
    if not cleanReply:
        raise ServiceError(INVALID_PARAMETERS, "Vui lòng nhập nội dung phản hồi.")
    normStatus = (status or "RESOLVED").strip().upper()
    if normStatus not in _VALID_REQUEST_STATUSES:
        normStatus = "RESOLVED"

    operatorName = (operator or {}).get("name") or "Operator"
    operatorId = (operator or {}).get("id") or operatorName
    now = datetime.now().isoformat(timespec="seconds")

    with db.DATA_LOCK:
        targetUserId = None
        hubName = ""
        hubId = ""
        reqObj = db.findById(db.USER_REQUESTS, requestId)
        if reqObj:
            reqObj["operatorReply"] = cleanReply
            reqObj["operatorReplyEn"] = cleanReply
            reqObj["repliedBy"] = operatorName
            reqObj["repliedAt"] = now
            reqObj["status"] = normStatus
            targetUserId = reqObj.get("userId")
            hubId = reqObj.get("hubId") or ""
            hub = db.getHub(hubId) if hubId else None
            hubName = hub["name"] if hub else "Toàn mạng lưới"
        else:
            bookingObj = db.findById(db.BOOKINGS, requestId)
            chargingObj = db.findById(db.CHARGING_REGISTRATIONS, requestId) if not bookingObj else None
            target = bookingObj or chargingObj
            if not target:
                raise ServiceError(RESOURCE_NOT_FOUND, "Không tìm thấy yêu cầu.")
            target["operatorReply"] = cleanReply
            target["operatorReplyEn"] = cleanReply
            target["repliedBy"] = operatorName
            target["repliedAt"] = now
            targetUserId = target.get("userId")
            hubId = target.get("hubId") or ""
            hub = db.getHub(hubId) if hubId else None
            hubName = hub["name"] if hub else ""

    enHub = hubNameEn(hubId, hubName)
    if targetUserId:
        notifyStudent(
            targetUserId,
            f"Phản hồi yêu cầu #{requestId}",
            cleanReply,
            notifType="OPERATOR_REPLY",
            details={
                "Mã yêu cầu": requestId,
                "Trạm": hubName or "Toàn mạng lưới",
                "Người xử lý": operatorName,
                "Nội dung phản hồi": cleanReply,
            },
            titleEn=f"Reply to Request #{requestId}",
            summaryEn=cleanReply,
            detailsEn={
                "Request ID": requestId,
                "Hub": enHub,
                "Handled by": operatorName,
                "Reply": cleanReply,
            },
        )
    notifyOperators(
        f"Đã phản hồi yêu cầu #{requestId}",
        f"{operatorName} đã gửi phản hồi cho sinh viên.",
        notifType="SYSTEM",
        details={"Mã yêu cầu": requestId, "Nội dung": cleanReply},
        titleEn=f"Replied to Request #{requestId}",
        summaryEn=f"{operatorName} sent a reply to the student.",
        detailsEn={"Request ID": requestId, "Message": cleanReply},
    )
    audit_service.record(operatorId, "REPLY_USER_REQUEST", requestId, cleanReply)
    db.saveState()
    return {"id": requestId, "operatorReply": cleanReply, "repliedBy": operatorName, "repliedAt": now}
