"""The average time of the pull and of the recovery over the last strokes of a SmartRow.

An estimate over KEEP strokes, never the time of a single one. LATE_S comes from the Oarlink project
(github.com/oarlink/oarlink), measured there with a motion sensor on the handle.
"""

from collections import deque

KEEP = 10             # strokes in the average
LEAST = 5             # none before so many strokes
REST_S = 6            # no pull for so long: a rest, the average starts again
STEP_S = 0.05
BEFORE, AFTER = 40, 4          # steps looked at
PULL_S = (0.4, 1.7)            # what a pull can take
SHARE = 0.75                   # of the whole stroke, at most
LATE_S = 0.13                  # correction of the end of the pull


def on_time(pull, recovery):
    """Pull and recovery with the end of the pull corrected. The whole stroke stays the same."""
    return pull - LATE_S, recovery + LATE_S


class Rhythm:
    def __init__(self):
        self.metres = deque(maxlen=80)       # (moment, metres) of the last messages, about 8 s
        self.forget()

    def forget(self):
        self.metres.clear()
        self.pulls = deque(maxlen=KEEP)      # (moment, [metres at every step])

    def note(self, now, metres):
        """The distance at that moment."""
        if self.metres and metres < self.metres[-1][1]:          # reset
            self.forget()
        self.metres.append((now, metres))

    def pull(self, at):
        """A pull ended at that moment; call it AFTER steps later. Returns (pull, recovery) in s, the
        average of the last strokes, or None if that isn't known (yet)."""
        if self.pulls and not 0 < at - self.pulls[-1][0] < REST_S:
            self.pulls.clear()
        row = self._row(at)
        if row:
            self.pulls.append((at, row))
        if len(self.pulls) < LEAST:
            return None
        times = [p[0] for p in self.pulls]
        gaps = sorted(b - a for a, b in zip(times, times[1:]))
        usual = gaps[len(gaps) // 2]
        gaps = [g for g in gaps if g < 1.6 * usual]              # longer: a stroke in between was lost
        whole = sum(gaps) / len(gaps)
        first = max(0, BEFORE - int((whole - 0.1) / STEP_S))     # not into the pull before it
        rows = [p[1][first:] for p in self.pulls]
        pull = self._start([sum(r[i] - r[0] for r in rows) / len(rows) for i in range(len(rows[0]))], BEFORE - first)
        if pull is None or not PULL_S[0] <= pull <= min(PULL_S[1], SHARE * whole):
            return None
        return on_time(pull, whole - pull)

    def _row(self, at):
        """The distance at every step around a moment, or None if it isn't known."""
        seen = list(self.metres)
        first = at - BEFORE * STEP_S
        if not seen or seen[0][0] > first:
            return None
        out, k = [], 0
        for i in range(BEFORE + AFTER + 1):
            t = first + i * STEP_S + 1e-6
            while k + 1 < len(seen) and seen[k + 1][0] <= t:
                k += 1
            out.append(seen[k][1])
        return out

    @staticmethod
    def _start(p, at):
        """How long before step number at the pull started, in s: the best fit (least squares)."""
        n = len(p)
        rest, ramp = [0.0] * (n + 1), [0.0] * (n + 1)            # sums of p and of i * p from step k on
        for i in range(n - 1, -1, -1):
            rest[i], ramp[i] = rest[i + 1] + p[i], ramp[i + 1] + i * p[i]
        ones = lambda k: k * (k + 1) // 2                        # 0 + 1 + ... + k
        squares = lambda k: k * (k + 1) * (2 * k + 1) // 6
        best = None
        for s in range(3, at - 5):
            for e in range(s + 6, at + 1):
                d, left = e - s, n - 1 - e                       # steps in it, and after it
                fp = ramp[s] - ramp[e] - s * (rest[s] - rest[e]) + d * rest[e]
                sp = ramp[0] - fp
                ff = squares(d) + left * d * d
                fs = s * ones(d) + d * (left * s + ones(left))
                ss = squares(n - 1) - ff - 2 * fs
                det = ff * ss - fs * fs
                if det <= 0:
                    continue
                fast, slow = (fp * ss - sp * fs) / det, (sp * ff - fp * fs) / det
                gain = fast * fp + slow * sp                     # the larger, the better the fit
                if fast > 1.3 * slow and (best is None or gain > best[0]):
                    best = gain, s
        return best and (at - best[1]) * STEP_S
