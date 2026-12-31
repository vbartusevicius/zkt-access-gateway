"""Commands against real pyzkaccess models: what is read must be writable, and
the raw values must match the PULL SDK guide."""
import json

import pytest

from fake_device import FakeZK
from zk_commands import REGISTRY
from zk_commands.spec import WRITABLE_TABLES
from zk_commands.util import SafeJSONEncoder

RAW_ROWS = {
    "UserAuthorize": ("userauthorize", {"Pin": "5", "AuthorizeTimezoneId": "1", "AuthorizeDoorId": "5"}),
    "Holiday": ("holiday", {"Holiday": "0101", "HolidayType": "1", "Loop": "1"}),
    "FirstCard": ("firstcard", {"DoorID": "1", "Pin": "5", "TimezoneID": "1"}),
    "MultiCard": ("multimcard", {"Index": "1", "DoorId": "1", "Group1": "1"}),
    "InOutFun": ("inoutfun", {"Index": "1", "EventType": "23", "InAddr": "0", "OutType": "0",
                              "OutAddr": "1", "OutTime": "5"}),
    "Timezone": ("timezone", {"TimezoneId": "2",
                              "MonTime1": str((800 << 16) + 1200),
                              "MonTime2": str((1300 << 16) + 1500),
                              "MonTime3": str((1800 << 16) + 1900)}),
}


@pytest.fixture()
def zk():
    return FakeZK()


def run(zk, command, **payload):
    cmd = REGISTRY[command]
    result = cmd().execute(zk, **cmd.validate(payload))
    return json.loads(json.dumps(result, cls=SafeJSONEncoder))


def non_empty(raw):
    return {k: v for k, v in raw.items() if v != ""}


@pytest.mark.parametrize("table", WRITABLE_TABLES)
class TestEveryTable:
    def read_row(self, zk, table):
        raw_table, raw = RAW_ROWS[table]
        zk.sdk.tables[raw_table] = [raw]
        return raw_table, raw, run(zk, "read_table", table=table)["rows"][0]

    def test_row_can_be_saved_back_unchanged(self, zk, table):
        raw_table, raw, row = self.read_row(zk, table)
        assert run(zk, "upsert_table_row", table=table, data=row)["success"] is True
        written_table, written = zk.sdk.written[0]
        assert (written_table, non_empty(written)) == (raw_table, raw)

    def test_row_can_be_deleted(self, zk, table):
        raw_table, raw, row = self.read_row(zk, table)
        assert run(zk, "delete_table_row", table=table, key=row) == {"success": True, "deleted": 1}
        assert non_empty(zk.sdk.deleted[0][1]) == raw


class TestDoorAccess:
    def test_doors_are_read_as_bitmask(self, zk):
        zk.sdk.tables["userauthorize"] = [RAW_ROWS["UserAuthorize"][1]]
        assert run(zk, "read_table", table="UserAuthorize")["rows"][0]["doors"] == 5

    def test_create_user_writes_access(self, zk):
        assert run(zk, "create_user", pin="5", card="1", doors=5, timezone_id=1)["success"] is True
        assert ("userauthorize", RAW_ROWS["UserAuthorize"][1]) in zk.sdk.written

    def test_changed_time_zone_replaces_old_access(self, zk):
        zk.sdk.tables["userauthorize"] = [RAW_ROWS["UserAuthorize"][1]]
        run(zk, "create_user", pin="5", card="1", doors=5, timezone_id=2)
        assert [r["AuthorizeTimezoneId"] for _, r in zk.sdk.deleted] == ["1"]

    def test_zero_doors_revokes_access(self, zk):
        zk.sdk.tables["userauthorize"] = [RAW_ROWS["UserAuthorize"][1]]
        run(zk, "create_user", pin="5", card="1", doors=0)
        assert [t for t, _ in zk.sdk.deleted] == ["userauthorize"]
        assert [t for t, _ in zk.sdk.written] == ["user"]

    def test_access_untouched_when_doors_not_given(self, zk):
        zk.sdk.tables["userauthorize"] = [RAW_ROWS["UserAuthorize"][1]]
        run(zk, "create_user", pin="5", card="1")
        assert zk.sdk.deleted == [] and [t for t, _ in zk.sdk.written] == ["user"]

    def test_each_door_can_have_its_own_schedule(self, zk):
        zk.sdk.tables["userauthorize"] = [
            {"Pin": "5", "AuthorizeTimezoneId": "1", "AuthorizeDoorId": "5"},
            {"Pin": "5", "AuthorizeTimezoneId": "3", "AuthorizeDoorId": "2"},
            {"Pin": "6", "AuthorizeTimezoneId": "3", "AuthorizeDoorId": "2"}]
        # JSON text, as it arrives over the command line
        access = json.dumps([{"timezone_id": 1, "doors": 1}, {"timezone_id": 2, "doors": 6}])
        assert run(zk, "create_user", pin="5", card="1", access=access)["success"] is True
        written = [(r["AuthorizeTimezoneId"], r["AuthorizeDoorId"]) for t, r in zk.sdk.written if t == "userauthorize"]
        assert written == [("1", "1"), ("2", "6")]
        assert [(r["Pin"], r["AuthorizeTimezoneId"]) for _, r in zk.sdk.deleted] == [("5", "3")]

    def test_empty_access_list_revokes(self, zk):
        zk.sdk.tables["userauthorize"] = [RAW_ROWS["UserAuthorize"][1]]
        run(zk, "create_user", pin="5", card="1", access=[])
        assert [t for t, _ in zk.sdk.deleted] == ["userauthorize"]

    @pytest.mark.parametrize("bad", [
        {"doors": 16}, {"doors": 1, "timezone_id": 99}, {"access": "not json"}, {"access": [{"doors": 1}]},
        {"access": [{"timezone_id": 0, "doors": 1}]},
        {"access": [{"timezone_id": 1, "doors": 1}, {"timezone_id": 1, "doors": 2}]}])
    def test_bad_access_writes_nothing(self, zk, bad):
        assert run(zk, "create_user", pin="5", card="1", **bad)["success"] is False
        assert zk.sdk.written == []

    def test_delete_user_removes_access_first(self, zk):
        zk.sdk.tables = {"user": [{"Pin": "5", "CardNo": "1"}],
                         "userauthorize": [RAW_ROWS["UserAuthorize"][1], {"Pin": "6"}],
                         "firstcard": [RAW_ROWS["FirstCard"][1]]}
        assert run(zk, "delete_user", pin="5")["success"] is True
        assert [(t, r["Pin"]) for t, r in zk.sdk.deleted] == [
            ("userauthorize", "5"), ("firstcard", "5"), ("user", "5")]


class TestDeleteRowGuards:
    @pytest.mark.parametrize("key", [{}, {"pin": "5", "timezone_id": 1, "doors": 5}])
    def test_key_of_another_table_is_refused(self, zk, key):
        zk.sdk.tables["firstcard"] = [RAW_ROWS["FirstCard"][1]]
        assert run(zk, "delete_table_row", table="FirstCard", key=key)["success"] is False
        assert zk.sdk.deleted == []


class TestEvents:
    @staticmethod
    def transaction(second, event="0", verified="4", card="0", pin="0"):
        return {"Cardno": card, "Pin": pin, "Verified": verified, "DoorID": "1", "EventType": event,
                "InOutState": "0", "Time_second": str(800000000 + second)}

    def test_unknown_codes_do_not_stop_the_sync(self, zk):
        zk.sdk.tables["transaction"] = [self.transaction(0), self.transaction(1, verified="77"),
                                        self.transaction(2, event="250"), self.transaction(3)]
        dump = run(zk, "state_dump")
        assert [e["event_type"] for e in dump["events"]] == [0, 0, 250, 0]
        assert "events_error" not in dump

    def test_unreadable_record_is_skipped_and_reported(self, zk):
        zk.sdk.tables["transaction"] = [self.transaction(0), {**self.transaction(1), "DoorID": "?"},
                                        self.transaction(2)]
        dump = run(zk, "state_dump")
        assert len(dump["events"]) == 2 and "skipped 1" in dump["events_error"]

    def test_both_sources_build_the_same_event(self, zk):
        zk.sdk.tables["transaction"] = [self.transaction(0, card="0", pin="0")]
        zk.sdk.rt_batches = [["2024-11-22 06:13:20,0,0,1,0,0,4"], []]
        assert run(zk, "state_dump")["events"] == run(zk, "rt_events", timeout=0)["events"]

    def test_linkage_event_does_not_break_the_poll(self, zk):
        # Linkage reuses pin for the rule ID and verify mode for the trigger
        zk.sdk.rt_batches = [["2024-11-22 06:13:20,7,0,1,6,2,221", "2024-11-22 06:13:21,5,99,1,0,0,4"], []]
        linkage, punch = run(zk, "rt_events", timeout=0)["events"]
        assert (linkage["event_type"], linkage["pin"], linkage["verify_mode"]) == (6, "", "")
        assert (punch["pin"], punch["card_id"], punch["verify_mode"]) == ("5", "99", "only_card")

    def test_door_states_follow_the_guide_example(self, zk):
        # 0x01020001: door 1 closed, 2 has no sensor, 3 open, 4 closed
        zk.sdk.rt_batches = [["2024-11-22 06:13:20,%d,0,0,255,4,200" % 0x01020001]]
        assert run(zk, "rt_events", timeout=0) == {
            "events": [], "door_states": {"1": "closed", "3": "open", "4": "closed"}}

    def test_events_survive_a_later_connection_error(self, zk):
        zk.sdk.rt_batches = [["2024-11-22 06:13:21,5,99,1,0,0,4"], RuntimeError("lost")]
        result = run(zk, "rt_events", timeout=0)
        assert len(result["events"]) == 1 and result["events_error"] == "lost"


class TestParameters:
    def test_unknown_values_are_errors_not_guesses(self, zk):
        zk.sdk.params.update({"Door1SensorType": "0", "Door1VerifyType": "5"})
        door = run(zk, "door_params")["doors"][0]
        assert door["params"]["sensor_type"] == 0
        assert door["params"]["verify_mode"] is None and "verify_mode" in door["param_errors"]

    def test_one_unsupported_parameter_does_not_hide_the_others(self, zk):
        zk.sdk.unknown_params = {"Door1Intertime"}
        zk.sdk.params["Door1Drivertime"] = "7"
        door = run(zk, "door_params")["doors"][0]
        assert door["params"]["lock_driver_time"] == 7
        assert list(door["param_errors"]) == ["punch_interval"]

    @pytest.mark.parametrize("lock_count", [1, 2, 4])
    def test_only_existing_doors_are_listed(self, lock_count):
        assert len(run(FakeZK(lock_count), "door_params")["doors"]) == lock_count

    def test_rules_depend_on_the_model(self):
        two_doors = FakeZK(lock_count=2)
        assert [c[0] for c in run(two_doors, "device_params")["choices"]["interlock"]] == [0, 1]
        assert run(two_doors, "set_device_param", name="interlock", value="4")["success"] is False
        assert run(FakeZK(), "set_device_param", name="interlock", value="4")["success"] is True

    def test_passwords(self, zk):
        assert run(zk, "set_door_param", door_id=1, name="duress_password", value="")["success"] is True
        assert zk.sdk.params_written == {"Door1ForcePassWord": ""}
        assert run(zk, "set_device_param", name="communication_password", value="Abc123")["success"] is True
        assert run(zk, "set_device_param", name="communication_password", value="a,b")["success"] is False

    def test_read_only_door_parameter(self, zk):
        assert run(zk, "set_door_param", door_id=1, name="cancel_open_day", value="1")["success"] is False


class TestSyncTime:
    def test_uses_gateway_local_time(self, zk, monkeypatch):
        monkeypatch.setenv("TZ", "Europe/Vilnius")
        run(zk, "sync_time", now="2026-01-02T03:04:05")
        assert zk.sdk.params_written["DateTime"] == str(((26 * 12 * 31) + 1) * 86400 + 3 * 3600 + 4 * 60 + 5)

    def test_refused_without_time_zone(self, monkeypatch):
        import time
        monkeypatch.delenv("TZ", raising=False)
        monkeypatch.setattr(time, "tzname", ("UTC", "UTC"))
        with pytest.raises(ValueError, match="TZ"):
            REGISTRY["sync_time"].validate({})


@pytest.mark.parametrize("lock_count", [1, 2, 4])
def test_every_door_has_its_lock_and_aux_relay(lock_count):
    zk = FakeZK(lock_count=lock_count)
    zk.sdk.params.update({f"Door{door}VerifyType": "4" for door in range(1, 5)})
    doors = run(zk, "state_dump")["doors"]
    assert [(d["lock_relay_count"], d["aux_relay_count"]) for d in doors] == [(1, 1)] * lock_count
