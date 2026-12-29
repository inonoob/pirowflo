"""PiRowFlo OLED screen: run by screen.service (see ui.py for what the screens and buttons do)."""

import logging
import os
import queue
import signal
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import draw
import hardware
from settings import Settings
from system import Actions, SystemStatus
from training import Info
from ui import App

FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
logger = logging.getLogger("screen")


class Graceful:
    def __init__(self):
        self.run = True
        signal.signal(signal.SIGINT, self.stop)
        signal.signal(signal.SIGTERM, self.stop)

    def stop(self, signum, frame):
        self.run = False


def next_press(events, wait_s=0):
    """The next button press, or None if there is none within wait_s."""
    try:
        return events.get(timeout=wait_s) if wait_s else events.get_nowait()
    except queue.Empty:
        return None


def main():
    settings = Settings()
    fonts = draw.Fonts(settings.font_text, settings.font_icons,
                       os.path.join(FONT_DIR, "Syncopate-Bold.ttf"))
    device = hardware.open_display()
    from PIL import Image, ImageDraw
    img = Image.new("1", (draw.W, draw.H))
    draw.startup(ImageDraw.Draw(img), fonts)
    device.display(img)

    events = hardware.new_event_queue()
    gpio = hardware.setup_buttons(settings, events)
    status = SystemStatus()
    status.start()
    actions = Actions(status)
    actions.start()
    info = Info()
    info.start()
    app = App(settings, fonts, status, actions, info)

    grace = Graceful()
    last_spec = None
    last_frame = None
    last_contrast = None
    errors = 0
    pressed = None
    while grace.run:
        try:
            while pressed:
                event, pressed = pressed, None
                app.handle(event)
                pressed = next_press(events)
            app.update()
            spec = app.render_spec()
            if spec != last_spec:
                frame = app.render(spec)
                data = frame.tobytes()
                if data != last_frame:   # only send changed frames over SPI
                    device.display(frame)
                    last_frame = data
                last_spec = spec
            contrast = app.contrast()
            if contrast != last_contrast:
                device.contrast(contrast)
                last_contrast = contrast
            errors = 0
        except Exception:
            # Never let one error end the screen: log it and carry on with the next frame.
            errors += 1
            logger.exception("Screen update failed")
            last_spec = None
            last_frame = None
            if errors >= 50:
                raise  # something is badly wrong: let systemd restart the service
            time.sleep(1)
        pressed = pressed or next_press(events, app.frame_s())   # a press is shown at once
    gpio.cleanup()


if __name__ == "__main__":
    main()
