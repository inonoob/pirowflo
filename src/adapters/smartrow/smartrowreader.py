import gatt
import logging
import threading
import time

from adapters import btadapters, connstatus, devices
from adapters.ftms.rowernames import is_pulley_name

logger = logging.getLogger(__name__)

#This SDK requires you to create subclasses of gatt.DeviceManager and gatt.Device. The other two classes gatt.Service and gatt.Characteristic are not supposed to be subclassed.

#The SDK entry point is the DeviceManager class. Check the following example to dicover any Bluetooth Low Energy device nearby.


class SmartRow(gatt.Device):

    SERVICE_UUID_SMARTROW = "00001234-0000-1000-8000-00805f9b34fb"
    CHARACTERISTIC_UUID_ROWWRITE = "00001235-0000-1000-8000-00805f9b34fb"
    CHARACTERISTIC_UUID_ROWDATA = "00001236-0000-1000-8000-00805f9b34fb"

    def __init__(self, mac_address, manager):
        super().__init__(mac_address=mac_address, manager=manager)
        self._callbacks = set()
        self.lock = threading.Lock()
        self.is_connected = False  # note: hides gatt.Device.is_connected(); see link_up()
        self.lost = False
        self.no_data = False       # switching on the SmartRow's messages failed: connect again

    def ready(self):
      with self.lock: #"Lock Acquired"
          return self.is_connected

    def connection_lost(self):
        """True after a failed connection or a disconnect (see link_up() for spurious ones)."""
        with self.lock:
            return self.lost

    def clear_lost(self):
        with self.lock:
            self.lost = False

    def link_up(self):
        """Whether BlueZ still reports the SmartRow as connected."""
        try:
            return gatt.Device.is_connected(self)
        except Exception:  # the device object may be gone
            return False

    def connect_succeeded(self):
        super().connect_succeeded()
        logger.info("Connected to [{}]".format(self.mac_address))


    def connect_failed(self, error):
        super().connect_failed(error)
        logger.info("Connection failed [{}]: {}".format(self.mac_address, error))
        with self.lock:
            self.lost = True

    def disconnect_succeeded(self):
        super().disconnect_succeeded()
        logger.info("Disconnected [{}]".format(self.mac_address))
        with self.lock:
            self.lost = True

    def find_service(self, uuid):
        for service in self.services:
            if service.uuid == uuid:
                return service

        return None

    def find_characteristic(self, service, uuid):
        for chrstc in service.characteristics:
            if chrstc.uuid == uuid:
                return chrstc

        return None

    def services_resolved(self):
        super().services_resolved()

        logger.info("Resolved services [{}]".format(self.mac_address))
        for service in self.services:
            logger.info("\t[{}] Service [{}]".format(self.mac_address, service.uuid))
            for characteristic in service.characteristics:
                logger.info("\t\tCharacteristic [{}]".format(characteristic.uuid))

        self.serviceSmartRow = self.find_service(self.SERVICE_UUID_SMARTROW)
        self.chrstcRowData = self.find_characteristic(self.serviceSmartRow, self.CHARACTERISTIC_UUID_ROWDATA)
        self.chrstcRowData.enable_notifications()

        self.chrstcRowWrite = self.find_characteristic(self.serviceSmartRow, self.CHARACTERISTIC_UUID_ROWWRITE)
        with self.lock: #"Lock Acquired"
            self.is_connected = True
        
    def characteristic_enable_notifications_failed(self, characteristic, error):
        super().characteristic_enable_notifications_failed(characteristic, error)
        logger.warning("The SmartRow's messages could not be switched on [%s]: %s", self.mac_address, error)
        self.no_data = True

    def characteristic_value_updated(self, characteristic, value):
        super().characteristic_value_updated(characteristic, value)
        self.buffer = value.decode()
        self.notify_callbacks(self.buffer)


    def characteristic_write_value(self, value):
        self.writing = value
        #print(value)
        self.chrstcRowWrite.write_value(value)

    def register_callback(self, cb):
        self._callbacks.add(cb)

    def remove_callback(self, cb):
        self._callbacks.remove(cb)

    def notify_callbacks(self, event):
        for cb in self._callbacks:
            cb(event)

class SmartRowManager(gatt.DeviceManager):
    """Finds a SmartRow pulley by name ("SmartRow", some show a number after it).

    Which pulley is taken follows the saved devices and the rower mode from the web page
    (Auto, Favourites, Manual; see adapters/devices.py). The SmartRow handle is not a pulley: it
    is read as an FTMS rower.
    """

    def __init__(self, *args, **kwargs):
        gatt.DeviceManager.__init__(self, *args, **kwargs)
        self.lock = threading.Lock()
        self.discovered = False
        self.smartrowmac = None
        self.smartrowname = None
        self.fallback_name = None
        self.skipped = set()
        self.chooser = devices.RowerChooser("sr")
        connstatus.rower_mode(self.chooser.configured, self.chooser.wanted)
        if self.chooser.mode != "auto":
            logger.info("Devices: %s, looking for %s", self.chooser.mode,
                        ", ".join(self.chooser.wanted) or "any SmartRow")

    def ready(self):
        with self.lock:
            return self.discovered

    def device_discovered(self, device):
        name = str(device.alias() or "")
        if self.discovered or not is_pulley_name(name):
            return
        rssi = address_type = None
        try:
            rssi = device._properties.Get("org.bluez.Device1", "RSSI")
        except Exception:  # no RSSI (cached device)
            pass
        try:
            address_type = str(device._properties.Get("org.bluez.Device1", "AddressType"))
        except Exception:
            pass
        connstatus.seen("sr", name, device.mac_address, rssi, address_type)
        if not self.chooser.offer(device.mac_address, name):
            if self.chooser.fallback == device.mac_address.upper():
                self.fallback_name = name
            if device.mac_address not in self.skipped:
                self.skipped.add(device.mac_address)
                logger.info("Skipping %s [%s]: not a saved SmartRow (%s mode)", name,
                            device.mac_address, self.chooser.mode)
            return
        self._take(device.mac_address, name)

    def _take(self, address, name):
        with self.lock:
            if self.discovered:
                return
            self.smartrowmac = address
            self.smartrowname = name
            self.discovered = True
        logger.info("found %s [%s]", name, address)
        self.stop()

    def check_fallback(self):
        """Called every second: Favourites gives up waiting for a saved SmartRow."""
        if not self.ready() and self.chooser.fallback_due():
            logger.info("Devices: no saved SmartRow found in %d s, taking the first one found",
                        self.chooser.wait_s)
            self._take(self.chooser.fallback, self.fallback_name or "SmartRow")
        return not self.ready()


def connecttosmartrow(adapter_name=None, info=None):
    """Block until a SmartRow is found; return its MAC address (info gets its "name")."""
    if adapter_name is None:
        adapter_name = btadapters.smartrow_adapter()
    manager = SmartRowManager(adapter_name=adapter_name)
    logger.info("starting discovery")
    btadapters.power_on(adapter_name)
    manager.start_discovery()  # from the DeviceManager class call the methode start_discorvery
    ticker = devices.Ticker(manager.check_fallback)
    ticker.start()
    manager.run()
    ticker.stop_event.set()
    while not manager.ready(): # hold the thread locked a checks if SmartRow has been found. Then gives other process 0.2 sec time to work
        time.sleep(0.2)
    logger.info("found SmartRow macaddress")
    if info is not None:
        info["name"] = manager.smartrowname
    return manager.smartrowmac


if __name__ == '__main__':

    manager = gatt.DeviceManager(adapter_name='hci1')
    device = SmartRow(mac_address="", manager=manager)
    device.connect()

    manager.run()

    # manager = SmartRoweManager(adapter_name='hci0')
    # manager.start_discovery()
    # try:
    #     manager.run()
    # except KeyboardInterrupt:
    #     for device in manager.devices():
    #         if device.is_connected():
    #             device.disconnect()
    #     manager.stop()
