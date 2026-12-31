"""Table models and controller model detection on top of pyzkaccess.

SDK imports stay lazy, see the package docstring.
"""

_WEEKDAYS = ("sun", "mon", "tue", "wed", "thu", "fri", "sat")


def table_model(table):
    """Return the pyzkaccess model class for a table name, or None."""
    from pyzkaccess import tables

    if table not in tables.__all__:
        return None
    model = getattr(tables, table)
    if table == "Timezone":
        _fix_weekday_segment_3(model)
    return model


def _fix_weekday_segment_3(model):
    # pyzkaccess (1.1 and 1.2) maps <day>_time3 to <Day>Time2, so segment 3
    # overwrites segment 2. The controller field is <Day>Time3 (PULL SDK
    # guide, attached table 4).
    for day in _WEEKDAYS:
        name = "%s_time3" % day
        raw_name = "%sTime3" % day.capitalize()
        getattr(model, name)._raw_name = raw_name
        model._fields_mapping[name] = raw_name


def detect_model(zk):
    """Match the door layout to the connected controller.

    pyzkaccess assumes a four-door C3-400 unless told otherwise, which adds
    doors that do not exist on a C3-100/C3-200.
    """
    from pyzkaccess.device import ZK100, ZKDevice

    # pyzkaccess gives the C3-100 lock relay number 2, which leaves door 1
    # without a lock. Relay numbers count per group, so it is lock relay 1.
    ZK100.relays_def = (1, 1)

    try:
        lock_count = zk.parameters.lock_count
    except ValueError:
        return  # firmware does not report LockCount: keep the default layout
    for model in ZKDevice.available_models:
        if len(model.doors_def) == lock_count:
            zk.device_model = model
            return
