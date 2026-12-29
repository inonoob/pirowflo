"""Which heart rate is used when both the rower and an ANT+ strap can send one (the choice is on the
Devices page, see devices.py)."""

from adapters import connstatus, devices

ROWER_TIMEOUT_S = 5      # without a heart rate from the rower
STRAP_TIMEOUT_S = 30     # without a beat from the ANT+ strap


class HeartRate:

    def __init__(self):
        self.choice = devices.hr_source()            # auto, rower or ant
        self.source = None
        self.heard = {"rower": (0, None), "ant": (0, None)}      # (bpm, when)

    def rower(self, bpm, now):
        """bpm 0 or 255: the rower has none."""
        if 0 < bpm < 0xFF:
            self.heard["rower"] = (bpm, now)

    def strap(self, bpm, now):
        self.heard["ant"] = (bpm, now)

    def now(self, now):
        """The heart rate in bpm, 0 if there is none."""
        for source, limit in (("rower", ROWER_TIMEOUT_S), ("ant", STRAP_TIMEOUT_S)):
            bpm, at = self.heard[source]
            if bpm and at is not None and now - at < limit and self.choice in ("auto", source):
                break
        else:
            bpm, source = 0, None
        if source != self.source:
            self.source = source
            connstatus.hr_source(source, self.choice)
        return bpm
