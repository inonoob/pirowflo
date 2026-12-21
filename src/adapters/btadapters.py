"""Choose which Bluetooth adapter does which job.

PiRowFlo can use two radios: one hosts the BLE server (FTMS rower) that the
apps connect to, the other connects to the SmartRow pulley or an FTMS rower
as a client.
Giving each job its own radio is what the README asks for on a Pi with
built-in Bluetooth plus a USB dongle.

Defaults:
- Two or more USB dongles: the first dongle hosts the BLE server, the second one
  connects to the rower. The built-in radio is left free (shared with Wi-Fi, and only
  Bluetooth 4.2 on a Pi Zero 2 W). "First" is by USB port, so it does not change
  when the hci numbers swap after a reboot or a replug.
- Otherwise the BLE server is on the built-in radio (without one, the first adapter),
  and the rower connection on the USB dongle; with only one radio, that radio does both.
- The LED add-on (adapters/leds/) connects to its LED controller as a client too. It shares
  the radio of the rower connection, except with the add-on on, two or more USB dongles and a
  built-in radio: then the built-in radio hosts the BLE server, the first dongle (by USB port)
  connects to the LED controller and the second one to the rower. The LED controller sits
  far from the Pi and the built-in radio (Bluetooth 4.2, antenna shared with the Wi-Fi) lost
  it every few seconds, while the apps connect fine to it.

Override with environment variables, e.g. in supervisord.conf:
    PIROWFLO_BLE_ADAPTER=hci0
    PIROWFLO_SMARTROW_ADAPTER=hci1
    PIROWFLO_FTMS_ADAPTER=hci1
    PIROWFLO_LED_ADAPTER=hci0
"""

import glob
import logging
import os
import re
import shutil
import subprocess
import time

logger = logging.getLogger(__name__)

SYSFS_BLUETOOTH = "/sys/class/bluetooth"


def _adapters():
    # Active connections show up here too, as e.g. "hci0:64"; keep only the adapters.
    names = [os.path.basename(p) for p in glob.glob(os.path.join(SYSFS_BLUETOOTH, "hci*"))]
    names = [name for name in names if re.fullmatch(r"hci\d+", name)]
    return sorted(names, key=lambda name: int(name[3:]))


def _is_usb(name):
    return "/usb" in os.path.realpath(os.path.join(SYSFS_BLUETOOTH, name))


def _usb_adapters(names):
    """The USB adapters among names, in the order of their USB ports (stable across reboots)."""
    usb = [n for n in names if _is_usb(n)]
    return sorted(usb, key=lambda n: os.path.realpath(os.path.join(SYSFS_BLUETOOTH, n)))


def _leds_on():
    try:
        from adapters import addons
        return bool(addons.leds()["enabled"])
    except Exception:  # never stop the rower for the add-on
        return False


def _led_layout(names):
    """(server, LED radio, rower radio) when the LED add-on gets a dongle of its own, else None."""
    usb = _usb_adapters(names)
    built_in = [n for n in names if not _is_usb(n)]
    if len(usb) >= 2 and built_in and _leds_on():
        return built_in[0], usb[0], usb[1]
    return None


def _default_server(names):
    layout = _led_layout(names)
    if layout:
        return layout[0]
    usb = _usb_adapters(names)
    if len(usb) >= 2:
        return usb[0]
    built_in = [n for n in names if not _is_usb(n)]
    return (built_in or names or ["hci0"])[0]


def _default_client(names, server):
    layout = _led_layout(names)
    if layout and layout[2] != server:
        return layout[2]
    others = [n for n in names if n != server]
    return (_usb_adapters(others) or others or [server])[0]


def server_adapter():
    """Adapter name (e.g. 'hci0') for the BLE server."""
    name = os.environ.get("PIROWFLO_BLE_ADAPTER") or _default_server(_adapters())
    logger.info("BLE server adapter: %s", name)
    return name


def _client_adapter(variable, label):
    name = os.environ.get(variable)
    if not name:
        name = _default_client(_adapters(), server_adapter())
    logger.info("%s client adapter: %s", label, name)
    return name


def smartrow_adapter():
    """Adapter name (e.g. 'hci1') for the connection to the SmartRow pulley."""
    return _client_adapter("PIROWFLO_SMARTROW_ADAPTER", "SmartRow")


def ftms_adapter():
    """Adapter name (e.g. 'hci1') for the connection to an FTMS rower."""
    return _client_adapter("PIROWFLO_FTMS_ADAPTER", "FTMS rower")


def _default_leds(names, server):
    layout = _led_layout(names)
    if layout and layout[1] != server:
        return layout[1]
    return _default_client(names, server)


def leds_adapter():
    """Adapter name for the connection to the LED controller (LED add-on)."""
    name = os.environ.get("PIROWFLO_LED_ADAPTER")
    if not name:
        names = _adapters()
        name = _default_leds(names, os.environ.get("PIROWFLO_BLE_ADAPTER") or _default_server(names))
    logger.info("LED controller client adapter: %s", name)
    return name


def rower_adapter(interface):
    """The adapter of the rower connection for an input ("sr", "ftms"), None for the S4 (USB)."""
    if interface == "sr":
        return smartrow_adapter()
    if interface == "ftms":
        return ftms_adapter()
    return None


class AdapterError(Exception):
    """The Bluetooth adapter is missing or cannot be switched on."""


def _rfkill(name):
    """(rfkill index, soft blocked, hard blocked) of the adapter, or None if not known."""
    for path in glob.glob(os.path.join(SYSFS_BLUETOOTH, name, "rfkill*")):
        index = os.path.basename(path)[len("rfkill"):]
        if not index.isdigit():
            continue
        try:
            with open(os.path.join(path, "soft")) as f:
                soft = f.read().strip() == "1"
            with open(os.path.join(path, "hard")) as f:
                hard = f.read().strip() == "1"
        except OSError:
            return None
        return index, soft, hard
    return None


def unblock(name):
    """Lift an rfkill soft block on the adapter (Raspberry Pi OS can boot with Bluetooth
    blocked, e.g. after moving the SD card to another Pi). BlueZ cannot switch a blocked
    adapter on; it only answers "Failed"."""
    state = _rfkill(name)
    if not state:
        return
    index, soft, hard = state
    if hard:
        raise AdapterError("Bluetooth adapter %s is hard blocked by rfkill (a switch or the "
                           "firmware turned it off)" % name)
    if not soft:
        return
    logger.warning("Bluetooth adapter %s is blocked by rfkill, unblocking it", name)
    rfkill = shutil.which("rfkill") or "/usr/sbin/rfkill"  # sbin is not in every PATH
    # As the user first (works where install.sh made /dev/rfkill writable for the bluetooth
    # group), then with sudo without a password (the default user on Raspberry Pi OS).
    error = None
    for cmd in ([rfkill, "unblock", index], ["sudo", "-n", rfkill, "unblock", index]):
        try:
            subprocess.run(cmd, check=True, timeout=5,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            break
        except (OSError, subprocess.SubprocessError) as e:
            error = error or e
    else:
        raise AdapterError("Bluetooth adapter %s is blocked by rfkill and could not be "
                           "unblocked (%s). Run 'sudo rfkill unblock bluetooth'" % (name, error))
    time.sleep(0.5)  # BlueZ sees the adapter again


def power_on(name, timeout=3):
    """Switch the adapter on if it is off (e.g. a USB dongle after a reboot or a replug).

    Raises AdapterError with a hint when BlueZ does not know the adapter or refuses to switch
    it on (blocked by rfkill, or the dongle failed to start)."""
    import dbus
    unblock(name)
    bus = dbus.SystemBus()
    try:
        props = dbus.Interface(bus.get_object("org.bluez", "/org/bluez/" + name),
                               "org.freedesktop.DBus.Properties")
        if props.Get("org.bluez.Adapter1", "Powered"):
            return
        logger.info("Bluetooth adapter %s is switched off, switching it on", name)
        props.Set("org.bluez.Adapter1", "Powered", dbus.Boolean(True))
    except dbus.exceptions.DBusException as e:
        raise AdapterError("Bluetooth adapter %s could not be switched on (%s). "
                           "Check it with 'rfkill list' and 'bluetoothctl list'" % (name, e))
    end = time.time() + timeout
    while time.time() < end:
        if props.Get("org.bluez.Adapter1", "Powered"):
            return
        time.sleep(0.2)
    raise AdapterError("Bluetooth adapter %s did not switch on within %d s" % (name, timeout))


def search(found, find, *args):
    """Thread body: found["mac"] = find(*args), or found["error"] if the search fails, so the
    caller does not wait for ever on a search thread that died."""
    try:
        found["mac"] = find(*args)
    except Exception as e:
        found["error"] = e
