"""The OLED HAT: SH1106 display on SPI, three keys and a joystick.

Button presses only put an event in a queue; the screen loop handles them. (Before, the
button callbacks ran supervisorctl themselves and changed the menu state from another thread.)
"""

import logging
import queue
import time

logger = logging.getLogger(__name__)

BUTTONS = {  # settings.ini [Pins] name -> event
    "button1": "key1", "button2": "key2", "button3": "key3",
    "joystickUp": "up", "joystickDown": "down", "joystickLeft": "left",
    "joystickright": "right", "joystickbutton": "press",
}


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


def setup_buttons(settings, events):
    from RPi import GPIO
    GPIO.setmode(GPIO.BCM)
    for name, event in BUTTONS.items():
        pin = settings.pin(name)
        GPIO.setup(pin, GPIO.IN, GPIO.PUD_UP)
        GPIO.add_event_detect(pin, GPIO.FALLING, callback=lambda _ch, e=event: events.put(e),
                              bouncetime=250)
    return GPIO


def new_event_queue():
    return queue.Queue()
