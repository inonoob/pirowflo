"""The OLED HAT: SH1106 display on SPI, three keys and a joystick.

Button presses only put an event in a queue; the screen loop handles them. (Before, the
button callbacks ran supervisorctl themselves and changed the menu state from another thread.)
"""

import logging
import queue
import threading
import time

logger = logging.getLogger(__name__)

BUTTONS = {  # settings.ini [Pins] name -> event
    "button1": "key1", "button2": "key2", "button3": "key3",
    "joystickUp": "up", "joystickDown": "down", "joystickLeft": "left",
    "joystickright": "right", "joystickbutton": "press",
}
LOOK_S = 0.025
RELEASED_LOOKS = 2      # a contact that bounces is not a second press


def open_display(retries=None, delay=5):
    """Connect to the display; keep trying, so a slow SPI start does not end the service."""
    from luma.core.interface.serial import spi
    from luma.oled.device import sh1106
    attempt = 0
    while True:
        try:
            device = sh1106(spi(device=0, port=0), rotate=2)
            device.contrast(255)
            return device
        except Exception as e:
            attempt += 1
            logger.error("Display not ready (%s), retrying in %d s", e, delay)
            if retries is not None and attempt >= retries:
                raise
            time.sleep(delay)


class Buttons(threading.Thread):
    """Looks at the buttons 40 times a second and puts an event in the queue for each press.

    Not GPIO.add_event_detect: rpi-lgpio then looks about 2.000 times a second, all the time."""

    def __init__(self, read, pins, events):
        """read: a pin's level, 0 while the button is pressed. pins: {pin: event}."""
        super().__init__(name="Buttons", daemon=True)
        self.read, self.pins, self.events = read, pins, events
        self.released = {pin: RELEASED_LOOKS for pin in pins}   # for how many looks in a row

    def look(self):
        for pin, event in self.pins.items():
            if self.read(pin):
                self.released[pin] += 1
            else:
                if self.released[pin] >= RELEASED_LOOKS:
                    self.events.put(event)
                self.released[pin] = 0

    def run(self):
        while True:
            try:
                self.look()
            except Exception:
                logger.exception("Buttons can't be read")
                time.sleep(5)
            time.sleep(LOOK_S)


def setup_buttons(settings, events):
    from RPi import GPIO
    GPIO.setmode(GPIO.BCM)
    pins = {settings.pin(name): event for name, event in BUTTONS.items()}
    for pin in pins:
        GPIO.setup(pin, GPIO.IN, GPIO.PUD_UP)
    Buttons(GPIO.input, pins, events).start()
    return GPIO


def new_event_queue():
    return queue.Queue()
