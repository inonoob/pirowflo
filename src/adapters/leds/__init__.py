"""LED add-on: addressable LEDs driven by a Bluetooth LED controller.

PiRowFlo connects to the controller as a Bluetooth client and tells it, a few times a second,
which look to show (colour, brightness, a pulse on every stroke); the controller draws the
effects itself. Off unless turned on in the System tab (see adapters/addons.py).

    protocol.py    the packets the controller understands
    effects.py     what the LEDs show for the rowing values (no Bluetooth, easy to test)
    controller.py  finds the controller, connects and sends the packets (thread)

This module keeps the connection state for the web page; it imports nothing heavy, so the live
status can read it without Bluetooth libraries.
"""

import threading
import time

_lock = threading.Lock()
_status = {"state": "off", "name": None, "address": None, "adapter": None, "since": None,
           "mode": None, "wanted": []}

# state: "off" (add-on not running), "searching", "connecting", "connected", "lost"
# mode: how the controller is picked (auto / fav / manual / pinned), wanted: the saved ones looked for


def set_status(state, **info):
    with _lock:
        if state != _status["state"]:
            _status["since"] = time.time()
        _status["state"] = state
        _status.update(info)


def status():
    with _lock:
        return dict(_status)
