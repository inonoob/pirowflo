<p align="center">
  <img src="docs/logo/PIROWFLO2.png" width="140" alt="PiRowFlo logo">
</p>

<h1 align="center">PiRowFlo for Waterrower</h1>

<p align="center">
  <b>Turn a Raspberry Pi into a bridge between your rowing machine and your training apps and watches.</b><br>
  WaterRower, SmartRow and any rower with Bluetooth FTMS.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/status-back%20and%20fully%20working-brightgreen" alt="status: back and fully working">
  <img src="https://img.shields.io/badge/Raspberry%20Pi%20OS-trixie-c51a4a?logo=raspberrypi" alt="Raspberry Pi OS trixie">
  <img src="https://img.shields.io/badge/python-3.13-3776ab?logo=python&logoColor=white" alt="Python 3.13">
  <img src="https://img.shields.io/badge/license-GPLv3-blue" alt="License GPLv3">
</p>

<p align="center">
  <img src="docs/webserver/hero-devices.png" width="860" alt="The PiRowFlo web interface on a PC, a tablet and a phone">
  <br><sub>Start, stop and watch your session from any browser on your network: PC, tablet or phone.</sub>
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#overview">How it works</a> ·
  <a href="#installation">Install</a> ·
  <a href="#using-pirowflo">Use</a> ·
  <a href="#configuration">Configure</a> ·
  <a href="#troubleshooting">Troubleshooting</a>
</p>

> 🎉 **PiRowFlo is back, fully working, and with a whole bunch of new features!** (December 2026)
>
> Updated to the latest Raspberry Pi OS, based on Debian 13 "trixie" (Python 3.13), and tested on a Pi Zero WH
> with the OLED screen and on a Pi 3. New features such as:
>
> - 🌐 a **web page** to control everything from your phone, tablet or PC
> - 🚣 **FTMS input**: any Bluetooth FTMS rower, and the **SmartRow app's rebroadcast**, so you can use the
>   SmartRow app and your Garmin watch at the same time
> - 📱 **Devices**: scan for and save your rower and ANT+ heart rate strap, so the right one is used every time
> - 📈 **Trainings**: every session saved as a **FIT file** on the Pi, ready for Garmin Connect or Strava, with
>   a history, week/month filter and a rowing odometer on the web page. **Save session** ends one and starts
>   the next without stopping PiRowFlo
> - 👥 **Athletes** (optional): a profile per person with heart rate and power zones, so the FIT file gets time
>   in zones, normalized power and TSS
> - 🔧 **Maintenance** (optional): reminders for bolts, rollers, strap and chlorine, a water log and a
>   lifetime km counter per rower
> - 🖥️ a redesigned **OLED screen** with live workout data and connection status
> - 🛠️ an easier **installer** and many fixes for the S4, SmartRow, BLE and ANT+
>
> Big thanks to **[Davidver1](https://github.com/Davidver1)**, whose pull requests inspired the restart of
> PiRowFlo, above all the FTMS input. See [Contributors](#contributors).
>
> 🙋 **Help wanted:** it is fully working on the [reference setup](#tested-raspberry-pi-setups), but needs testing on more
> Pis, rowers, apps and watches. [Share your test result](#help-wanted-test-your-setup).

**At a glance**

- 🚣 **Inputs:** WaterRower S4 monitor (USB), SmartRow (Bluetooth), any rower with Bluetooth FTMS (not only WaterRower), or the SmartRow app's rebroadcast
- 📡 **Outputs:** Bluetooth Low Energy for apps, ANT+ for Garmin and other watches, or both at once
- 🖥️ **Control:** a web page for PC, tablet and phone, or the optional OLED screen with buttons
- ⌚ **Record natively** on your watch while using your favourite rowing app
- 📈 **Trainings:** every session saved as a FIT file (indoor rowing with strokes, 500 m laps), with history and totals on the web page
- 👥 **Athletes (optional):** several rowers on one machine, each with own heart rate and power zones in the FIT file
- 🔧 **Maintenance (optional):** rower care reminders by km or months, water log, lifetime km per rower

Read the [LICENSE](LICENSE) first. By using this software you agree to it.

## Quick start

1. **Prepare the Pi.** Write *Raspberry Pi OS Lite* (trixie) to an SD card with Raspberry Pi Imager 2.0 or
   newer, and set the hostname, user, Wi-Fi and SSH in its settings. Plug in the ANT+ stick and, for SmartRow
   or FTMS, the USB Bluetooth dongle. Boot it (a Zero W takes 5 to 10 minutes the first time).
2. **Install PiRowFlo** once over SSH (about 10 minutes, then the Pi reboots):

       sudo apt-get update && sudo apt-get install -y git
       git clone https://github.com/inonoob/pirowflo.git
       cd pirowflo
       sudo ./install.sh          # add --screen if you have the OLED screen

3. **Start it.** Open `http://<hostname>.local` in your browser, pick your rower and outputs, and press
   Start rowing, for example S4 with BLE and ANT+, or FTMS with ANT+ (see
   [Overview](#overview)). From now on the web page or the OLED screen is
   all you need (see [Using PiRowFlo](#using-pirowflo)).
4. **Connect your watch or app.** On a Garmin watch, start an indoor rowing activity and pair the fitness
   equipment over ANT+. In an app, pick PiRowFlo as the Bluetooth rower. Start rowing.

Something not working? See [Troubleshooting](#troubleshooting).

## Contents

- [Quick start](#quick-start)
- [Overview: how it works](#overview)
- [Using PiRowFlo: web page and screen](#using-pirowflo)
- [In action](#in-action)
- [Tested devices](#tested-devices)
- [Hardware](#hardware)
- [Installation](#installation)
- [Configuration](#configuration)
- [Updating](#updating)
- [Troubleshooting](#troubleshooting)
- [For developers and debugging](#for-developers-and-debugging)
- [Credits](#credits)

## Overview

PiRowFlo reads the live rowing data (stroke rate, distance, pace, power, calories, heart rate) from your rower
and sends it out again over **Bluetooth Low Energy (BLE)** and **ANT+**. Apps such as Kinomap, CityRow Go,
WaterRower Connect, Coxswain or Holofit see the Pi as a rower, and a Garmin watch sees it as ANT+ fitness
equipment, so you can record the workout natively on the watch.

```mermaid
flowchart LR
    S4["WaterRower S4 monitor"] -- USB --> Pi
    CM["WaterRower ComModule"] -- "BLE (FTMS)" --> Pi
    SR["SmartRow pulley"] -- BLE --> Pi
    FTMS["Any other FTMS rower"] -- "BLE (FTMS)" --> Pi
    SRA["SmartRow pulley"] -- SmartRow --> APP["SmartRow app<br/>FTMS rebroadcast"] -- "BLE (FTMS)" --> Pi
    Pi["Raspberry Pi<br/>running PiRowFlo"] -- BLE --> Apps["Apps<br/>Kinomap, CityRow Go,<br/>Coxswain, Holofit, ..."]
    Pi -- ANT+ --> Watch["Garmin watch"]
```

**Inputs** (choose one):

| Rower | Connection | Good to know |
|---|---|---|
| WaterRower S4 monitor | USB cable from the S4 to the Pi | The simplest setup. The S4 beeps once when PiRowFlo starts. |
| WaterRower ComModule | Bluetooth (FTMS) | WaterRower's own Bluetooth module for the S4 monitor, so no USB cable is needed. It speaks FTMS, so pick **FTMS rower** on the web page or screen. |
| SmartRow | Bluetooth, straight from the SmartRow sensor | No phone needed, but the SmartRow app cannot be connected at the same time. Needs a USB Bluetooth dongle. After 10 minutes without rowing PiRowFlo lets go so the sensor can switch off; a pull on the handle wakes it. |
| FTMS rower | Bluetooth | Any rower that speaks the Fitness Machine Service (FTMS), whatever the brand. Found by its FTMS service, not by name; PiRowFlo only reads from it. Also used for the SmartRow app's rebroadcast (below). |

**Outputs** (one or both):

| Output | Used by |
|---|---|
| Bluetooth (BLE) | Phone and tablet apps |
| ANT+ (FE-C) | Garmin and other ANT+ watches (needs an ANT+ USB stick) |

You pick the input and outputs on the [web page or the OLED screen](#using-pirowflo).

### SmartRow app and Garmin watch at the same time

To keep the SmartRow app *and* record the workout on a Garmin watch or in another app, use the app's FTMS
rebroadcast (the bottom path in the diagram):

1. Connect the SmartRow sensor to the SmartRow app as usual and turn on its FTMS rebroadcast.
2. On the PiRowFlo web page (or the OLED screen), pick **FTMS rower** and **ANT+** (and Bluetooth if you also
   want an app), then press **Start rowing**.
3. On the watch, start an indoor rowing activity and pair the ANT+ fitness equipment (the Pi).
4. Start rowing. The Connections card shows the SmartRow app as connected.

The SmartRow app offers two FTMS services; PiRowFlo uses the one that sends data. If several FTMS devices are
around, see `PIROWFLO_FTMS_DEVICE` and `PIROWFLO_FTMS_SERVICE` under [Configuration](#configuration).

## Using PiRowFlo

Everyday use needs no SSH and no commands: use the **web page** from any PC, tablet or phone on your network,
or the **OLED screen** on the Pi.

### Web interface

Open **`http://<hostname>.local`** in a browser (for example `http://raspberrypi.local`, or the Pi's IP
address, which the OLED screen shows).

<p align="center">
  <img src="docs/webserver/web-pc.png" width="720" alt="Web interface on a PC">
</p>

<table>
  <tr>
    <td align="center"><img src="docs/webserver/web-tablet.png" width="260"><br><sub>Tablet: Devices</sub></td>
    <td align="center"><img src="docs/webserver/web-phone.png" width="190"><br><sub>Phone: start a session</sub></td>
    <td align="center"><img src="docs/webserver/web-phone-live.png" width="190"><br><sub>Phone: connections and live data</sub></td>
  </tr>
</table>

The page has five tabs (Maintenance only when turned on):

- **Session**, for rowing:
  - **Start a session:** pick the rower (S4 Monitor, SmartRow or FTMS rower) and the outputs (Bluetooth,
    ANT+) and, if you set up athletes, who rows, then press **Start rowing**. While it runs, the button turns into **Stop connection**: it saves the
    session and stops PiRowFlo (rower, Bluetooth and ANT+). Stop first to change the rower or outputs.
  - **Connections:** which rower is connected, which app or device is connected over Bluetooth, whether
    ANT+ is broadcasting (and a watch was heard) and the heart rate.
  - **Live:** pace per 500 m, stroke rate, power, distance, time and heart rate, updated every second.
  - **Save session** (while you row) ends the session on the Pi and PiRowFlo keeps running for
    the next one: the FIT file is saved right away, Bluetooth apps get the FTMS "stopped by the user" and
    "post-workout" status, and the ANT+ rower switches to "finished". **Stop connection** (or **KEY2** on the
    screen) does the same before PiRowFlo shuts down. Your next stroke starts a new session.
    - ANT+ follows the FE state machine of the ANT+ Fitness Equipment profile (Rev 5.0, section 6.1). The
      state is sent in every General FE Data and Rower Data page:

      | FE state | When PiRowFlo sends it |
      |---|---|
      | READY (2) | PiRowFlo runs, no stroke yet |
      | IN_USE (3) | from the first stroke; again on the next stroke after a saved session |
      | FINISHED (4) | after Save session, 5 min without rowing, a monitor reset, or Stop connection (2 s before the signal goes) |

      The profile (section 6.3) says a watch *should* start its timer on IN_USE and stop it on FINISHED. It
      is a recommendation, and nothing in it saves an activity.
    - Tested December 2026 with a Garmin Forerunner 970 (Row Indoor activity): the watch ignores these FE
      states. It neither starts nor pauses its timer; start, stop and save the activity on the watch
      yourself. How apps react to the FTMS status depends on the app.
    - For your own button (GPIO, Bluetooth remote): `supervisorctl signal USR1 <program>` on the Pi, or a
      POST with a JSON body to `/api/end-workout` on the web page, saves the session the same way
      (see `src/adapters/workout.py`).
- **Devices**, to choose and save the Bluetooth rower and the ANT+ heart rate strap:
  - **Auto** takes the first one found, **Favourites** (the default) takes a saved one first, **Manual**
    uses only the ★ default device and waits for it. Set separately for the rower and the strap.
  - **Scan** (while PiRowFlo is stopped) lists the SmartRow pulleys and FTMS rowers nearby, and every ANT+
    heart rate strap in range. During a session the page shows the rowers found and the paired strap.
  - **Heart rate from:** Auto (the rower's own heart rate, else the ANT+ strap), Rower, or ANT+ strap.
    The Session page shows where the heart rate comes from.
  - **Saved devices** can be renamed, set as default or removed. They are kept on the Pi in `devices.json`,
    so every browser sees the same list; changes apply at the next start.
- **Trainings:** every session is saved on the Pi as a FIT file (an indoor rowing activity with 1 s
  records and a lap every 500 m: time, distance, pace, stroke rate, power, heart rate, strokes, calories).
  The file names the rower's maker when PiRowFlo knows it (WaterRower, Concept2), otherwise "Development".
  - A session is saved when you press **Save session**, stop PiRowFlo, reset the monitor, or rest for
    5 minutes. Sessions under 100 m are skipped. They are kept in `trainings/`, up to 100 MB (a FIT file
    takes about 80 KB per hour, so over 1 000 hours of rowing); the oldest are deleted automatically.
  - On top: distance, sessions and time of the last 7 days, the last 30 days and in total.
  - Filter the list by **Week** or **Month** (arrows step back in time) or show **All**; the line under the
    filter sums up the period shown.
  - Sort the list by newest, longest distance, fastest pace or highest TSS (the drop-down, or click the
    column title).
  - Click a session to see its totals and 500 m splits (fastest in green, slowest in red), and with an
    athlete profile the time in each heart rate and power zone. **FIT** downloads it, **Delete** removes it.
  - **Athletes** (optional, for a shared rower): add a profile per person with their max heart rate
    (and own zone limits if you like), FTP and heart rate strap. Pick who rows on the Session tab, or link
    a saved ANT+ strap so its owner is picked by itself. The FIT file then also gets time in heart rate and
    power zones, normalized power, IF and TSS. Without a profile (Guest) you get the basic FIT file.
    The list and the counters can be filtered by athlete.
  - The total works like an odometer: deleting a session doesn't lower it. **Reset totals** on the System
    tab sets it back to zero (the saved sessions stay).
  - Upload the FIT file on Garmin Connect (**Import data**) to get the rowing session with strokes, pace and
    power, also if your watch has no indoor rowing profile. Strava and other sites read FIT files too.
    Tested (December 2026): the FIT file uploads to Garmin Connect as an indoor rowing activity and matches
    the session recorded on the watch.
- **Maintenance** (optional, off by default; turn it on in the System tab): reminders to look after the rower,
  a lifetime counter per rower and spare parts links.
  - **My rower:** the type (WaterRower with its model, other water rower, air / fan, magnetic, other),
    suggested from the input (S4 = WaterRower) and confirmed by you, and the water level (saved with each
    training, so sessions at the same level compare).
  - **Sensors:** the inputs PiRowFlo reads. Add them to My rower with **Add sensor** (your Devices favourites,
    the S4 on USB, rowers found by Scan), before you row; an input you row with is added too. An S4, a
    SmartRow and the SmartRow app's rebroadcast on one WaterRower are sensors of that one rower. Own a
    second rower? **Add rower** and pick which rower each sensor is on.
  - **Checks** follow the type: bolts, seat rollers, strap and bungee, rail for all rowers, chlorine for water
    rowers, fan and chain for air rowers. Each is due after some km or months (whichever comes first, both
    can be changed or the check turned off) and shows OK, due soon or overdue. **Done** starts it again.
  - **Water:** last water change, days in the tank, chlorine tablets since the change, and "water dyed blue"
    (then the page warns not to add chlorine). The advice links to WaterRower's own FAQ.
  - **Lifetime:** km, hours and strokes of every session PiRowFlo saved with this rower (also for a SmartRow),
    plus a starting value for what was rowed before. **Reset lifetime** sets it back to zero (the checks
    keep their distance since last done).
  - When something is due, a short note on the Session page says what. Nothing shows while it is off.
- **System:** the Pi's address, board, OS and kernel, Wi-Fi signal, CPU temperature and uptime, the
  Bluetooth radios and ANT+ USB stick, the version, **Update PiRowFlo** (see [Updating](#updating)), **Shut down**, day or night mode,
  and the **Log** of the current run, useful when something does not connect.
  - **Add-ons** (off by default): **LEDs** for an addressable LED strip with a small Bluetooth LED
    controller. Turning it on adds the **LEDs** tab. While you row, the light takes the colour of your heart
    rate zone (or power zone, or one colour of your choice) and pulses with every stroke; before the first
    stroke it breathes in a waiting colour, and it sweeps when the session is saved. Colours, brightness, the
    stroke pulse and the waiting look are set on the LEDs tab; changes apply at the next start. Pick and save
    the controller on the Devices tab (Auto, Favourites or Manual, as for the rower). PiRowFlo uses the
    rower's Bluetooth radio. With a built-in radio and two USB dongles, the built-in radio serves the apps
    and the dongles do the rower and the LEDs (the controller sits far away, the built-in radio lost it). The controller's firmware is not part of this repository.

<p align="center">
  <img src="docs/webserver/web-devices.png" width="720" alt="Devices tab: rower and heart rate strap choice, saved devices">
</p>
<p align="center">
  <img src="docs/webserver/web-trainings.png" width="720" alt="Trainings tab: past sessions, 500 m splits, FIT download">
</p>
<p align="center">
  <img src="docs/webserver/web-maintenance.png" width="720" alt="Maintenance tab: checks, water, lifetime km and spare parts">
</p>
<p align="center">
  <img src="docs/webserver/web-system.png" width="720" alt="System tab: Pi information, update, shut down, appearance and log">
</p>

The page adapts to the screen size, so a phone or tablet on the rower works as a remote control.

### OLED screen

With the OLED screen HAT (installed with `--screen`) you can do the same on the Pi itself:

- **KEY1** starts PiRowFlo, **KEY2** stops it (and saves the session first, see **Save session** above),
  **KEY3** pressed twice restarts the Pi.
- **Joystick left/right** switches between Home, Input / Output and Connections. On Input / Output, move
  up/down to highlight and press to select.
- **Home** shows the status and the IP address, and the live data while you row. After a pause of 60 s it
  shows a summary of the workout.
- **Connections** shows the rower, Bluetooth and ANT+ status, like the web page.
- The screen dims after 5 minutes without use; the first press only wakes it.

<table>
  <tr>
    <td align="center"><img src="docs/Screen/screen-home.png" width="200"><br><sub>Home: ready, input &gt; output, IP address</sub></td>
    <td align="center"><img src="docs/Screen/screen-live.png" width="200"><br><sub>Live: pace, strokes per minute, metres, watts</sub></td>
    <td align="center"><img src="docs/Screen/screen-connections.png" width="200"><br><sub>Connections: rower, BLE, ANT+</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/Screen/screen-settings.png" width="200"><br><sub>Input / Output page</sub></td>
    <td align="center"><img src="docs/Screen/screen-summary.png" width="200"><br><sub>Summary after the workout</sub></td>
    <td></td>
  </tr>
</table>

<details>
<summary>All screen states</summary>

<img src="docs/Screen/screen-all-states.png" width="800">

</details>

## In action

<table>
  <tr>
    <td align="center"><img src="docs/Hardware/IMG_20210104_155432.jpg" height="170"><br><sub>Pi on the S4 monitor</sub></td>
    <td align="center"><img src="docs/Hardware/Selection_015.png" height="170"><br><sub>App and S4 in sync</sub></td>
    <td align="center"><img src="docs/Hardware/SmartRow.png" height="170"><br><sub>SmartRow</sub></td>
    <td align="center"><img src="docs/Screen/screen-live.png" width="220"><br><sub>OLED screen while rowing</sub></td>
  </tr>
</table>

<details>
<summary>Original project overview</summary>

<img src="docs/Project-overview.png" width="600">

</details>

## Tested devices

What has been tested so far. Everything not listed may work too, it just has not been tested yet: please help
[grow this list](#help-wanted-test-your-setup).

### Tested rowers and setups

| Rower | Setup | Status |
|---|---|---|
| WaterRower S4 monitor | USB cable to the Pi | :heavy_check_mark: working (December 2026) |
| SmartRow | directly over Bluetooth | :heavy_check_mark: working (December 2026) |
| SmartRow | SmartRow app with FTMS rebroadcast | :heavy_check_mark: working (December 2026) |
| WaterRower with Bluetooth ComModule | FTMS | not confirmed yet |
| Concept2 RowErg (PM5 monitor) | FTMS over Bluetooth | not tested yet, reports welcome |
| Other FTMS rowers | FTMS | not tested yet, reports welcome |

### Tested Raspberry Pi setups

| Pi setup | Status |
|---|---|
| **Raspberry Pi Zero WH** + 4-port USB hub HAT + ANT+ USB stick + USB Bluetooth dongle + OLED screen HAT (SH1106), Raspberry Pi OS Lite 32-bit (trixie) | :heavy_check_mark: **fully working** (December 2026): install, web page, OLED screen, all inputs above, ANT+ to a Garmin watch |
| Raspberry Pi 3 Model B + ANT+ USB stick + USB Bluetooth dongle, Raspberry Pi OS Lite 64-bit (trixie) | :heavy_check_mark: install tested (December 2026) |
| Raspberry Pi 4, Pi 5, Zero 2 W | not tested yet, reports welcome |

### Tested outputs: watches and apps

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

### Help wanted: test your setup

This list is small, and you can make it better! Whatever you have, another Raspberry Pi model, another FTMS
rower, another app or watch, or another ANT+ stick or Bluetooth dongle, your test helps other rowers know
what works.

If you try it, please [open a test report](https://github.com/inonoob/pirowflo/issues/new?template=test_report.md)
(whether it works or not) with:

- Pi model, Raspberry Pi OS version (32 or 64-bit), USB hub, ANT+ stick and Bluetooth dongle
- input (S4, SmartRow, FTMS rower and its brand, SmartRow app rebroadcast) and outputs (BLE, ANT+)
- apps and watches you used, and what worked or did not
- for problems: the log from the web page (the **Copy** button on the Log card)

Every working setup you report will be added to the tables above. Thank you! 🙏

## Hardware

| Part | Needed for | Notes |
|---|---|---|
| Raspberry Pi (Zero W, 3 or 4) | always | Pi 1 and 2 work too, but have no built-in Bluetooth |
| Micro SD card + 5 V / 2 A power supply | always | |
| USB cable S4 to Pi | S4 input | the Zero W needs a micro USB adapter |
| USB Bluetooth dongle (not 5.0, e.g. LogiLink BT0015) | SmartRow or FTMS input | the built-in radio serves the apps, the dongle talks to the rower. With a second dongle, the two dongles do both jobs. A Pi without built-in Bluetooth needs two dongles of **different** brands |
| ANT+ USB stick (avoid CYCPLUS) | ANT+ output | |
| USB hub | Zero W with more than one USB device | a USB hub HAT keeps it compact |
| OLED screen HAT (SH1106, 3 keys and a joystick) | optional | see [docs/Hardware](docs/Hardware) |

<table>
  <tr>
    <td align="center"><img src="docs/Hardware/IMG_20210104_155452.jpg" height="170"><br><sub>ANT+ stick and dongle</sub></td>
    <td align="center"><img src="docs/Hardware/IMG_20210104_155756.jpg" height="170"><br><sub>Pi 3 kit</sub></td>
    <td align="center"><img src="docs/Hardware/IMG_20210104_155825.jpg" height="170"><br><sub>Pi Zero W kit</sub></td>
  </tr>
</table>

A Raspberry Pi kit with case, SD card and power supply covers most of the list.

## Installation

Tested on Raspberry Pi OS Lite (Debian 13 "trixie", Python 3.13), 32-bit on a Pi Zero WH with the OLED screen
(December 2026: S4 over USB, SmartRow, the SmartRow app's FTMS rebroadcast, ANT+ to a Garmin watch, web page)
and 64-bit on a Pi 3.

1. Write Raspberry Pi OS Lite with Raspberry Pi Imager 2.0 or newer. Set the hostname, user, Wi-Fi and SSH in
   its settings (older Imager versions do not apply these settings to trixie images). The first boot of a Zero W
   takes 5 to 10 minutes.
2. Plug in the ANT+ stick and the Bluetooth dongle, then on the Pi:

       sudo apt-get update
       sudo apt-get install -y git
       git clone https://github.com/inonoob/pirowflo.git
       cd pirowflo
       sudo ./install.sh

   With the OLED screen HAT, use `sudo ./install.sh --screen` instead. Without that option the screen service
   is not installed, because it watches the GPIO pins of the buttons and one of them (GPIO 16) reboots the Pi.
   Later runs keep the screen as it is; `--no-screen` turns it off again.

3. The script installs the packages, creates the Python venv, adds your user to the `bluetooth` and `dialout`
   groups, sets up the ANT+ udev rule, the services and the web interface, then reboots. Start it with `sudo`
   from your normal user (not logged in as root): the venv, the files and the services stay owned by and run
   as your user, and a reinstall keeps your screen `settings.ini` and `logging.conf`. It takes about 10 minutes on a Pi 3 (longer on a Zero W or a slow SD card).
   If you plugged in the ANT+ stick later, just run `install.sh` again.

Over SSH, run it so a dropped connection does not stop it, and follow the log:

    nohup sudo ./install.sh > ~/pirowflo-install.log 2>&1 &
    tail -f ~/pirowflo-install.log

## Configuration

Settings are environment variables. Add them to the `[supervisord]` section of `services/supervisord.conf`,
for example `environment=PIROWFLO_BLE_ADAPTER="hci0",PIROWFLO_SMARTROW_ADAPTER="hci1"`, and restart supervisord
(`sudo systemctl restart supervisord`). `install.sh`, and so the update from the web interface, writes this file
again from `services/supervisord.conf.orig`, so add your settings again after an update, or put them in the
`.orig` file.

| Variable | Default | Meaning |
|---|---|---|
| `PIROWFLO_BLE_ADAPTER` | built-in radio (first USB dongle if there are two) | Bluetooth adapter for the BLE output (`bluetoothctl list` shows the adapters) |
| `PIROWFLO_SMARTROW_ADAPTER` | USB dongle (the second one if there are two) | adapter for the SmartRow connection |
| `PIROWFLO_FTMS_ADAPTER` | USB dongle (the second one if there are two) | adapter for the FTMS connection |
| `PIROWFLO_FTMS_DEVICE` | first FTMS rower found | MAC address or name of the FTMS rower to use |
| `PIROWFLO_FTMS_SERVICE` | the one that sends data | which FTMS service to use if the device has several |
| `PIROWFLO_SMARTROW_REST_S` | `600` | seconds without rowing before PiRowFlo lets go of the SmartRow so it can switch off; `0` keeps it connected |
| `PIROWFLO_ANT_DEVICE_NUMBER` | from `/etc/machine-id` | ANT+ device number of the rower, stable per Pi. Watches paired with the old fixed number 57591 have to pair again |
| `PIROWFLO_ANT_HRM_DEVICE` | `0` (first strap found) | device number of the ANT+ heart rate strap to use |
| `PIROWFLO_LED_ADAPTER` | the rower's radio (the first USB dongle if there are two, with the add-on on) | adapter for the LED add-on's controller |
| `PIROWFLO_LED_DEVICE` | the Devices tab choice | MAC address or name of the LED controller to use |

Without a USB dongle, the built-in radio does both the BLE output and the rower connection.
With two USB dongles, they do the BLE output and the rower connection and the built-in radio is left free
(it shares its antenna with the Wi-Fi). With the LED add-on on, the built-in radio does the BLE output instead,
the first dongle the LED controller and the second one the rower. "First" and "second" go by USB port, so they stay the same when the
hci numbers change after a reboot.

Other settings:

- **Heart rate:** with FTMS input it comes from the rower (or its Heart Rate service), otherwise from an ANT+ strap.
- **FTMS connection:** nothing is written to the rower. If the connection is lost, PiRowFlo searches again
  while the apps stay connected.
- **iOS connection parameters:** `services/update-bt-cfg.sh` sets them on the BLE output radio. For another
  radio, pass it as first argument in `ExecStart` of `/etc/systemd/system/update-bt-cfg.service` (e.g.
  `.../update-bt-cfg.sh hci1`) and run `sudo systemctl daemon-reload`.
- **More log output:** in `src/logging.conf`, set `level=DEBUG` under `[handler_consoleHandler]`.

## Updating

Press **Update PiRowFlo** on the web page. It runs `git pull --ff-only` and then `install.sh` again, which
reboots the Pi. It deletes nothing: if the folder is not a git clone, has local changes or cannot be
fast-forwarded, it stops and leaves everything as it is. Its output is shown in the log.

To update by hand, see [For developers and debugging](#for-developers-and-debugging).

## Troubleshooting

**`serial open error waiting` (S4 input) or `AccessDenied` from `bluetoothd`.** Your user is not in the
`dialout` or `bluetooth` group. `install.sh` adds them; check with `groups`. If one is missing (for example
because the script ran while logged in as root), add it with `sudo usermod -a -G dialout,bluetooth $USER` and
reboot.

**`Failed to register advertisement`.** A phone or tablet is still connected to the Pi. Close the app (or turn
off Bluetooth on the phone) and start PiRowFlo again.

**Bluetooth does not work at all.** On a fresh image Bluetooth can be soft-blocked. `install.sh` unblocks it;
check with `sudo rfkill list bluetooth` ("Soft blocked: no").

**Coxswain does not connect.** Use Coxswain 7.9 or newer.

**Something does not connect.** Look at the Connections card and the Log on the web page first: they show
whether the rower is found, which device is connected over Bluetooth and whether ANT+ is broadcasting.

**Apps connect but get no data (S4 input).**
- Listen for the reset beep of the S4 when PiRowFlo starts. No beep means the USB connection is not working:
  unplug and plug the cable in again.
- Try another USB cable; cheap ones break from plugging in and out.

**Permission errors on `venv` or `src/pirowflo.log`.** Files were created by root, from an older installer.
Fix with `sudo chown -R $USER:$USER ~/pirowflo`, or run `sudo ./install.sh` again.

## For developers and debugging

You only need this for debugging or development. Log in to the Pi over SSH (`ssh <user>@<hostname>.local`).

**Supervisor page.** The web page starts and stops the supervisord programs. Their own page (each program
there is one combination of input and output) only listens on the Pi itself, so others on your network cannot
control it. Open it through an SSH tunnel:

    ssh -L 9001:localhost:9001 <user>@<hostname>.local

and then `http://localhost:9001` in the browser on your computer. From the console:

    cd ~/pirowflo
    sudo venv/bin/supervisorctl status

**Run PiRowFlo by hand.** Stop it on the web page first, so two copies do not compete for the radios, then run
it inside the venv:

    cd ~/pirowflo
    venv/bin/python3 src/waterrowerthreads.py -i {s4,sr,ftms} [-b] [-a]

| Option | Meaning |
|---|---|
| `-i s4` / `-i sr` / `-i ftms` | input: S4 monitor over USB, SmartRow pulley, or FTMS rower over Bluetooth |
| `-b` | send the data over BLE |
| `-a` | send the data over ANT+ |
| `-h` | show the help |

Example, S4 monitor sent over BLE and ANT+: `venv/bin/python3 src/waterrowerthreads.py -i s4 -b -a`

**Services.** `pirowflo-web` (web page on port 80, `src/adapters/web/server.py`, Python standard library only),
`supervisord` (the rower programs, and their page on port 9001 on the Pi itself) and `screen` (OLED). Check them with
`systemctl status pirowflo-web supervisord screen`.

**Logs.** `src/pirowflo.log`, and for more console output set `level=DEBUG` under `[handler_consoleHandler]`
in `src/logging.conf`.

**Update by hand.**

    cd ~/pirowflo
    git pull
    sudo ./install.sh

More notes on the code are in [docs/Develop.MD](docs/Develop.MD).

## Credits

### Contributors

A big thank you to **[Davidver1](https://github.com/Davidver1)**: his pull requests inspired the restart of
PiRowFlo, which then continued with the web page, the new OLED screen, the installer and more. His
contributions:

- 🚀 **FTMS rower as input** ([#93](https://github.com/inonoob/pirowflo/pull/93)): a game changer. It lets
  PiRowFlo read any Bluetooth FTMS rower, and it is what makes the
  [SmartRow app's FTMS rebroadcast](#smartrow-app-and-garmin-watch-at-the-same-time) possible: SmartRow app and Garmin
  watch at the same time.
- Installation and startup on Debian 13 "trixie" ([#88](https://github.com/inonoob/pirowflo/pull/88))
- S4 fixes: elapsed time, heart rate, standstill and power ([#89](https://github.com/inonoob/pirowflo/pull/89))
- BLE/FTMS output that works with strict FTMS apps ([#90](https://github.com/inonoob/pirowflo/pull/90))
- SmartRow fixes ([#91](https://github.com/inonoob/pirowflo/pull/91)), ANT+ fixes such as the stroke count
  rollover and a device number per Pi ([#92](https://github.com/inonoob/pirowflo/pull/92)), and review fixes
  ([#94](https://github.com/inonoob/pirowflo/pull/94))

### Based on

Parts of the code are based on these projects, rewritten for PiRowFlo:

- [bfritscher/waterrower](https://github.com/bfritscher/waterrower): reading the WaterRower data over USB
- [PunchThrough/espresso-ble](https://github.com/PunchThrough/espresso-ble): BLE GATT server and advertiser, based on the BlueZ example
- [WouterJD/FortiusANT](https://github.com/WouterJD/FortiusANT): ANT+
- [techdiem/RasPi-OLED-Menu](https://github.com/techdiem/RasPi-OLED-Menu): the screen
- [Lucide](https://lucide.dev): the icons of the web page (ISC licence, `src/adapters/web/static/LICENSE-icons.txt`)

