"""Settings of the OLED screen (settings.ini): pins, fonts and which input/outputs PiRowFlo uses."""

import configparser
import os
import pathlib

DEFAULT_PATH = str(pathlib.Path(__file__).parent.absolute()) + '/settings.ini'
INTERFACE_LABELS = {"sr": "SmartRow", "s4": "S4", "ftms": "FTMS"}
PROGRAM_PREFIX = {"sr": "pirowflo_SR_SmartRow", "s4": "pirowflo_S4_Monitor", "ftms": "pirowflo_FTMS_Rower"}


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
        self.SmartRowOn = get("SmartRowOn", "0")
        self.S4MonitorOn = get("S4MonitorOn", "1")
        # FTMS rower (-i ftms). Settings files from before it have no FTMSOn: off then.
        self.FTMSOn = get("FTMSOn", "0")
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
        if self.FTMSOn:
            return "ftms"
        if self.SmartRowOn:
            return "sr"
        return "s4"

    def selectInterface(self, interface):
        """Use one input: "sr", "s4" or "ftms" (only one can be on)."""
        self.SmartRowOn = int(interface == "sr")
        self.S4MonitorOn = int(interface == "s4")
        self.FTMSOn = int(interface == "ftms")

    def toggleOutput(self, name):
        """Switch Bluetooth ("ble") or ANT+ ("ant") on or off; one of them always stays on."""
        if name == "ble":
            self.BluetoothOn = 0 if self.BluetoothOn else 1
            if not self.BluetoothOn:
                self.AntplusOn = 1
        else:
            self.AntplusOn = 0 if self.AntplusOn else 1
            if not self.AntplusOn:
                self.BluetoothOn = 1

    def outputs(self):
        return [n for n, on in (("ANT+", self.AntplusOn), ("BLE", self.BluetoothOn)) if on]

    def route_label(self, interface=None, outputs=None):
        """E.g. "FTMS > ANT+ BLE"."""
        interface = interface or self.interface
        outputs = self.outputs() if outputs is None else outputs
        return INTERFACE_LABELS.get(interface, interface) + " > " + " ".join(outputs)

    def save(self):
        if not self.config.has_section("PiRowFloSettings"):
            self.config.add_section("PiRowFloSettings")
        for key, value in (("SmartRowOn", self.SmartRowOn), ("S4MonitorOn", self.S4MonitorOn),
                           ("FTMSOn", self.FTMSOn), ("BluetoothOn", self.BluetoothOn),
                           ("AntplusOn", self.AntplusOn)):
            self.config.set("PiRowFloSettings", key, str(value))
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
                self.BluetoothOn, self.AntplusOn = outputs
                return True
        return False

    def program(self):
        """Name of the supervisord program for the chosen input and outputs."""
        if self.BluetoothOn and self.AntplusOn:
            suffix = "Bluetooth_AntPlus"
        elif self.BluetoothOn:
            suffix = "Bluetooth_only"
        else:
            suffix = "AntPlus_only"
        return PROGRAM_PREFIX[self.interface] + "_" + suffix
