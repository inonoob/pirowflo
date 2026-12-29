"""Concept2 PM5 as data source, over its USB cable or its own Bluetooth service."""

BASE_SERVICE_UUID = "ce060000-43e5-11e4-916c-0800200c9a66"       # in its advertisement
ROWING_SERVICE_UUID = "ce060030-43e5-11e4-916c-0800200c9a66"


def is_pm5(name, uuids):
    """Whether this Bluetooth device is a PM5 with its own service. "PM5 ... Row" is its FTMS side."""
    return BASE_SERVICE_UUID in uuids or ROWING_SERVICE_UUID in uuids or (
        str(name or "").upper().startswith("PM5") and not str(name).strip().upper().endswith("ROW"))
