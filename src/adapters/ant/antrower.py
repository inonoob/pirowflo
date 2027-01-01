"""ANT+ rower as data source, for example a Concept2 PM5: listen to its ANT+ FE data and hand the
values to the BLE thread.

PiRowFlo only listens, so the rower's own Bluetooth stays free (ErgData on a PM5). It doesn't send
ANT+ itself with this input: a watch takes the rower directly, and would else see two of them.

What is read (ANT+ FE profile, Rev 5.0): page 16 (time, distance, speed, heart rate), page 22
(strokes, stroke rate, power), page 18 (calories, optional) and page 80 (the maker). The totals come
as one rolling byte each, so the metres count from the moment PiRowFlo hears the rower: what was
rowed before that is not known. There is no force curve and no length of the pull over ANT+.

The first rower heard is taken, or the saved one (devices.py, kind "fec", by its ANT+ device number).
PIROWFLO_ANT_ROWER_DEVICE=<number> uses only that rower. Other machines (bikes, treadmills) are skipped.

Written from the profile and tested with made-up messages only, not on a real PM5 yet.
"""

import logging
import os
import struct
import threading
import time
from copy import deepcopy

from adapters import connstatus, devices, heartrate
from . import antdongle as ant
from . import waterrowerant

logger = logging.getLogger(__name__)

ROWER = 22                    # equipment type in page 16
ASLEEP, READY, IN_USE, FINISHED = 1, 2, 3, 4
MAKERS = {40: "Concept2"}     # ANT+ manufacturer ids, page 80
NAME = "ANT+ rower"

STANDSTILL_S = 10             # without a new stroke or metre (as for the other rowers)
RESTART_MAX = 20              # a rower that went back to 0 can't be further than this yet
LOST_S = 5                    # without a message: the connection counts as lost
MAX_SPEED = 10                # m/s; faster than any rower
MAX_SKIPPED = 4               # as many as the stick can leave out

MSG_CLOSE_CHANNEL = 0x4C
MSG_ADD_CHANNEL_ID = 0x59     # to the stick's list of devices ...
MSG_CONFIG_LIST = 0x5A        # ... that this channel leaves out


class Rolling:
    """A total from its rolling byte.

    per_s: the fastest it can go up. A bigger step means that the rower went back to 0.
    slack: allowed on top of that, for values that come in lumps."""

    def __init__(self, per_s, slack):
        self.per_s = per_s
        self.slack = slack
        self.raw = None
        self.at = None
        self.total = 0

    def update(self, raw, now, rate):
        """False if the rower went back to 0. rate: how fast it was going up, to know how often the
        byte rolled over while nothing was heard."""
        if self.raw is None:
            self.raw, self.at = raw, now
            return True
        step, gap = (raw - self.raw) % 256, max(0, now - self.at)
        if step > gap * self.per_s + self.slack:
            return False
        self.raw, self.at = raw, now
        self.total += step + 256 * max(0, round((rate * gap - step) / 256))
        return True

    def restart(self, raw, now):
        """The rower went back to 0 and is at raw now. raw None: its page is still to come."""
        if raw is None and self.raw is None:      # never heard, so there is nothing to follow
            return
        raw = raw or 0
        self.raw, self.at, self.total = raw, now, raw if raw <= RESTART_MAX else 0


class Decoder:
    """The rower's pages (8 bytes) in, PiRowFlo's values out."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.type = None              # equipment type, from page 16
        self.maker = None
        self.state = None             # FE state
        self.heart_rate = heartrate.HeartRate()
        self.metres = Rolling(MAX_SPEED, 15)
        self.quarters = Rolling(4, 12)               # elapsed time, in 0.25 s
        self.strokes = Rolling(1, 3)
        self.calories = Rolling(1, 3)
        self.own_calories = False     # the rower sends page 18 with calories
        self.speed = self.rate = self.watts = 0
        self._clear()

    def _clear(self):
        self.kcal = 0.0               # Concept2's formula, for a rower that sends no calories
        self.joules = 0.0
        self.counted_s = 0            # elapsed time that is in kcal and joules
        self.moved = None             # when the strokes or the metres last went up
        self.known = False            # the distance has been heard

    # --- the rower's messages ---

    def page(self, data):
        """One broadcast. True if it was a page of rowing data."""
        now, number = self.clock(), data[0]
        with self.lock:
            if number == 80:
                self.maker = struct.unpack_from("<H", data, 4)[0]
                return False
            if number == 16:
                self.type = data[1] & 0x1F
            elif number == 22:
                self.type = ROWER
            elif number != 18:
                return False
            if self.type != ROWER:
                return False
            was, self.state = self.state, data[7] >> 4 & 0x07
            {16: self._general, 18: self._metabolic, 22: self._rowing}[number](data, now, was)
            return True

    def _general(self, data, now, was):
        speed, bpm = struct.unpack_from("<H", data, 4)[0], data[6]
        self.speed = 0 if speed == 0xFFFF else speed / 1000
        self.heart_rate.rower(bpm, now)
        before = self.metres.total
        new = [(self.quarters, data[2], 4)]
        if data[7] & 0x04:                    # the rower sends its distance
            new.append((self.metres, data[3], self.speed))
        if not self._count(new, now, was):
            before = 0
        self.known = True
        if self.metres.total > before:
            self.moved = now
        self._energy()

    def _rowing(self, data, now, was):
        rate, watts = data[4], struct.unpack_from("<H", data, 5)[0]
        self.rate = 0 if rate == 0xFF else rate
        self.watts = 0 if watts == 0xFFFF else watts
        if data[7] & 0x01:                    # the rower sends its strokes
            before = self.strokes.total
            if not self._count([(self.strokes, data[3], self.rate / 60)], now, was):
                before = 0
            if self.strokes.total > before:
                self.moved = now

    def _metabolic(self, data, now, was):
        if data[7] & 0x01:
            if not self.own_calories:         # go on from what was calculated until now
                self.own_calories = True
                self.calories.total = int(self.kcal)
            self._count([(self.calories, data[6], 0)], now, was)

    def _count(self, new, now, was):
        """Add up the rolling bytes: [(total, byte, how fast it goes up), ...]. False if the rower
        started again at 0: then everything does.

        A step that is too big means that, and so does a 0 while the rower is ready for a new
        workout (after 250 m, going back to 0 reads as only 6 m more)."""
        zeroed = self.state == READY and any(raw == 0 and total.raw for total, raw, _rate in new)
        rolls = self.state == IN_USE and was == IN_USE      # else it may have stood still meanwhile
        if not zeroed and all(total.update(raw, now, rate if rolls else 0) for total, raw, rate in new):
            return True
        logger.info("ANT+ rower: back to 0, a new workout")
        for total in (self.metres, self.quarters, self.strokes, self.calories):
            total.restart(None, now)          # the other pages follow
        self._clear()
        for total, raw, _rate in new:
            total.restart(raw, now)
        return False

    def _energy(self):
        """kcal and work over the elapsed time since the last call, as for the SmartRow."""
        elapsed = self.quarters.total / 4
        step, self.counted_s = max(0, elapsed - self.counted_s), elapsed
        if self.watts:
            self.kcal += step * (self.watts * 4 * 0.8604 + 300) / 3600
            self.joules += step * self.watts

    # --- everyone else ---

    def external_heart_rate(self, bpm):
        with self.lock:
            self.heart_rate.strap(bpm, self.clock())

    def values(self):
        """The values in PiRowFlo's units, as the other adapters hand them out."""
        with self.lock:
            now = self.clock()
            rowing = self.state == IN_USE and self.moved is not None and now - self.moved < STANDSTILL_S
            elapsed, metres = self.quarters.total / 4, self.metres.total
            watts = self.watts if rowing else 0
            hour = watts * 4 * 0.8604 + 300 if watts else 0
            return {
                'stroke_rate': self.rate * 2 if rowing else 0,         # 0.5/min
                'total_strokes': self.strokes.total,
                'total_distance_m': metres,
                'instantaneous pace': round(500 / self.speed) if rowing and self.speed else 0,
                'speed': round(self.speed * 100) if rowing else 0,     # cm/s
                'watts': watts,
                'total_kcal': self.calories.total if self.own_calories else round(self.kcal),
                'total_kcal_hour': round(hour),
                'total_kcal_min': round(hour / 60),
                'heart_rate': self.heart_rate.now(now),
                'elapsedtime': int(elapsed),
                'work': 0,
                'stroke_length': 0,
                'force': 0,
                'watts_avg': round(self.joules / elapsed) if elapsed else 0,
                'pace_avg': round(500 * elapsed / metres) if metres else 0,
                'totals_known': self.known,
            }


class RowerChannel:
    """The stick's channel to the rower: which one to listen to, and whether it is heard.

    As for the heart rate strap (waterrowerant.HrChannel): number 0 takes the first one heard, and in
    Favourites any rower is taken when the saved one isn't heard in FAV_WAIT_S."""

    def __init__(self, dongle, decoder, clock=time.monotonic, data=None):
        self.dongle = dongle
        self.decoder = decoder
        self.clock = clock
        self.channel = dongle.channel_FE_s
        pin = os.environ.get("PIROWFLO_ANT_ROWER_DEVICE", "").strip()
        if pin:
            self.mode, self.number, wanted = "pinned", int(pin), ["#" + pin]
        else:
            data = devices.load_for("fec") if data is None else data
            self.mode, targets = devices.rower_targets("fec", data)
            self.number = int(targets[0]["address"]) if targets else 0
            wanted = [d["nick"] for d in targets[:1]]
        connstatus.rower_mode(self.mode, wanted)
        self.skipped = []             # device numbers of machines that are no rower
        self.paired = None            # device number of the rower
        self.connected = False
        self.last_heard = self.last_request = None
        self.opened = None

    def open(self):
        d, ch = self.dongle, self.channel
        messages = [d.msg42_AssignChannel(ch, d.ChannelType_BidirectionalReceive, NetworkNumber=0x00),
                    d.msg51_ChannelID(ch, self.number, d.DeviceTypeID_FE, 0)]
        if not self.number and self.skipped:
            messages += [d.ComposeMessage(MSG_ADD_CHANNEL_ID, struct.pack("<BHBBB", ch, n, d.DeviceTypeID_FE, 0, i))
                         for i, n in enumerate(self.skipped)]
            messages.append(d.ComposeMessage(MSG_CONFIG_LIST, struct.pack("<BBB", ch, len(self.skipped), 1)))
        messages += [d.msg45_ChannelRfFrequency(ch, d.RfFrequency_2457Mhz),
                     d.msg43_ChannelPeriod(ch, ChannelPeriod=8192),      # 4 Hz
                     d.msg44_ChannelSearchTimeout(ch, 255),              # keeps looking
                     d.msg4B_OpenChannel(ch)]
        d.Write(messages)
        self.opened = self.clock()
        self.last_heard = self.last_request = None
        logger.info("ANT+ rower: looking for %s", "#%d" % self.number if self.number else "any rower")

    def _reopen(self):
        d, ch = self.dongle, self.channel
        d.Write([d.ComposeMessage(MSG_CLOSE_CHANNEL, struct.pack("<B", ch))], False, False)
        time.sleep(0.5)
        d.Write([d.msg41_UnassignChannel(ch)], False, False)
        time.sleep(0.2)
        self.paired = None
        self.decoder.type = None
        self.open()

    def message(self, msg_id, channel, info):
        """Handle a message from the stick."""
        d = self.dongle
        if channel != self.channel:
            return
        if msg_id == d.msgID_ChannelID and len(info) >= 5:
            number = d.unmsg51_ChannelID(bytes(info[:5]))[1]
            if number:
                self.paired = number
        elif msg_id in (d.msgID_BroadcastData, d.msgID_AcknowledgedData) and len(info) >= 9:
            self.last_heard = self.clock()
            if self.decoder.page(bytes(info[1:9])):
                connstatus.input_data()

    def tick(self):
        """Call regularly from the ANT+ loop."""
        now, d = self.clock(), self.dongle
        if self.last_heard is None:
            if self.mode == "fav" and self.number and now - self.opened > devices.FAV_WAIT_S:
                logger.info("ANT+ rower: #%d not heard in %d s, taking any rower", self.number, devices.FAV_WAIT_S)
                self.number = 0
                self._reopen()
            return
        if now - self.last_heard > LOST_S:
            if self.connected:
                self.connected = False
                connstatus.set_input("lost")
            return
        if not self.paired and (self.last_request is None or now - self.last_request > 1):
            self.last_request = now
            d.Write([d.msg4D_RequestMessage(self.channel, d.msgID_ChannelID)], False, False)
        if not self.paired or self.decoder.type is None:
            return
        if self.decoder.type != ROWER:
            self._not_a_rower()
        elif not self.connected:
            self.connected = True
            name = " ".join([MAKERS[self.decoder.maker], "rower"]) if self.decoder.maker in MAKERS else NAME
            address = str(self.paired)
            connstatus.seen("fec", name, address)
            connstatus.set_input("connected", name=name, address=address)
        elif self.decoder.maker in MAKERS and connstatus.input_info().get("name") == NAME:
            # the maker's page comes only now and then
            name = MAKERS[self.decoder.maker] + " rower"
            connstatus.seen("fec", name, str(self.paired))
            connstatus.set_input("connected", name=name)

    def _not_a_rower(self):
        if self.number:               # chosen by the user: say so once, and wait
            if self.number not in self.skipped:
                self.skipped.append(self.number)
                logger.warning("ANT+ rower: #%d is no rower (equipment type %d)", self.number, self.decoder.type)
            return
        logger.info("ANT+ rower: skipping #%d, it is no rower (equipment type %d)", self.paired, self.decoder.type)
        self.skipped = (self.skipped + [self.paired])[-MAX_SKIPPED:]
        self._reopen()


def listen(dongle, decoder):
    """The ANT+ loop: the rower and the heart rate strap. Runs in its own thread, as reading blocks
    while the stick is unplugged."""
    rower = RowerChannel(dongle, decoder)
    hr = waterrowerant.HrChannel(dongle)

    def begin():
        dongle.ApplicationRestart()
        dongle.Calibrate()
        time.sleep(0.25)
        rower.open()
        time.sleep(0.25)
        hr.open()

    begin()
    connstatus.ant_state("listening")
    while True:
        for _came, message in dongle.Listen(waterrowerant.ROUND_S):
            _s, _l, msg_id, info, _c, _r, channel, page = dongle.DecomposeMessage(message)
            rower.message(msg_id, channel, info)
            if hr.message(msg_id, channel, page, info):
                connstatus.ant_heard(hr=True)
                if page & 0x7F in (0, 1, 2, 3, 4, 5, 6, 7) and not connstatus.ble_strap_used():
                    decoder.external_heart_rate(dongle.msgUnpage_Hrm(info)[7])
        rower.tick()
        hr.tick()
        if dongle.DongleReconnected:       # the stick was unplugged and has forgotten its channels
            logger.info("ANT+: the stick is back")
            begin()


def main(in_q, ble_out_q, ant_out_q):
    connstatus.set_input("searching", name=None, address=None)
    dongle = ant.clsAntDongle()
    if not dongle.OK:
        connstatus.ant_state("error")
        raise RuntimeError("ANT+ dongle not ready: %s" % dongle.Message)
    logger.info(dongle.Message)
    decoder = Decoder()
    reader = threading.Thread(target=listen, args=(dongle, decoder), daemon=True)
    reader.start()
    while reader.is_alive():
        while not in_q.empty():
            parts = in_q.get().split()     # "reset_ble": a PM5 can't be set back to 0 by listening
            if parts and parts[0] == "hr":                                      # a Bluetooth strap
                decoder.external_heart_rate(int(parts[1]))
        values = decoder.values()
        ble_out_q.append(deepcopy(values))
        ant_out_q.append(values)
        time.sleep(0.1)
    raise RuntimeError("the ANT+ loop stopped")
