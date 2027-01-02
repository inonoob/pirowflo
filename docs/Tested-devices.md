# Tested devices

What has been tested so far. Everything not listed may work too, it just has not been tested yet: please help
[grow this list](#help-wanted-test-your-setup).

## Tested rowers and setups

| Rower | Setup | Status |
|---|---|---|
| WaterRower S4 monitor | USB cable to the Pi | :heavy_check_mark: working (December 2026) |
| SmartRow | directly over Bluetooth | :heavy_check_mark: working (December 2026) |
| SmartRow | SmartRow app with FTMS rebroadcast | :heavy_check_mark: working (December 2026) |
| WaterRower with Bluetooth ComModule | FTMS | not confirmed yet |
| Concept2 RowErg (PM5 monitor) | FTMS over Bluetooth | not tested yet, reports welcome |
| Concept2 RowErg (PM5 monitor) | USB cable | not tested yet, reports welcome |
| Concept2 RowErg (PM5 monitor) | its own Bluetooth | not tested yet, reports welcome |
| Concept2 RowErg (PM5 monitor) | ANT+ | not tested yet, reports welcome |
| Christopeit WP 1500 | its own Bluetooth | :heavy_check_mark: working (December 2026), no watts |
| Christopeit WP 1500 | [reed contact upgrade](https://github.com/inonoob/rower-reed-contact-upgrade) | :heavy_check_mark: working (January 2027) |
| Other FTMS rowers | FTMS | not tested yet, reports welcome |

## Tested Raspberry Pi setups

| Pi setup | Status |
|---|---|
| **Raspberry Pi Zero WH** + 4-port USB hub HAT + ANT+ USB stick + USB Bluetooth dongle + OLED screen HAT (SH1106), Raspberry Pi OS Lite 32-bit (trixie) | :heavy_check_mark: **fully working** (December 2026): install, web page, OLED screen, all inputs above, ANT+ to a Garmin watch |
| Raspberry Pi 3 Model B + ANT+ USB stick + USB Bluetooth dongle, Raspberry Pi OS Lite 64-bit (trixie) | :heavy_check_mark: install tested (December 2026) |
| Raspberry Pi 4, Pi 5, Zero 2 W | not tested yet, reports welcome |

## Tested outputs: watches and apps

**Trainings (FIT files)**

| Setup | Status |
|---|---|
| Pi Zero WH, SmartRow app with FTMS rebroadcast (Android tablet), FIT upload to Garmin Connect | :heavy_check_mark: working (December 2026): imported as indoor rowing, values match the watch |

**Watches (ANT+)**

| Watch | Native rowing app | ErgIQ |
|:------:|:------:|:------:|
| Garmin Fenix 6 | :heavy_check_mark: | not yet |
| Garmin Fenix 7 | :heavy_check_mark: | not tested |
| Garmin Fenix 8 | :heavy_check_mark: | not tested |
| Garmin Forerunner 970 | :heavy_check_mark: (tested December 2026) | not tested |

**Apps (Bluetooth)**, last tested in February 2021

With the S4 monitor:

|        | Kinomap | CityRow Go | WaterRower Connect | Coxswain 7.9+ | Holofit |
|:------:|:------:|:------:|:------:|:------:|:------:|
| Android | test pending | :heavy_check_mark: | app needs an update | :heavy_check_mark: | :heavy_check_mark: |
| iOS | :heavy_check_mark: | :heavy_check_mark: | :heavy_check_mark: | - | :heavy_check_mark: |

With SmartRow:

|        | Kinomap | CityRow Go | WaterRower Connect | Coxswain 7.9+ | Holofit |
|:------:|:------:|:------:|:------:|:------:|:------:|
| Android | test pending | test pending | app needs an update | :heavy_check_mark: | :heavy_check_mark: |
| iOS | :heavy_check_mark: | :heavy_check_mark: | :heavy_check_mark: | - | :heavy_check_mark: |

## Help wanted: test your setup

This list is small, and you can make it better! Whatever you have, another Raspberry Pi model, another FTMS
rower, another app or watch, or another ANT+ stick or Bluetooth dongle, your test helps other rowers know
what works.

If you try it, please [open a test report](https://github.com/inonoob/pirowflo/issues/new?template=test_report.md)
(whether it works or not) with:

- Pi model, Raspberry Pi OS version (32 or 64-bit), USB hub, ANT+ stick and Bluetooth dongle
- input (S4, SmartRow, FTMS rower or ANT+ rower and its brand, SmartRow app rebroadcast) and outputs (BLE, ANT+)
- apps and watches you used, and what worked or did not
- for problems: the log from the web page (the **Copy** button on the Log card)

Every working setup you report will be added to the tables above. Thank you! 🙏
