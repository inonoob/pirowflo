"""Settings of the OLED screen (settings.ini): pins, fonts and which input/outputs PiRowFlo uses."""

import configparser
import os
import pathlib

DEFAULT_PATH = str(pathlib.Path(__file__).parent.absolute()) + '/settings.ini'
INTERFACE_LABELS = {"sr": "SmartRow", "s4": "S4", "ftms": "FTMS", "fec": "ANT+ rower",
                    "pmusb": "PM5 USB", "pmble": "PM5 BT"}
PROGRAM_PREFIX = {"sr": "pirowflo_SR_SmartRow", "s4": "pirowflo_S4_Monitor", "ftms": "pirowflo_FTMS_Rower",
                  "fec": "pirowflo_ANT_Rower", "pmusb": "pirowflo_PM5_USB", "pmble": "pirowflo_PM5_Bluetooth"}
# in settings.ini, one of them is on
KEYS = {"sr": "SmartRowOn", "s4": "S4MonitorOn", "ftms": "FTMSOn", "fec": "AntRowerOn", "pmusb": "Pm5UsbOn",
        "pmble": "Pm5BluetoothOn"}


class Settings():
    def __init__(self, path=DEFAULT_PATH):
        self.path = path
        self.config = configparser.ConfigParser()
        self.config.read(self.path)
        self.mtime = self._mtime()

        self.font_icons = self.config.get("Fonts", "icons")
        self.font_text = self.config.get("Fonts", "text")

        self._read_choice()

    def _mtime(self):
        try:
            return os.stat(self.path).st_mtime
        except OSError:
            return None

    def reload_if_changed(self):
        """Read the choice again if the web page changed settings.ini. True if it did."""
        mtime = self._mtime()
        if mtime == self.mtime:
            return False
        self.mtime = mtime
        before = self.program()
        fresh = configparser.ConfigParser()
        fresh.read(self.path)
        if fresh.has_section("PiRowFloSettings"):
            if not self.config.has_section("PiRowFloSettings"):
                self.config.add_section("PiRowFloSettings")
            for key, value in fresh.items("PiRowFloSettings"):
                self.config.set("PiRowFloSettings", key, value)
        self._read_choice()
        return self.program() != before

    def _read_choice(self):
        def get(key, default):
            return int(self.config.get("PiRowFloSettings", key, fallback=default))
        # Older settings files don't have all of them: off then. The S4 when none is on.
        for interface, key in KEYS.items():
            setattr(self, key, get(key, "1" if interface == "s4" else "0"))
        self.BluetoothOn = get("BluetoothOn", "1")
        self.AntplusOn = get("AntplusOn", "0")
        # chosen on the web page (System); 0 = never
        self.saver_minutes = get("SaverMinutes", "5")
        if not (self.BluetoothOn or self.AntplusOn):
            self.BluetoothOn = 1

    def pin(self, name):
        return int(self.config.get('Pins', name))

    @property
    def interface(self):
        return next((i for i, key in KEYS.items() if i != "s4" and getattr(self, key)), "s4")

    def selectInterface(self, interface):
        """Use one input of KEYS (only one can be on)."""
        for i, key in KEYS.items():
            setattr(self, key, int(i == interface))

    def toggleOutput(self, name):
        """Switch Bluetooth ("ble") or ANT+ ("ant") on or off; one of them always stays on. Nothing to
        switch with an ANT+ rower: it sends ANT+ itself."""
        if self.interface == "fec":
            return
        if name == "ble":
            self.BluetoothOn = 0 if self.BluetoothOn else 1
            if not self.BluetoothOn:
                self.AntplusOn = 1
        else:
            self.AntplusOn = 0 if self.AntplusOn else 1
            if not self.AntplusOn:
                self.BluetoothOn = 1

    def outputs(self):
        if self.interface == "fec":
            return ["BLE"]
        return [n for n, on in (("ANT+", self.AntplusOn), ("BLE", self.BluetoothOn)) if on]

    def route_label(self, interface=None, outputs=None):
        """E.g. "FTMS > ANT+ BLE"."""
        interface = interface or self.interface
        outputs = self.outputs() if outputs is None else outputs
        return INTERFACE_LABELS.get(interface, interface) + " > " + " ".join(outputs)

    def save(self):
        if not self.config.has_section("PiRowFloSettings"):
            self.config.add_section("PiRowFloSettings")
        for key in list(KEYS.values()) + ["BluetoothOn", "AntplusOn"]:
            self.config.set("PiRowFloSettings", key, str(getattr(self, key)))
        # the web page may have changed this one since the file was read
        fresh = configparser.ConfigParser()
        fresh.read(self.path)
        minutes = fresh.get("PiRowFloSettings", "SaverMinutes", fallback=None)
        if minutes is not None:
            self.config.set("PiRowFloSettings", "SaverMinutes", minutes)
            self._read_choice()
        with open(self.path, "w") as f:
            self.config.write(f)
        self.mtime = self._mtime()

    def adopt(self, program):
        """Take over the input and outputs of a running program, e.g. one started from the web
        page, so the screen shows and restarts the same set-up. True if anything changed."""
        for interface, prefix in PROGRAM_PREFIX.items():
            if program and program.startswith(prefix + "_"):
                suffix = program[len(prefix) + 1:]
                outputs = {"Bluetooth_AntPlus": (1, 1), "Bluetooth_only": (1, 0),
                           "AntPlus_only": (0, 1)}.get(suffix)
                if not outputs or program == self.program():
                    return False
                self.selectInterface(interface)
                if interface == "fec":      # keeps the outputs of the other inputs
                    return True
                self.BluetoothOn, self.AntplusOn = outputs
                return True
        return False

    def program(self):
        """Name of the supervisord program for the chosen input and outputs."""
        if self.interface == "fec":
            suffix = "Bluetooth_only"
        elif self.BluetoothOn and self.AntplusOn:
            suffix = "Bluetooth_AntPlus"
        elif self.BluetoothOn:
            suffix = "Bluetooth_only"
        else:
            suffix = "AntPlus_only"
        return PROGRAM_PREFIX[self.interface] + "_" + suffix
