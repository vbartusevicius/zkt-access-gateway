"""Pure-data specifications for device tables and parameters.

This module must never import pyzkaccess: it is consumed by the Wine-side
commands, the native backend (/api/schemas) and drives form generation in
the web UI. One source of truth for the whole stack.

Field types understood by the UI/generator:
  str | int | bool | password | date | select | timerange
select adds:  choices: [[value, label], ...]
int adds:     min/max where the SDK validates ranges
"""

# --- VerifyMode / SensorType enum values (mirrors pyzkaccess.enums) ---
VERIFY_MODE_CHOICES = [
    [4, "Card only"],
    [3, "Password only"],
    [11, "Card and password"],
    [1, "Finger only"],
    [6, "Card or finger"],
    [10, "Card and finger"],
    [200, "Other"],
]

SENSOR_TYPE_CHOICES = [
    [0, "No sensor"],
    [1, "Normally open"],
    [2, "Normally closed"],
]

HOLIDAY_LOOP_CHOICES = [
    [0, "Unknown"],
    [1, "Every year"],
    [2, "Once"],
]

LINKAGE_RELAY_CHOICES = [
    [0, "Lock relay"],
    [1, "Aux relay"],
]

# --- Door parameters (pyzkaccess.param.DoorParameters) ---
# section: where the web UI shows the setting
# schedule: the value is a Timezone row ID, 0 is shown as this text
DOOR_PARAM_SPECS = [
    {"name": "verify_mode", "section": "everyday", "label": "How people get in",
     "type": "select", "choices": VERIFY_MODE_CHOICES},
    {"name": "lock_driver_time", "section": "everyday", "label": "Stay unlocked for",
     "type": "int", "min": 0, "max": 255, "unit": "seconds",
     "help": "After a valid card or password. 0 never unlocks, 255 stays unlocked"},
    {"name": "magnet_alarm_duration", "section": "everyday", "label": "Alarm when left open for",
     "type": "int", "min": 0, "max": 255, "unit": "seconds", "help": "Needs a door sensor"},
    {"name": "lock_on_close", "section": "everyday", "label": "Lock as soon as the door closes", "type": "bool"},
    {"name": "active_time_tz", "section": "hours", "label": "Door accepts cards",
     "type": "int", "min": 0, "max": 50, "schedule": "Never",
     "help": "Outside this schedule nobody gets in"},
    {"name": "open_time_tz", "section": "hours", "label": "Keep unlocked for everyone",
     "type": "int", "min": 0, "max": 50, "schedule": "Never",
     "help": "During this schedule no card is needed"},
    {"name": "sensor_type", "section": "special", "label": "Door sensor",
     "type": "select", "choices": SENSOR_TYPE_CHOICES},
    {"name": "punch_interval", "section": "special", "label": "Ignore repeated swipes for",
     "type": "int", "min": 0, "max": 255, "unit": "seconds", "help": "0 accepts every swipe"},
    {"name": "first_card_open", "section": "special", "label": "First person in unlocks the door", "type": "bool",
     "help": "Set who counts under Controller, First-card rules"},
    {"name": "multi_card_open", "section": "special", "label": "Several people must swipe together", "type": "bool",
     "help": "Set the groups under Controller, Multi-card groups"},
    {"name": "duress_password", "section": "special", "label": "Duress password", "type": "password",
     "help": "Opens the door and raises a silent alarm"},
    {"name": "emergency_password", "section": "special", "label": "Emergency password", "type": "password",
     "help": "Always opens the door"},
    {"name": "cancel_open_day", "section": "special", "label": "Keep-unlocked cancelled on", "type": "int",
     "editable": False},
]

# --- Device parameters (pyzkaccess.param.DeviceParameters) ---
# editable=False values are displayed read-only in the UI
DEVICE_PARAM_SPECS = [
    {"name": "serial_number", "section": "status", "label": "Serial number", "type": "str", "editable": False},
    {"name": "fingerprint_version", "section": "status", "label": "Fingerprint version", "type": "int",
     "editable": False},
    {"name": "lock_count", "section": "status", "label": "Doors", "type": "int", "editable": False},
    {"name": "reader_count", "section": "status", "label": "Readers", "type": "int", "editable": False},
    {"name": "aux_in_count", "section": "status", "label": "Extra inputs", "type": "int", "editable": False},
    {"name": "aux_out_count", "section": "status", "label": "Extra outputs", "type": "int", "editable": False},
    {"name": "datetime", "section": "status", "label": "Controller clock", "type": "str", "editable": False},
    {"name": "ip_address", "section": "network", "label": "IP address", "type": "str"},
    {"name": "netmask", "section": "network", "label": "Subnet mask", "type": "str"},
    {"name": "gateway_ip_address", "section": "network", "label": "Network gateway", "type": "str"},
    {"name": "communication_password", "section": "network", "label": "Connection password", "type": "password",
     "alphanumeric": True, "max_length": 15,
     "help": "After a change, put the same password in ZKT_CONNSTR"},
    {"name": "anti_passback_rule", "section": "rules", "label": "Must leave before entering again (anti-passback)",
     "type": "int", "min": 0},
    {"name": "interlock", "section": "rules", "label": "Only one door open at a time (interlock)",
     "type": "int", "min": 0},
    {"name": "display_daylight_saving", "section": "clock", "label": "Show daylight saving time", "type": "bool"},
    {"name": "enable_daylight_saving", "section": "clock", "label": "Use daylight saving time", "type": "bool"},
    {"name": "daylight_saving_mode", "section": "clock", "label": "Daylight saving mode", "type": "select",
     "choices": [[0, "Mode 1"], [1, "Mode 2"]]},
    {"name": "watchdog_enabled", "section": "advanced", "label": "Restart by itself after a fault (watchdog)",
     "type": "bool"},
    {"name": "backup_hour", "section": "advanced", "label": "Daily backup at", "type": "int", "min": 1, "max": 24,
     "unit": "o'clock"},
    {"name": "rs232_baud_rate", "section": "advanced", "label": "RS232 baud rate", "type": "int", "min": 1},
    {"name": "reader_direction", "section": "advanced", "label": "Reader directions", "type": "str",
     "help": "0 = one-way, 1 = two-way"},
]

_DEVICE_PARAM_SPECS_BY_NAME = {s["name"]: s for s in DEVICE_PARAM_SPECS}
_DOOR_PARAM_SPECS_BY_NAME = {s["name"]: s for s in DOOR_PARAM_SPECS}

# --- Access tables (pyzkaccess.tables) ---
WRITABLE_TABLES = ("Holiday", "Timezone", "FirstCard", "MultiCard", "InOutFun", "UserAuthorize")


def _tz_fields():
    """Timezone table: 3 segments x 10 days (Sun-Sat + Holiday types 1-3)."""
    days = ["sun", "mon", "tue", "wed", "thu", "fri", "sat", "hol1", "hol2", "hol3"]
    day_labels = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Holiday 1", "Holiday 2", "Holiday 3"]
    fields = []
    for seg in (1, 2, 3):
        for day, label in zip(days, day_labels):
            fields.append({
                "name": "%s_time%d" % (day, seg),
                "label": "%s (Seg %d)" % (label, seg),
                "type": "timerange",
            })
    return fields


TABLE_SCHEMAS = {
    "Timezone": {
        "label": "Schedules",
        "fields": [{"name": "timezone_id", "label": "ID", "type": "str", "key": True}] + _tz_fields(),
    },
    "Holiday": {
        "label": "Holidays",
        "fields": [
            {"name": "holiday", "label": "Date (YYYYMMDD)", "type": "str", "key": True},
            {"name": "holiday_type", "label": "Type", "type": "select",
             "choices": [[1, "Holiday 1"], [2, "Holiday 2"], [3, "Holiday 3"]]},
            {"name": "loop", "label": "Repeat", "type": "select", "choices": HOLIDAY_LOOP_CHOICES},
        ],
    },
    "UserAuthorize": {
        "label": "Door access",
        "fields": [
            {"name": "pin", "label": "User PIN", "type": "str", "key": True},
            {"name": "doors", "label": "Doors", "type": "door_mask",
             "help": "Which doors this user may open"},
            {"name": "timezone_id", "label": "Time Zone ID", "type": "int", "min": 0, "max": 50,
             "help": "0/empty = always, else a Time Zone row ID"},
        ],
    },
    "FirstCard": {
        "label": "First-card rules",
        "fields": [
            {"name": "door", "label": "Door", "type": "int", "key": True},
            {"name": "pin", "label": "Person", "type": "str", "key": True},
            {"name": "timezone_id", "label": "Schedule", "type": "int"},
        ],
    },
    "MultiCard": {
        "label": "Multi-card groups",
        "fields": [
            {"name": "index", "label": "Group number", "type": "str", "key": True},
            {"name": "door", "label": "Door", "type": "int"},
            {"name": "group1", "label": "Group 1", "type": "str"},
            {"name": "group2", "label": "Group 2", "type": "str"},
            {"name": "group3", "label": "Group 3", "type": "str"},
            {"name": "group4", "label": "Group 4", "type": "str"},
            {"name": "group5", "label": "Group 5", "type": "str"},
        ],
    },
    "InOutFun": {
        "label": "Automatic actions",
        "fields": [
            {"name": "index", "label": "Rule number", "type": "str", "key": True},
            {"name": "event_type", "label": "When this happens", "type": "int"},
            {"name": "input_index", "label": "Input number", "type": "int",
             "help": "The door or extra input that triggers it, 0 means any"},
            {"name": "is_output", "label": "Output kind", "type": "select", "choices": LINKAGE_RELAY_CHOICES},
            {"name": "output_index", "label": "Output number", "type": "int"},
            {"name": "time", "label": "Output time", "type": "str"},
            {"name": "reserved", "label": "Reserved", "type": "str"},
        ],
    },
}


def door_param_spec(name):
    return _DOOR_PARAM_SPECS_BY_NAME.get(name)


def device_param_spec(name):
    return _DEVICE_PARAM_SPECS_BY_NAME.get(name)


def table_schema(table):
    return TABLE_SCHEMAS.get(table)
