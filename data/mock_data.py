"""Tầng Data Access (JSON persistence + bộ nhớ đệm).

- Dữ liệu gốc đọc từ data/seed.json.
- Trạng thái thực tế lưu bền vững vào data/state.json; tài khoản lưu tại data/user.json;
  báo cáo What-if lưu tại data/whatif_reports.json.
- Trong môi trường pytest, conftest.py gọi resetData() (persist=False) để mỗi test độc lập.
"""
import copy
import json
import os
import threading
from pathlib import Path

SEED_PATH = Path(__file__).with_name("seed.json")
STATE_PATH = Path(__file__).with_name("state.json")
USER_PATH = Path(__file__).with_name("user.json")
WHATIF_PATH = Path(__file__).with_name("whatif_reports.json")
DATA_LOCK = threading.RLock()

HUBS = []
VEHICLES = []
PARKING_SPOTS = []
CHARGING_PORTS = []
INCIDENTS = []
ALERTS = []
USERS = []

# Dữ liệu phát sinh khi vận hành
BOOKINGS = []                # UC3, UC4
CHARGING_REGISTRATIONS = []  # UC7, UC13
DISPATCH_ORDERS = []         # UC11
AUDIT_LOGS = []              # NFR11
NOTIFICATIONS = []           # Chuông thông báo & hộp thư User/Operator
USER_REQUESTS = []           # Yêu cầu hỗ trợ từ Sinh viên gửi Operator

_TABLES = {
    "hubs": HUBS,
    "vehicles": VEHICLES,
    "parkingSpots": PARKING_SPOTS,
    "chargingPorts": CHARGING_PORTS,
    "incidents": INCIDENTS,
    "alerts": ALERTS,
    "users": USERS,
}

_RUNTIME_TABLES = {
    "bookings": BOOKINGS,
    "chargingRegistrations": CHARGING_REGISTRATIONS,
    "dispatchOrders": DISPATCH_ORDERS,
    "auditLogs": AUDIT_LOGS,
    "notifications": NOTIFICATIONS,
    "userRequests": USER_REQUESTS,
}

_PERSIST_ENABLED = True


def _writeJsonAtomic(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmpPath = path.with_suffix(path.suffix + ".tmp")
    tmpPath.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmpPath, path)


def _normalizeUser(user):
    item = dict(user)
    if not item.get("username") and item.get("email"):
        item["username"] = item["email"].split("@", 1)[0]
    return item


def saveState():
    """Ghi toàn bộ trạng thái vận hành xuống data/state.json (bỏ qua khi test chạy resetData(persist=False))."""
    if not _PERSIST_ENABLED:
        return
    with DATA_LOCK:
        payload = {
            "hubs": HUBS,
            "vehicles": VEHICLES,
            "parkingSpots": PARKING_SPOTS,
            "chargingPorts": CHARGING_PORTS,
            "incidents": INCIDENTS,
            "alerts": ALERTS,
            "bookings": BOOKINGS,
            "chargingRegistrations": CHARGING_REGISTRATIONS,
            "dispatchOrders": DISPATCH_ORDERS,
            "auditLogs": AUDIT_LOGS,
            "notifications": NOTIFICATIONS,
            "userRequests": USER_REQUESTS,
        }
        _writeJsonAtomic(STATE_PATH, payload)


def saveUsers():
    """Ghi danh sách tài khoản xuống data/user.json."""
    if not _PERSIST_ENABLED:
        return
    with DATA_LOCK:
        _writeJsonAtomic(USER_PATH, USERS)


def loadPersistentData():
    """Nạp dữ liệu từ data/user.json và data/state.json (nếu chưa có thì khởi tạo từ data/seed.json)."""
    global _PERSIST_ENABLED
    _PERSIST_ENABLED = True
    seed = json.loads(SEED_PATH.read_text(encoding="utf-8"))

    with DATA_LOCK:
        if USER_PATH.exists():
            rawUsers = json.loads(USER_PATH.read_text(encoding="utf-8"))
        else:
            rawUsers = seed.get("users", [])
        USERS[:] = [_normalizeUser(u) for u in rawUsers]
        if not USER_PATH.exists():
            _writeJsonAtomic(USER_PATH, USERS)

        if STATE_PATH.exists():
            state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        else:
            state = seed

        for key, table in _TABLES.items():
            if key == "users":
                continue
            table[:] = state.get(key, seed.get(key, []))

        for key, table in _RUNTIME_TABLES.items():
            table[:] = state.get(key, seed.get(key, []))

        if not STATE_PATH.exists():
            saveState()


def resetData(persist=False):
    """Nạp lại dữ liệu gốc. pytest dùng persist=False để test chạy sạch trên RAM."""
    global _PERSIST_ENABLED
    _PERSIST_ENABLED = bool(persist)
    seed = json.loads(SEED_PATH.read_text(encoding="utf-8"))
    with DATA_LOCK:
        for key, table in _TABLES.items():
            if key == "users":
                table[:] = [_normalizeUser(u) for u in seed.get("users", [])]
            else:
                table[:] = copy.deepcopy(seed.get(key, []))
        for key, table in _RUNTIME_TABLES.items():
            if persist:
                table[:] = copy.deepcopy(seed.get(key, []))
            else:
                table.clear()
        if persist:
            saveUsers()
            saveState()


def snapshot():
    """Bản sao độc lập của toàn bộ dữ liệu – dùng cho mô phỏng What-if (UC14, NFR07)."""
    with DATA_LOCK:
        return copy.deepcopy({key: table for key, table in _TABLES.items()})


def findById(table, itemId):
    return next((item for item in table if item["id"] == itemId), None)


def getHub(hubId):
    return findById(HUBS, hubId)


def getVehicle(vehicleId):
    return findById(VEHICLES, vehicleId)


def vehiclesOfHub(hubId):
    return [v for v in VEHICLES if v["hubId"] == hubId]


def spotsOfHub(hubId):
    return [s for s in PARKING_SPOTS if s["hubId"] == hubId]


def portsOfHub(hubId):
    return [p for p in CHARGING_PORTS if p["hubId"] == hubId]


loadPersistentData()
