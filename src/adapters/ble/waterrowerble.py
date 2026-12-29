#!/usr/bin/env python3

# ---------------------------------------------------------------------------
# Original code from the PunchThrough Repo espresso-ble
# https://github.com/PunchThrough/espresso-ble
# ---------------------------------------------------------------------------
#
import logging
from queue import Empty
import signal
import dbus
import dbus.exceptions
import dbus.mainloop.glib
import dbus.service
import struct

from adapters import btadapters, workout
from .ble import (
    Advertisement,
    Characteristic,
    Service,
    Application,
    find_adapter,
    Descriptor,
    Agent,
)
from .apptotals import AppTotals

MainLoop = None

try:
    from gi.repository import GLib

    MainLoop = GLib.MainLoop

except ImportError:
    import gobject as GObject

    MainLoop = GObject.MainLoop

DBUS_OM_IFACE = "org.freedesktop.DBus.ObjectManager"
DBUS_PROP_IFACE = "org.freedesktop.DBus.Properties"

GATT_SERVICE_IFACE = "org.bluez.GattService1"
GATT_CHRC_IFACE = "org.bluez.GattCharacteristic1"
GATT_DESC_IFACE = "org.bluez.GattDescriptor1"

LE_ADVERTISING_MANAGER_IFACE = "org.bluez.LEAdvertisingManager1"
LE_ADVERTISEMENT_IFACE = "org.bluez.LEAdvertisement1"

BLUEZ_SERVICE_NAME = "org.bluez"
GATT_MANAGER_IFACE = "org.bluez.GattManager1"

logger = logging.getLogger(__name__)

mainloop = None

class InvalidArgsException(dbus.exceptions.DBusException):
    _dbus_error_name = "org.freedesktop.DBus.Error.InvalidArgs"


class NotSupportedException(dbus.exceptions.DBusException):
    _dbus_error_name = "org.bluez.Error.NotSupported"


class NotPermittedException(dbus.exceptions.DBusException):
    _dbus_error_name = "org.bluez.Error.NotPermitted"


class InvalidValueLengthException(dbus.exceptions.DBusException):
    _dbus_error_name = "org.bluez.Error.InvalidValueLength"


class FailedException(dbus.exceptions.DBusException):
    _dbus_error_name = "org.bluez.Error.Failed"


def register_app_cb():
    logger.info("GATT application registered")


def register_app_error_cb(error):
    logger.critical("Failed to register application: " + str(error))
    mainloop.quit()

# Function is needed to trigger the reset of the waterrower. It puts the "reset_ble" into the queue (FIFO) in order
# for the WaterrowerInterface thread to get the signal to reset the waterrower.

# During a session the rower is left alone: only what the apps see goes back to 0 (apptotals.py).

app_totals = AppTotals()

def request_reset_ble():
    if app_totals.reset():
        logger.info("Reset by an app during a session: only the apps start at 0 again")
    else:
        out_q_reset.put("reset_ble")

def Convert_Waterrower_raw_to_byte():

    WRBytearray = []
    #print("Ble Values: {0}".format(WaterrowerValuesRaw))
    #todo refactor this part with the correct struct.pack e.g. 2 bytes use "H" instand of bitshifiting ?
    #print(WaterrowerValuesRaw)
    WRBytearray.append(struct.pack("B", (WaterrowerValuesRaw['stroke_rate'] & 0xff)))
    WRBytearray.append(struct.pack("B", (WaterrowerValuesRaw['total_strokes'] & 0xff)))
    WRBytearray.append(struct.pack("B", (WaterrowerValuesRaw['total_strokes'] & 0xff00) >> 8))
    WRBytearray.append(struct.pack("B", (WaterrowerValuesRaw['total_distance_m'] & 0xff)))
    WRBytearray.append(struct.pack("B", (WaterrowerValuesRaw['total_distance_m'] & 0xff00) >> 8))
    WRBytearray.append(struct.pack("B", (WaterrowerValuesRaw['total_distance_m'] & 0xff0000) >> 16))
    WRBytearray.append(struct.pack("B", (WaterrowerValuesRaw['instantaneous pace'] & 0xff)))
    WRBytearray.append(struct.pack("B", (WaterrowerValuesRaw['instantaneous pace'] & 0xff00) >> 8))
    WRBytearray.append(struct.pack("B", (WaterrowerValuesRaw['watts'] & 0xff)))
    WRBytearray.append(struct.pack("B", (WaterrowerValuesRaw['watts'] & 0xff00) >> 8))
    WRBytearray.append(struct.pack("B", (WaterrowerValuesRaw['total_kcal'] & 0xff)))
    WRBytearray.append(struct.pack("B", (WaterrowerValuesRaw['total_kcal'] & 0xff00) >> 8))
    # Energy per hour and per minute are not calculated by PiRowFlo. FTMS (4.8.1.12, 4.8.1.13)
    # requires 'Data Not Available' then: 0xFFFF and 0xFF, not 0.
    WRBytearray.append(struct.pack("B", 0xff))
    WRBytearray.append(struct.pack("B", 0xff))
    WRBytearray.append(struct.pack("B", 0xff))
    WRBytearray.append(struct.pack("B", (WaterrowerValuesRaw['heart_rate'] & 0xff)))
    WRBytearray.append(struct.pack("B", (WaterrowerValuesRaw['elapsedtime'] & 0xff)))
    WRBytearray.append(struct.pack("B", (WaterrowerValuesRaw['elapsedtime'] & 0xff00) >> 8))
    return WRBytearray


def average_rower_data(values):
    """Rower Data with only Average Pace and Average Power (flags 0x0051)."""
    return list(struct.pack('<HHh', 0x0051, values.get('avg_pace', 0), values.get('avg_watts', 0)))


class DeviceInformation(Service):
    DEVICE_INFORMATION_UUID = '180A'

    def __init__(self, bus, index):
        Service.__init__(self, bus, index, self.DEVICE_INFORMATION_UUID, True)
        self.add_characteristic(ManufacturerNameString(bus, 0, self))
        self.add_characteristic(ModelNumberString(bus, 1, self))
        self.add_characteristic(SerialNumberSring(bus,2,self))
        self.add_characteristic(HardwareRevisionString(bus,3,self))
        self.add_characteristic(FirmwareRevisionString(bus,4,self))
        self.add_characteristic(SoftwareRevisionString(bus, 5, self))


class ManufacturerNameString(Characteristic):
    MANUFACTURER_NAME_STRING_UUID = '2a29'

    def __init__(self, bus, index, service):
        Characteristic.__init__(
            self, bus, index,
            self.MANUFACTURER_NAME_STRING_UUID,
            ['read'],
            service)
        self.notifying = False
        self.ManuName = bytes('Waterrower', 'utf-8')
        self.value = dbus.Array(self.ManuName)  # ble com module waterrower software revision


    def ReadValue(self, options):
        print('ManufacturerNameString: ' + repr(self.value))
        return self.value

class ModelNumberString(Characteristic):
    MODEL_NUMBER_STRING_UUID = '2a24'

    def __init__(self, bus, index, service):
        Characteristic.__init__(
            self, bus, index,
            self.MODEL_NUMBER_STRING_UUID,
            ['read'],
            service)
        self.notifying = False
        self.ManuName = bytes('4', 'utf-8')
        self.value = dbus.Array(self.ManuName)  # ble com module waterrower software revision


    def ReadValue(self, options):
        print('ModelNumberString: ' + repr(self.value))
        return self.value

class SerialNumberSring(Characteristic):
    MANUFACTURER_NAME_STRING_UUID = '2a25'

    def __init__(self, bus, index, service):
        Characteristic.__init__(
            self, bus, index,
            self.MANUFACTURER_NAME_STRING_UUID,
            ['read'],
            service)
        self.notifying = False
        self.ManuName = bytes('0000', 'utf-8')
        self.value = dbus.Array(self.ManuName)  # ble com module waterrower software revision


    def ReadValue(self, options):
        print('SerialNumberSring: ' + repr(self.value))
        return self.value

class HardwareRevisionString(Characteristic):
    MANUFACTURER_NAME_STRING_UUID = '2a27'

    def __init__(self, bus, index, service):
        Characteristic.__init__(
            self, bus, index,
            self.MANUFACTURER_NAME_STRING_UUID,
            ['read'],
            service)
        self.notifying = False
        self.ManuName = bytes('2.2BLE', 'utf-8')
        self.value = dbus.Array(self.ManuName)  # ble com module waterrower software revision


    def ReadValue(self, options):
        print('HardwareRevisionString: ' + repr(self.value))
        return self.value

class FirmwareRevisionString(Characteristic):
    MANUFACTURER_NAME_STRING_UUID = '2a26'

    def __init__(self, bus, index, service):
        Characteristic.__init__(
            self, bus, index,
            self.MANUFACTURER_NAME_STRING_UUID,
            ['read'],
            service)
        self.notifying = False
        self.ManuName = bytes('0.30', 'utf-8')
        self.value = dbus.Array(self.ManuName)  # ble com module waterrower software revision


    def ReadValue(self, options):
        print('FirmwareRevisionString: ' + repr(self.value))
        return self.value

class SoftwareRevisionString(Characteristic):
    SOFTWARE_REVISION_STRING_UUID = '2a28'

    def __init__(self, bus, index, service):
        Characteristic.__init__(
            self, bus, index,
            self.SOFTWARE_REVISION_STRING_UUID,
            ['read'],
            service)
        self.notifying = False
        #self.value = [dbus.Byte(0), dbus.Byte(0), dbus.Byte(0), dbus.Byte(0)]  # ble com module waterrower software revision
        self.value = [dbus.Byte(0), dbus.Byte(0), dbus.Byte(0)]  # ble com module waterrower software revision

        self.value[0] = 0x34
        self.value[1] = 0x2E
        self.value[2] = 0x33
        #self.value[3] = 0x30

    def ReadValue(self, options):
        print('SoftwareRevisionString: ' + repr(self.value))
        return self.value

class FTMservice(Service):
    FITNESS_MACHINE_UUID = '1826'

    def __init__(self, bus, index):
        Service.__init__(self, bus, index, self.FITNESS_MACHINE_UUID, True)
        self.add_characteristic(FitnessMachineFeature(bus,0,self))
        self.add_characteristic(RowerData(bus, 1, self))
        status = FitnessMachineStatus(bus, 3, self)
        self.add_characteristic(FitnessMachineControlPoint(bus, 2, self, status))
        self.add_characteristic(status)
        training = TrainingStatus(bus, 4, self)
        self.add_characteristic(training)
        # The workout starts and ends (adapters/workout.py): tell the app. The listener runs in
        # the training recorder's thread; D-Bus is only used from the GLib main loop.
        WorkoutStatus(status, training).follow(workout.current)


class WorkoutStatus:
    """Tell FTMS apps when the workout starts and ends.

    FTMS 4.17 Fitness Machine Status: 0x04 "Started or Resumed by the User" at the first stroke,
    0x02 0x01 "Stopped or Paused by the User", parameter Stop, when it ends.
    FTMS 4.10 Training Status: 0x0D Manual Mode (Quick Start) while rowing, 0x0F Post-Workout
    once it ended (0x01 Idle before the first stroke).
    """
    STARTED = [0x04]
    STOPPED = [0x02, 0x01]

    def __init__(self, status, training):
        self.status = status
        self.training = training

    def follow(self, state):
        state.subscribe(lambda new, reason: GLib.idle_add(self.apply, new))
        if state.state != workout.IDLE:     # PiRowFlo's BLE side started after the first stroke
            self.training.set(TrainingStatus.for_workout(state.state))

    def apply(self, new):
        try:
            self.status.send(self.STOPPED if new == workout.ENDED else self.STARTED)
            self.training.set(TrainingStatus.for_workout(new))
        except Exception as e:
            logger.warning("Could not send the workout status: %s", e)
        return False   # GLib.idle_add: run once


class FitnessMachineFeature(Characteristic):

    FITNESS_MACHINE_FEATURE_UUID = '2acc'

    def __init__(self, bus, index, service):
        Characteristic.__init__(
            self, bus, index,
            self.FITNESS_MACHINE_FEATURE_UUID,
            ['read'],
            service)
        self.notifying = False
        self.value = [dbus.Byte(0),dbus.Byte(0),dbus.Byte(0),dbus.Byte(0),dbus.Byte(0),dbus.Byte(0),dbus.Byte(0),dbus.Byte(0)]  # ble com module waterrower software revision

        self.value[0] = 0x26
        self.value[1] = 0x56
        self.value[2] = 0x00
        self.value[3] = 0x00
        self.value[4] = 0x00
        self.value[5] = 0x00
        self.value[6] = 0x00
        self.value[7] = 0x00

        #00100110           01010110

#0xff,0xff,0xff,0xff,0xff,0xff,0xff,0xff


    def ReadValue(self, options):
        print('Fitness Machine Feature: ' + repr(self.value))
        return self.value

class PeriodicNotifyCharacteristic(Characteristic):
    """A characteristic that is notified every INTERVAL_MS while a client is subscribed.

    It keeps one GLib timer. Before, unsubscribing and subscribing again before the timer
    fired started a second timer next to the first, doubling the notification rate each time.
    """
    INTERVAL_MS = 1000

    def __init__(self, bus, index, uuid, service):
        Characteristic.__init__(self, bus, index, uuid, ['notify'], service)
        self.notifying = False
        self._timer = None

    def notify_value(self):
        """The value to notify, as a list of ints."""
        raise NotImplementedError

    def _tick(self):
        if not self.notifying:
            self._timer = None
            return False
        if WaterrowerValuesRaw is not None:  # no data from the rower yet
            for packet in self.notify_packets():
                value = [dbus.Byte(b) for b in packet]
                self.PropertiesChanged(GATT_CHRC_IFACE, {'Value': value}, [])
        return True

    def notify_packets(self):
        return [self.notify_value()]

    def StartNotify(self):
        self.notifying = True
        if self._timer is None:
            self._timer = GLib.timeout_add(self.INTERVAL_MS, self._tick)

    def StopNotify(self):
        self.notifying = False


class RowerData(PeriodicNotifyCharacteristic):
    ROWING_UUID = '2ad1'
    # FTMS 4.8.1: notify at a regular interval, typically once per second. Also when nothing
    # changes (e.g. during a pause): some apps treat a rower that stays silent as disconnected.
    INTERVAL_MS = 1000

    def __init__(self, bus, index, service):
        PeriodicNotifyCharacteristic.__init__(self, bus, index, self.ROWING_UUID, service)

    def notify_value(self):
        return [0x2C, 0x0B] + [b[0] for b in Convert_Waterrower_raw_to_byte()]

    def notify_packets(self):
        # The averages don't fit in the same 20 bytes, so they follow in a second Rower Data
        # notification (FTMS 4.8.1: "More Data" flag set = no stroke rate/count in it).
        return [self.notify_value(), average_rower_data(WaterrowerValuesRaw)]


###### todo: function needed to get all the date from waterrower
# 20 byte is max data send
# example : 0x 2C-0B-00-00-00-00-FF-FF-00-00-00-00-00-00-00-00-00-00-00-00
# first 2 bytes: are for rowing machine details: 0B

class FitnessMachineControlPoint(Characteristic):
    FITNESS_MACHINE_CONTROL_POINT_UUID = '2ad9'

    # Op codes and result codes from the FTMS specification
    REQUEST_CONTROL = 0x00
    RESET = 0x01
    START_OR_RESUME = 0x07
    STOP_OR_PAUSE = 0x08
    RESPONSE_CODE = 0x80
    SUCCESS = 0x01
    OP_CODE_NOT_SUPPORTED = 0x02

    def __init__(self, bus, index, service, status):
        Characteristic.__init__(
            self, bus, index,
            self.FITNESS_MACHINE_CONTROL_POINT_UUID,
            ['indicate', 'write'],
            service)
        self.status = status
        self.notifying = False

    # Apps enable indications on the control point before they write to it (the response
    # comes back as an indication). Accept that instead of answering with an error.
    def StartNotify(self):
        self.notifying = True

    def StopNotify(self):
        self.notifying = False

    def WriteValue(self, value, options):
        self.value = value
        logger.info('Fitness machine control point: %s', bytes(value).hex())
        if len(value) == 0:
            return
        op_code = int(value[0])
        # Start and stop are acknowledged but not acted on: the rower itself decides
        # when a session runs. Reset really resets the S4 or the SmartRow, but not during a session.
        if op_code in (self.REQUEST_CONTROL, self.RESET, self.START_OR_RESUME, self.STOP_OR_PAUSE):
            result = self.SUCCESS
        else:
            result = self.OP_CODE_NOT_SUPPORTED
        if op_code == self.RESET:
            request_reset_ble()
        response = [dbus.Byte(self.RESPONSE_CODE), dbus.Byte(op_code), dbus.Byte(result)]
        self.PropertiesChanged(GATT_CHRC_IFACE, {'Value': response}, [])
        if result != self.SUCCESS:
            return
        if op_code == self.RESET:
            self.status.send([0x01])  # Reset
        elif op_code == self.START_OR_RESUME:
            self.status.send([0x04])  # Started or Resumed by the User
        elif op_code == self.STOP_OR_PAUSE:
            self.status.send([0x02, int(value[1]) if len(value) > 1 else 0x01])  # Stopped or Paused by the User


class FitnessMachineStatus(Characteristic):
    FITNESS_MACHINE_STATUS_UUID = '2ada'

    def __init__(self, bus, index, service):
        Characteristic.__init__(
            self, bus, index,
            self.FITNESS_MACHINE_STATUS_UUID,
            ['notify'],
            service)
        self.notifying = False

    def StartNotify(self):
        self.notifying = True

    def StopNotify(self):
        self.notifying = False

    def send(self, value):
        if self.notifying:
            self.PropertiesChanged(GATT_CHRC_IFACE, {'Value': [dbus.Byte(b) for b in value]}, [])


class TrainingStatus(Characteristic):
    TRAINING_STATUS_UUID = '2ad3'

    def __init__(self, bus, index, service):
        Characteristic.__init__(
            self, bus, index,
            self.TRAINING_STATUS_UUID,
            ['read', 'notify'],
            service)
        self.notifying = False
        self.value = [dbus.Byte(0x00), dbus.Byte(self.IDLE)]  # no status string; Idle

    IDLE = 0x01
    MANUAL_MODE = 0x0D      # Quick Start: rowing without a programmed workout
    POST_WORKOUT = 0x0F

    @classmethod
    def for_workout(cls, state):
        return {workout.ACTIVE: cls.MANUAL_MODE, workout.ENDED: cls.POST_WORKOUT}.get(state, cls.IDLE)

    def set(self, status):
        """A new training status: kept for reads and notified (FTMS 4.10.1)."""
        self.value = [dbus.Byte(0x00), dbus.Byte(status)]
        if self.notifying:
            self.PropertiesChanged(GATT_CHRC_IFACE, {'Value': self.value}, [])

    def ReadValue(self, options):
        return self.value

    def StartNotify(self):
        self.notifying = True

    def StopNotify(self):
        self.notifying = False

class HeartRate(Service):
    HEART_RATE = '180D'

    def __init__(self, bus, index):
        Service.__init__(self, bus, index, self.HEART_RATE, True)
        self.add_characteristic(HeartRateMeasurement(bus, 0, self))

class HeartRateMeasurement(PeriodicNotifyCharacteristic):
    HEART_RATE_MEASUREMENT = '2a37'
    # Notified every second like a heart rate monitor does, not only when the value changes:
    # an app that subscribed later got nothing until the heart rate changed.
    INTERVAL_MS = 1000

    def __init__(self, bus, index, service):
        PeriodicNotifyCharacteristic.__init__(self, bus, index, self.HEART_RATE_MEASUREMENT, service)

    def notify_value(self):
        return [0x00, WaterrowerValuesRaw['heart_rate'] & 0xff]  # flags: UINT8 heart rate


class FTMPAdvertisement(Advertisement):
    def __init__(self, bus, index):
        Advertisement.__init__(self, bus, index, "peripheral")
        # A legacy advertisement holds 31 bytes: flags (3), the two service UUIDs (6), the
        # FTMS service data (7) and the name (10) make 26. The manufacturer data (0xFFFF is
        # the test company ID, it meant nothing), the Device Information UUID and the TX power
        # are left out to make room; Device Information is still there once an app connects.
        # The Heart Rate UUID stays: apps that look for a heart rate monitor (WaterRower
        # Connect) only list devices that advertise it.
        self.add_service_uuid(FTMservice.FITNESS_MACHINE_UUID)
        self.add_service_uuid(HeartRate.HEART_RATE)
        # FTMS service data: flags 0x01 = fitness machine available,
        # fitness machine type 0x0010 = rower (little endian). Some apps only treat a
        # device as a fitness machine when this is present.
        self.add_service_data(FTMservice.FITNESS_MACHINE_UUID, [0x01, 0x10, 0x00])

        #self.add_local_name("S4 Comms PI")
        self.add_local_name("PiRowFlo")


def register_ad_cb():
    logger.info("Advertisement registered")


def register_ad_error_cb(error):
    logger.critical("Failed to register advertisement: " + str(error))
    mainloop.quit()

def sigint_handler(sig, frame):
    if sig == signal.SIGINT:
        mainloop.quit()
    else:
        raise ValueError("Undefined handler for '{}' ".format(sig))

AGENT_PATH = "/com/inonoob/agent"

# Latest values from the rower; None until the first values arrive. An app can subscribe
# before that (e.g. while the S4 is still off), so the notify callbacks must not use it then.
WaterrowerValuesRaw = None
WaterrowerValuesRaw_polled = None
_watts_sum = 0
_watts_n = 0
_last_elapsed = 0


def update_averages(values):
    """Add avg_pace (s/500 m) and avg_watts for FTMS. An input's own averages win; otherwise
    pace = time x 500 / distance and power = mean of the readings while rowing."""
    global _watts_sum, _watts_n, _last_elapsed
    elapsed = values.get('elapsedtime', 0)
    if elapsed < _last_elapsed:  # new session
        _watts_sum = _watts_n = 0
    _last_elapsed = elapsed
    if values.get('stroke_rate', 0) > 0:
        _watts_sum += values.get('watts', 0)
        _watts_n += 1
    distance = values.get('total_distance_m', 0)
    pace = values.get('pace_avg', 0) or (round(elapsed * 500 / distance) if distance else 0)
    watts = values.get('watts_avg', 0) or (round(_watts_sum / _watts_n) if _watts_n else 0)
    values['avg_pace'] = min(pace, 0xFFFF)
    values['avg_watts'] = min(watts, 0x7FFF)

def Waterrower_poll():
    global WaterrowerValuesRaw
    global WaterrowerValuesRaw_polled

    if ble_in_q_value:
        # Convert a copy: the dict is also the latest value the OLED screen and web page show
        # (LatestDeque), and converting it in place cut off their decimals (pace, drive time).
        # Numbers only: SmartRow also hands over its force curve (a list).
        WaterrowerValuesRaw = {k: int(v) for k, v in ble_in_q_value.pop().items()
                               if isinstance(v, (int, float))}
        WaterrowerValuesRaw = app_totals.view(WaterrowerValuesRaw)
        update_averages(WaterrowerValuesRaw)

        if WaterrowerValuesRaw_polled != WaterrowerValuesRaw:
            WaterrowerValuesRaw_polled = WaterrowerValuesRaw
            print("rower", WaterrowerValuesRaw_polled)

    return True


def main(out_q,ble_in_q): #out_q
    global mainloop
    global out_q_reset
    global ble_in_q_value
    out_q_reset = out_q
    ble_in_q_value = ble_in_q

    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)

    # get the system bus
    bus = dbus.SystemBus()
    # get the ble controller
    adapter = find_adapter(bus, btadapters.server_adapter())

    if not adapter:
        logger.critical("GattManager1 interface not found")
        return

    adapter_obj = bus.get_object(BLUEZ_SERVICE_NAME, adapter)

    # unblock (rfkill) and switch on the controller
    btadapters.power_on(adapter.rsplit("/", 1)[-1])

    # Get manager objs
    service_manager = dbus.Interface(adapter_obj, GATT_MANAGER_IFACE)
    ad_manager = dbus.Interface(adapter_obj, LE_ADVERTISING_MANAGER_IFACE)

    advertisement = FTMPAdvertisement(bus, 0)
    obj = bus.get_object(BLUEZ_SERVICE_NAME, "/org/bluez")

    agent = Agent(bus, AGENT_PATH)

    app = Application(bus)
    app.add_service(DeviceInformation(bus, 1))
    app.add_service(FTMservice(bus, 2))
    app.add_service(HeartRate(bus,3))

    GLib.timeout_add(100, Waterrower_poll)

    mainloop = MainLoop()

    agent_manager = dbus.Interface(obj, "org.bluez.AgentManager1")
    agent_manager.RegisterAgent(AGENT_PATH, "NoInputNoOutput") # register the bluetooth agent with no input and output which should avoid asking for pairing 

    ad_manager.RegisterAdvertisement(
        advertisement.get_path(),
        {},
        reply_handler=register_ad_cb,
        error_handler=register_ad_error_cb,
    )

    logger.info("Registering GATT application...")

    service_manager.RegisterApplication(
        app.get_path(),
        {},
        reply_handler=register_app_cb,
        error_handler=register_app_error_cb,
    )

    agent_manager.RequestDefaultAgent(AGENT_PATH)

    mainloop.run()
    # ad_manager.UnregisterAdvertisement(advertisement)
    # dbus.service.Object.remove_from_connection(advertisement)

#
# if __name__ == "__main__":
#     signal.signal(signal.SIGINT, sigint_handler)

