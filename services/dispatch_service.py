"""UC11 – Điều phối phương tiện (Submission 3, mục 2.9)."""
from datetime import datetime

import config
from data import mock_data as db
from services import audit_service, notification_service, status_service
from services.errors import DISPATCH_CONFLICT, HUB_FULL, INVALID_PARAMETERS, RESOURCE_NOT_FOUND, ServiceError


def getDispatchHubData(sourceHubId=None, destHubId=None, recommendedCount=0):
    """Trả thống kê xe, bản đồ Hub (Leaflet), danh sách xe và gợi ý tick sẵn từ What-if."""
    hubStatuses = [status_service.buildHubStatus(h) for h in db.HUBS]
    hubNameById = {h["hubId"]: h["name"] for h in hubStatuses}

    selectedSourceHubId = sourceHubId or ""
    selectedDestHubId = destHubId or (hubStatuses[0]["hubId"] if hubStatuses else "")
    recCount = max(0, int(recommendedCount or 0))

    vehicles = []
    for v in db.VEHICLES:
        if selectedSourceHubId and v["hubId"] != selectedSourceHubId:
            continue
        item = dict(v)
        item["hubName"] = hubNameById.get(v["hubId"], v["hubId"])
        # Low Battery là cảnh báo tính toán, KHÔNG ghi đè trạng thái gốc v['status']
        item["isLowBattery"] = (v["status"] == "AVAILABLE" and v["batteryLevel"] < 20)
        vehicles.append(item)

    preselectedVehicleIds = []
    if recCount > 0:
        candidates = [
            v for v in vehicles
            if v["status"] == "AVAILABLE" and v["hubId"] != selectedDestHubId
        ]
        candidates.sort(key=lambda v: v["batteryLevel"], reverse=True)
        preselectedVehicleIds = [v["id"] for v in candidates[:recCount]]
        preselectedSet = set(preselectedVehicleIds)
        vehicles.sort(key=lambda v: (0 if v["id"] in preselectedSet else 1, v["id"]))

    stats = {
        "totalVehicles": len(db.VEHICLES),
        "available": sum(v["status"] == "AVAILABLE" for v in db.VEHICLES),
        "inUse": sum(v["status"] == "IN_USE" for v in db.VEHICLES),
        "reserved": sum(v["status"] == "RESERVED" for v in db.VEHICLES),
        "inUseAndReserved": sum(v["status"] in ("IN_USE", "RESERVED") for v in db.VEHICLES),
        "charging": sum(v["status"] == "CHARGING" for v in db.VEHICLES),
        "maintenance": sum(v["status"] == "MAINTENANCE" for v in db.VEHICLES),
        "locked": sum(v["status"] == "LOCKED" for v in db.VEHICLES),
    }

    mapView = {
        "center": config.DEFAULT_LOCATION,
        "markers": [
            {
                "hubId": h["hubId"],
                "name": h["name"],
                "lat": h["lat"],
                "lng": h["lng"],
                "availableVehicles": h["availableVehicles"],
                "emptySpots": h["emptySpots"],
                "availablePorts": h["availablePorts"],
                "status": h["status"],
            }
            for h in hubStatuses
        ],
    }

    availableSourceVehicles = [v for v in vehicles if v["status"] == "AVAILABLE"]
    destFreeSpots = (
        [s for s in db.spotsOfHub(selectedDestHubId) if s["status"] == "FREE"]
        if selectedDestHubId
        else [s for s in db.PARKING_SPOTS if s["status"] == "FREE"]
    )

    return {
        "stats": stats,
        "hubs": hubStatuses,
        "selectedSourceHubId": selectedSourceHubId,
        "selectedDestHubId": selectedDestHubId,
        "vehicles": vehicles,
        "Available vehicles": availableSourceVehicles,
        "Available parking spots": destFreeSpots,
        "mapView": mapView,
        "orders": list(reversed(db.DISPATCH_ORDERS)),
        "preselectedVehicleIds": preselectedVehicleIds,
        "recommendedCount": recCount,
    }


def processDispatch(operatorId, sourceHubId, destHubId, vehicleIds):
    """Điều phối các xe AVAILABLE sang Hub đích; kiểm tra xung đột xe và chỗ trống."""
    destHub = db.getHub(destHubId)
    if not destHub:
        raise ServiceError(RESOURCE_NOT_FOUND, "Không tìm thấy Hub đích.")
    if not vehicleIds:
        raise ServiceError(INVALID_PARAMETERS, "Vui lòng chọn ít nhất một phương tiện để điều phối.")

    now = datetime.now().isoformat(timespec="seconds")
    with db.DATA_LOCK:
        selectedVehicles = []
        for vid in vehicleIds:
            vehicle = db.getVehicle(vid)
            if not vehicle:
                raise ServiceError(RESOURCE_NOT_FOUND, f"Không tìm thấy xe {vid}.")
            if vehicle["status"] != "AVAILABLE":
                raise ServiceError(DISPATCH_CONFLICT, f"Xe {vid} đang ở trạng thái {vehicle['status']}, không thể điều phối.")
            if vehicle["hubId"] == destHubId:
                raise ServiceError(DISPATCH_CONFLICT, f"Xe {vid} đã đang ở Hub đích.")
            selectedVehicles.append(vehicle)

        destFreeSpots = [s for s in db.spotsOfHub(destHubId) if s["status"] == "FREE"]
        if len(destFreeSpots) < len(selectedVehicles):
            raise ServiceError(HUB_FULL, "Hub đích không đủ chỗ đỗ trống cho số xe đã chọn.")

        inferredSourceHubId = sourceHubId or selectedVehicles[0]["hubId"]
        for idx, vehicle in enumerate(selectedVehicles):
            oldHubId = vehicle["hubId"]
            occupiedSource = next(
                (s for s in db.spotsOfHub(oldHubId) if s["status"] == "OCCUPIED"),
                None,
            )
            if occupiedSource:
                occupiedSource["status"] = "FREE"
            destFreeSpots[idx]["status"] = "OCCUPIED"
            vehicle["hubId"] = destHubId
            vehicle["lastUpdatedAt"] = now

        order = {
            "id": f"DSP-{len(db.DISPATCH_ORDERS) + 1:03d}",
            "operatorId": operatorId,
            "sourceHubId": inferredSourceHubId,
            "destHubId": destHubId,
            "vehicleIds": list(vehicleIds),
            "status": "PENDING",
            "createdAt": now,
        }
        db.DISPATCH_ORDERS.append(order)

    notification_service.notifyOperators(
        f"Tạo lệnh điều phối {order['id']}",
        f"Điều phối {len(vehicleIds)} xe từ {order['sourceHubId']} đến {destHubId}.",
        notifType="DISPATCH",
        details={
            "Mã lệnh": order["id"],
            "Nguồn": order["sourceHubId"],
            "Đích": destHubId,
            "Danh sách xe": ", ".join(vehicleIds),
        },
        titleEn=f"Created dispatch order {order['id']}",
        summaryEn=f"Dispatched {len(vehicleIds)} vehicle(s) from {order['sourceHubId']} to {destHubId}.",
        detailsEn={
            "Order ID": order["id"],
            "Source": order["sourceHubId"],
            "Destination": destHubId,
            "Vehicles": ", ".join(vehicleIds),
        },
    )
    audit_service.record(
        operatorId,
        "CREATE_DISPATCH_ORDER",
        destHubId,
        f"Điều phối {', '.join(vehicleIds)} -> {destHubId}",
    )
    db.saveState()
    return order


def completeDispatchOrder(operatorId, orderId):
    """Đánh dấu lệnh điều phối PENDING đã hoàn tất và ghi state.json."""
    order = db.findById(db.DISPATCH_ORDERS, orderId)
    if not order:
        raise ServiceError(RESOURCE_NOT_FOUND, "Không tìm thấy lệnh điều phối.")
    if order["status"] != "PENDING":
        raise ServiceError(DISPATCH_CONFLICT, "Chỉ có thể hoàn thành lệnh đang ở trạng thái PENDING.")

    now = datetime.now().isoformat(timespec="seconds")
    destHubId = order.get("destHubId")
    with db.DATA_LOCK:
        order["status"] = "COMPLETED"
        order["completedAt"] = now
        if destHubId:
            for vid in order.get("vehicleIds", []):
                vehicle = db.getVehicle(vid)
                if vehicle and vehicle["status"] == "AVAILABLE":
                    vehicle["hubId"] = destHubId
                    vehicle["lastUpdatedAt"] = now

    notification_service.notifyOperators(
        f"Hoàn tất điều phối {orderId}",
        f"Đã hoàn thành điều phối {len(order.get('vehicleIds', []))} xe tới {destHubId or 'Hub đích'}.",
        notifType="DISPATCH",
        details={"Mã lệnh": orderId, "Hub đích": destHubId or "—", "Thời gian": now},
        titleEn=f"Completed dispatch order {orderId}",
        summaryEn=f"Completed dispatching {len(order.get('vehicleIds', []))} vehicle(s) to {destHubId or 'destination Hub'}.",
        detailsEn={"Order ID": orderId, "Destination Hub": destHubId or "—", "Completed at": now},
    )
    audit_service.record(operatorId, "COMPLETE_DISPATCH_ORDER", orderId, f"Hoàn tất điều phối -> {destHubId}")
    db.saveState()
    return order


def cancelDispatchOrder(operatorId, orderId):
    """Chỉ hủy được lệnh điều phối đang ở trạng thái PENDING; khôi phục xe về Hub nguồn nếu có."""
    order = db.findById(db.DISPATCH_ORDERS, orderId)
    if not order:
        raise ServiceError(RESOURCE_NOT_FOUND, "Không tìm thấy lệnh điều phối.")
    if order["status"] != "PENDING":
        raise ServiceError(DISPATCH_CONFLICT, "Chỉ có thể hủy lệnh đang PENDING.")

    now = datetime.now().isoformat(timespec="seconds")
    sourceHubId = order.get("sourceHubId")
    destHubId = order.get("destHubId")
    with db.DATA_LOCK:
        if sourceHubId and destHubId and sourceHubId != destHubId:
            for vid in order.get("vehicleIds", []):
                vehicle = db.getVehicle(vid)
                if vehicle and vehicle["hubId"] == destHubId and vehicle["status"] == "AVAILABLE":
                    vehicle["hubId"] = sourceHubId
                    vehicle["lastUpdatedAt"] = now
                    occDest = next((s for s in db.spotsOfHub(destHubId) if s["status"] == "OCCUPIED"), None)
                    freeSrc = next((s for s in db.spotsOfHub(sourceHubId) if s["status"] == "FREE"), None)
                    if occDest:
                        occDest["status"] = "FREE"
                    if freeSrc:
                        freeSrc["status"] = "OCCUPIED"
        order["status"] = "CANCELLED"

    notification_service.notifyOperators(
        f"Đã hủy lệnh điều phối {orderId}",
        f"Lệnh {orderId} đã được hủy thành công.",
        notifType="DISPATCH",
        details={"Mã lệnh": orderId},
        titleEn=f"Cancelled dispatch order {orderId}",
        summaryEn=f"Order {orderId} has been cancelled.",
        detailsEn={"Order ID": orderId},
    )
    audit_service.record(operatorId, "CANCEL_DISPATCH_ORDER", orderId, "Hủy lệnh điều phối")
    db.saveState()
    return order
