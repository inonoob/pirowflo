"""An app's Reset: what the apps see goes back to 0.

During a session the rower itself is not reset: that would cut the training in two, and set the watch and
the rowing page back too. So the totals at the moment of the Reset are taken off what the apps get. FTMS
rowers can't be reset at all.
"""

from adapters import workout

TOTALS = ("total_distance_m", "total_strokes", "total_kcal", "elapsedtime")
AVERAGES = ("pace_avg", "watts_avg")     # the rower's own ones: of the whole session, not since the Reset


class AppTotals:

    def __init__(self):
        self.base = None          # the rower's totals at the Reset, None = the apps get them as they are
        self.last = None

    def reset(self):
        """An app asks for a Reset. False if the rower itself is to be reset too: no session runs, or so
        little was rowed that it would not be saved."""
        self.base = self.last
        now = workout.current
        return bool(self.last) and now.state == workout.ACTIVE and not now.short

    def view(self, values):
        """What the apps get of the rower's values (whole numbers)."""
        self.last = {k: values.get(k, 0) for k in TOTALS}
        if self.base and any(self.last[k] < self.base[k] for k in TOTALS):      # the rower is back at 0
            self.base = None
        if not self.base:
            return values
        return dict(values, **{k: self.last[k] - self.base[k] for k in TOTALS}, **dict.fromkeys(AVERAGES, 0))
