"""Tests covering JSON persistence, auth domain/registration, notifications, resource locking, dispatch completion, What-if saving/surplus UI, priorities, and 4h charging schedule."""
import json

import pytest

from data import mock_data as db
from services import auth_service, dispatch_service, incident_service, notification_service, schedule_service, simulation_service
from services.errors import INVALID_EMAIL_DOMAIN, ServiceError


def test_student_register_requires_hcmut_domain_and_persists_user_json(tmp_path, monkeypatch, client):
    user_file = tmp_path / "user.json"
    state_file = tmp_path / "state.json"
    monkeypatch.setattr(db, "USER_PATH", user_file)
    monkeypatch.setattr(db, "STATE_PATH", state_file)
    monkeypatch.setattr(db, "_PERSIST_ENABLED", True)

    with pytest.raises(ServiceError) as exc:
        auth_service.registerStudent("Tester", "tester1", "tester@gmail.com", "123456", "123456")
    assert exc.value.code == INVALID_EMAIL_DOMAIN

    res = client.post(
        "/register",
        data={
            "name": "Nguyễn Minh",
            "username": "minhbk",
            "email": "minh.nguyen@hcmut.edu.vn",
            "password": "password123",
            "confirmPassword": "password123",
        },
    )
    assert res.status_code == 302
    assert user_file.exists()
    saved_users = json.loads(user_file.read_text(encoding="utf-8"))
    assert any(u["username"] == "minhbk" and u["email"] == "minh.nguyen@hcmut.edu.vn" for u in saved_users)

    # Login by username works
    client.get("/logout")
    login_res = client.post("/login", data={"email": "minhbk", "password": "password123"})
    assert login_res.status_code == 302


def test_operator_resource_status_locked_and_vehicle_count_consistency(client, loginAs):
    loginAs("operator@ehub.vn")
    res = client.patch(
        "/api/operator/resources/VEHICLE/EB-201/status",
        json={"status": "LOCKED"},
    )
    assert res.status_code == 200
    payload = res.get_json()
    assert payload["ok"] is True
    assert payload["data"]["status"] == "LOCKED"

    net = payload["network"]
    total = (
        net["availableVehicles"]
        + net["inUseVehicles"]
        + net["chargingVehicles"]
        + net["maintenanceVehicles"]
        + net["lockedVehicles"]
        + net["reservedVehicles"]
    )
    assert total == net["totalVehicles"]

    # Dispatch HTML should NOT contain low-battery-badge anymore
    disp_html = client.get("/operator/dispatch").get_data(as_text=True)
    assert "low-battery-badge" not in disp_html
    assert "Khóa xe" in disp_html


def test_dispatch_complete_and_whatif_save_to_json(tmp_path, monkeypatch, client, loginAs):
    whatif_file = tmp_path / "whatif_reports.json"
    monkeypatch.setattr(db, "WHATIF_PATH", whatif_file)

    loginAs("operator@ehub.vn")
    order = dispatch_service.processDispatch("OP001", "H1", "H2", ["EB-201"])
    assert order["status"] == "PENDING"

    done_res = client.post(f"/api/dispatch-orders/{order['id']}/complete")
    assert done_res.status_code == 200
    assert done_res.get_json()["data"]["status"] == "COMPLETED"

    # Surplus What-if simulation displays green surplus text
    sim_res = client.post(
        "/operator/simulation",
        data={
            "studentDemandPercent": -50,
            "availableEvDelta": 100,
            "weather": "CLEAR",
            "timeFrame": "09:00-18:00",
            "scenario": "STANDARD",
        },
    )
    sim_html = sim_res.get_data(as_text=True)
    assert sim_res.status_code == 200
    assert "Dư xe" in sim_html
    assert "text-success" in sim_html

    report = simulation_service.runSimulation({
        "studentDemandPercent": -50,
        "availableEvDelta": 100,
        "weather": "CLEAR",
    })
    save_res = client.post("/api/what-if/reports", json={"report": report})
    assert save_res.status_code == 200
    assert whatif_file.exists()
    saved_list = json.loads(whatif_file.read_text(encoding="utf-8"))
    assert len(saved_list) == 1
    assert saved_list[0]["reportId"] == report["reportId"]


def test_priority_controls_4h_schedule_and_notifications(client, loginAs):
    # 4-hour charging schedule & no validateButton
    schedule = schedule_service.generateSchedule("H1")
    assert schedule
    assert schedule[0]["timeSlot"] in schedule_service.FOUR_HOUR_SLOTS
    assert schedule[0]["priority"] in schedule_service.VALID_PRIORITIES

    edited = schedule_service.editSchedule(
        schedule[:2],
        [{"id": schedule[0]["id"], "priority": "HIGH", "timeSlot": "12:00-16:00"}],
    )
    assert edited[0]["priority"] == "HIGH"
    assert edited[0]["timeSlot"] == "12:00-16:00"

    loginAs("operator@ehub.vn")
    sched_html = client.get("/operator/schedule").get_data(as_text=True)
    assert "validateButton" not in sched_html

    # Operator edits incident priority
    prio_res = client.patch("/api/incidents/INC-001/priority", json={"priority": "LOW"})
    assert prio_res.status_code == 200
    assert incident_service.getIncidentById("INC-001")["priority"] == "LOW"

    # Student sends request -> Operator notified -> Operator replies -> Student receives notification
    loginAs("student@hcmut.edu.vn")
    req_res = client.post(
        "/api/student/requests",
        json={"hubId": "H3", "category": "SUPPORT", "message": "Cần thêm xe tại KTX Khu B"},
    )
    assert req_res.status_code == 200
    req_id = req_res.get_json()["data"]["id"]

    loginAs("operator@ehub.vn")
    op_notifs = client.get("/api/notifications").get_json()
    assert op_notifs["unreadCount"] >= 1

    reply_res = client.post(
        f"/api/operator/user-requests/{req_id}/reply",
        json={"replyMessage": "Đang điều thêm 5 xe sang KTX Khu B"},
    )
    assert reply_res.status_code == 200

    loginAs("student@hcmut.edu.vn")
    stu_notifs = client.get("/api/notifications").get_json()
    assert any("Đang điều thêm 5 xe sang KTX Khu B" in n["summary"] for n in stu_notifs["items"])
    inbox_html = client.get("/student/notifications").get_data(as_text=True)
    assert "Đang điều thêm 5 xe sang KTX Khu B" in inbox_html


def test_incident_detail_simplified_progress_alerts_cancel_and_dispatch_preselect(client, loginAs):
    import pathlib
    import re

    loginAs("operator@ehub.vn")

    # Image 3: Incident detail has IN_PROGRESS / RESOLVED + LOCKED, no updateDetails textarea or pause button
    inc_html = client.get("/operator/incidents/INC-003").get_data(as_text=True)
    assert 'name="incidentStatus"' in inc_html
    assert 'value="LOCKED"' in inc_html
    assert 'id="updateDetails"' not in inc_html
    assert 'value="pause"' not in inc_html

    upd = client.post(
        "/operator/incidents/INC-003",
        data={
            "action": "update",
            "priority": "HIGH",
            "incidentStatus": "IN_PROGRESS",
            "resourceStatus": "LOCKED",
            "reason": "Khóa xe kiểm tra",
            "fixingMethod": "Tạm khóa phương tiện",
        },
    )
    assert upd.status_code == 200
    inc3 = incident_service.getIncidentById("INC-003")
    assert inc3["status"] == "IN_PROGRESS"
    assert inc3["resourceStatus"] == "LOCKED"

    # Image 4: Alerts cancel button & status toggle
    alert_res = client.post(
        "/operator/alerts",
        data={"alertId": "ALT-001", "action": "cancel"},
        follow_redirects=True,
    )
    assert alert_res.status_code == 200
    assert db.findById(db.ALERTS, "ALT-001")["status"] == "CANCELLED"

    # Image 5: Schedule template allows checking approved rows (no disabled checkbox in renderSchedule)
    sched_html = client.get("/operator/schedule").get_data(as_text=True)
    assert '${isApproved ? "disabled" : ""}' not in sched_html

    # Image 6 & 7: What-if apply pre-checks recommendedCount EVs in dispatch & exposes manual status selector
    apply_res = client.post(
        "/operator/simulation/apply",
        data={"sourceHubId": "H3", "destHubId": "H1", "recommendedCount": "6"},
    )
    assert apply_res.status_code == 302
    assert "recommendedCount=6" in apply_res.headers["Location"]

    disp_res = client.get(apply_res.headers["Location"])
    disp_html = disp_res.get_data(as_text=True)
    assert disp_res.status_code == 200
    checked_boxes = re.findall(r'class="form-check-input dispatch-vehicle-check"[^>]*\bchecked\b', disp_html)
    assert len(checked_boxes) == 6
    assert "changeDispatchVehicleStatus(" in disp_html

    # I18n: strict key parity and English Hub names
    root = pathlib.Path(__file__).resolve().parent.parent
    vi = json.loads((root / "static/i18n/vi.json").read_text(encoding="utf-8"))
    en = json.loads((root / "static/i18n/en.json").read_text(encoding="utf-8"))
    assert set(vi.keys()) == set(en.keys())
    assert en["hubName.H3"] == "Dorm B"
    assert en["hubName.H1"] == "VNU-HCM Metro Station"

