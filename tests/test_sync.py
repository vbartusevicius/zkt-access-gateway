"""Background jobs: what they store, publish and schedule."""
import pytest
from apscheduler.schedulers.background import BackgroundScheduler

STATE = {"success": True, "hardware": {"ip": "10.0.0.5", "serial_number": "SN"}, "doors": [], "events": []}


def event(timestamp, event_type, **extra):
    return {"timestamp": timestamp, "door_id": 1, "card_id": "", "pin": "", "event_type": event_type, **extra}


@pytest.fixture()
def contacts(client, monkeypatch):
    from backend import main
    published = {}
    monkeypatch.setitem(main.app_state, "door_states", {})
    monkeypatch.setattr(main.mqtt, "publish_contact", lambda door, state: published.update({door: state}))
    return published


def test_failed_user_read_keeps_users(client, fake_bridge):
    from backend import database, main
    database.save_users([{"pin": "5", "card": "1"}])
    fake_bridge.respond("state_dump", {**STATE, "users": [], "users_error": "SDK -112"})
    main.full_sync_job()
    assert [u["pin"] for u in database.get_users()] == ["5"]


def test_contact_survives_later_card_event(client, fake_bridge, contacts):
    from backend import main
    fake_bridge.respond("rt_events", {"success": True, "events": [
        event("2026-01-01T12:00:00", 200), event("2026-01-01T12:00:01", 27, card_id="9")]})
    main.poll_job()
    assert contacts == {1: "open"}


def test_controller_report_wins_over_events(client, fake_bridge, contacts):
    from backend import main
    fake_bridge.respond("rt_events", {"success": True, "events": [event("2026-01-01T12:00:00", 200)],
                                      "door_states": {"1": "closed", "2": "open"}})
    main.poll_job()
    assert contacts == {1: "closed", 2: "open"}
    assert client.get("/api/status").json()["door_contacts"] == {"1": "closed", "2": "open"}


def test_burst_of_writes_schedules_one_sync(client, monkeypatch):
    from backend import main
    scheduler = BackgroundScheduler()
    monkeypatch.setattr(main, "scheduler", scheduler)
    scheduler.start(paused=True)
    try:
        for pin in range(1, 21):
            client.post("/api/users", json={"pin": str(pin), "card": "1"})
        assert [job.id for job in scheduler.get_jobs()] == ["write_sync"]
    finally:
        scheduler.shutdown()


def test_deleting_a_user_forgets_the_name(client):
    from backend import database
    client.post("/api/users", json={"pin": "5", "card": "1", "name": "Jane"})
    client.delete("/api/users/5")
    database.save_users([{"pin": "5", "card": "2"}])
    assert database.get_users()[0]["name"] == ""


def test_sync_time_without_time_zone_is_explained(client, fake_bridge, monkeypatch):
    import time
    monkeypatch.delenv("TZ", raising=False)
    monkeypatch.setattr(time, "tzname", ("UTC", "UTC"))
    body = client.post("/api/device/sync-time").json()
    assert body["success"] is False and "TZ" in body["detail"]
    assert fake_bridge.calls == []
