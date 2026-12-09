"""Choose which Bluetooth adapter does which job.

PiRowFlo can use two radios: one hosts the BLE server (FTMS rower) that the
apps connect to, the other connects to the SmartRow pulley or an FTMS rower
as a client.
Giving each job its own radio is what the README asks for on a Pi with
built-in Bluetooth plus a USB dongle.

Defaults:
- BLE server: the first adapter that is not on USB (the Pi's built-in
  radio); without one, the first adapter.
- SmartRow or FTMS rower client: the first USB adapter that is not the BLE server; then
  any other adapter; with only one radio, that radio (the old behaviour).

Override with environment variables, e.g. in supervisord.conf:
    PIROWFLO_BLE_ADAPTER=hci0
    PIROWFLO_SMARTROW_ADAPTER=hci1
    PIROWFLO_FTMS_ADAPTER=hci1
"""

import glob
import logging
import os
import re

logger = logging.getLogger(__name__)

SYSFS_BLUETOOTH = "/sys/class/bluetooth"


def _adapters():
    # Active connections show up here too, as e.g. "hci0:64"; keep only the adapters.
    names = [os.path.basename(p) for p in glob.glob(os.path.join(SYSFS_BLUETOOTH, "hci*"))]
    names = [name for name in names if re.fullmatch(r"hci\d+", name)]
    return sorted(names, key=lambda name: int(name[3:]))


def _is_usb(name):
    return "/usb" in os.path.realpath(os.path.join(SYSFS_BLUETOOTH, name))


def server_adapter():
    """Adapter name (e.g. 'hci0') for the BLE server."""
    name = os.environ.get("PIROWFLO_BLE_ADAPTER")
    if not name:
        names = _adapters()
        built_in = [n for n in names if not _is_usb(n)]
        name = (built_in or names or ["hci0"])[0]
    logger.info("BLE server adapter: %s", name)
    return name


def _client_adapter(variable, label):
    name = os.environ.get(variable)
    if not name:
        server = server_adapter()
        others = [n for n in _adapters() if n != server]
        usb = [n for n in others if _is_usb(n)]
        name = (usb or others or [server])[0]
    logger.info("%s client adapter: %s", label, name)
    return name


def smartrow_adapter():
    """Adapter name (e.g. 'hci1') for the connection to the SmartRow pulley."""
    return _client_adapter("PIROWFLO_SMARTROW_ADAPTER", "SmartRow")


def ftms_adapter():
    """Adapter name (e.g. 'hci1') for the connection to an FTMS rower."""
    return _client_adapter("PIROWFLO_FTMS_ADAPTER", "FTMS rower")
