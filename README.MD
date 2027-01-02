<p align="center">
  <img src="docs/logo/pirowflo.svg" width="140" alt="PiRowFlo logo">
</p>

<h1 align="center">PiRowFlo for Waterrower</h1>

<p align="center">
  <b>Your own rowing computer on a Raspberry Pi, and a bridge from your rowing machine to your apps and watches.</b><br>
  WaterRower, SmartRow, any rower with Bluetooth FTMS, and the Concept2 PM5 (experimental).
</p>

<p align="center">
  <img src="https://img.shields.io/badge/status-back%20and%20fully%20working-brightgreen" alt="status: back and fully working">
  <img src="https://img.shields.io/badge/Raspberry%20Pi%20OS-trixie-c51a4a?logo=raspberrypi" alt="Raspberry Pi OS trixie">
  <img src="https://img.shields.io/badge/python-3.13-3776ab?logo=python&logoColor=white" alt="Python 3.13">
  <img src="https://img.shields.io/badge/license-GPLv3-blue" alt="License GPLv3">
</p>

<p align="center">
  <img src="docs/webserver/film.gif" width="860" alt="Short film: PiRowFlo connects your rower to your watch, your apps and your tablet. Set up your own training, get tips while you row, and download it as a FIT file">
</p>

https://github.com/user-attachments/assets/ffd3e116-aac4-4338-85f4-44158294ff71

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#installation">Install</a> ·
  <a href="#using-the-web-page">Use the web page</a> ·
  <a href="#updating">Update</a> ·
  <a href="#troubleshooting">Troubleshooting</a>
</p>

PiRowFlo reads the live data of your rower (pace, stroke rate, power, distance, heart rate). Use it in two ways, or both
at the same time:

| 🚣 Row with PiRowFlo itself | 📡 Use it as a bridge |
|---|---|
| **New:** its own [rowing page](#rowing) on your tablet, phone or PC. Set up a training, row it and see your result. You don't need another app. | As always: PiRowFlo sends your data on to **apps** such as Kinomap or Coxswain over Bluetooth, and to **Garmin and other watches** over ANT+. |

```mermaid
flowchart LR
    Rower["Your rower<br/>S4, SmartRow, FTMS or PM5"] --> Pi["Raspberry Pi<br/>running PiRowFlo"]
    Pi -- "web page" --> Page["PiRowFlo's own rowing page<br/>tablet, phone or PC"]
    Pi -- Bluetooth --> Apps["Rowing apps"]
    Pi -- ANT+ --> Watch["Watch"]
```

Either way every training is saved on your Pi. No account and no cloud.

## What's new

<p align="center">
  <img src="docs/webserver/web-tablet.png" width="620" alt="The new rowing page: metres to go, time, pace, power, heart rate and force curve">
</p>

- 🧲 **[Reed contact upgrade](#reed-contact-upgrade)** for the Christopeit WP 1500: real watts and a pace that follows your effort,
  from a small ESP32-C3 on the rower's own sensor cables.
- 💧 **[Water level](#devices)** for every water rower, if you like.
- 🛠️ **SmartRow V3:** power and pace are now those of the stroke you just rowed, not of the one before. Checked with a recording, not
  yet on a real V3: [tell us how it goes](https://github.com/inonoob/pirowflo/issues/new?template=test_report.md).
- 🔎 **[Pick your rower](#devices):** tap **Add a rower**, and PiRowFlo shows the rowers around you: what each probably is, with a
  picture, what it sends and which one is closest. It remembers them like a phone remembers Wi-Fi networks, and connects only to the
  one you tap. Each rower has its own sensors, maintenance and a switch to keep it out of Progress.
- ❤️ **[Heart rate straps over Bluetooth](#devices)**, next to ANT+, chosen in the same way. An athlete can have both.
- 🏨 **[Travel access point](#system):** in a place without a Wi-Fi it knows, the Pi makes its own, so you can still open the page.
  Without internet it takes the time from your phone.
- 🥇 **[Level](#rowing):** after a set distance, a link to Rowing Level to see how good your time is.
- 🙋 **[Request your rower](#request-your-rower)** if it does not work with PiRowFlo yet.
- 🧪 **[Concept2 PM5](#concept2-pm5), experimental:** over a USB cable, its own Bluetooth or ANT+, with the force curve over USB and
  Bluetooth. Nobody has tried it on a real PM5 yet: if you have one, please
  [tell us how it went](https://github.com/inonoob/pirowflo/issues/new?template=test_report.md).
- ⚡ **[FTP](#progress):** an estimate from your hard rows, a 20 minute test and a forecast, and
  [your zone](#while-you-row) live while you row.
- 🚣 **[Rowing page](#rowing):** just row, or set a distance, a time, a pyramid, HIIT or your own steps, with a target pace or
  power and your record to beat. With a SmartRow or a Concept2 PM5 you see the force curve of every stroke.
- 📌 **[Your own trainings](#your-own-trainings):** save a HIIT, a pyramid or your own steps under a name and row it again.
- 🏎️ **[Race](#rowing)** against your target pace or your record: the bar shows how far you are in front or behind.
- 🔁 **[Pull : recovery](#rowing)** live and for every training: how long you rest in a stroke compared with the pull.
- 🧑‍🏫 **[Trainer](#trainer):** compares your strokes with your own easy stroke and tells you what to do better: legs, back or
  arms (SmartRow or Concept2 PM5, experimental, off until you switch it on). With a moving rower in your own rhythm, and six common mistakes
  beside the right way.
- 🖥️ **[Small screen](#oled-screen):** choose a training, see your record and heart rate, and a turning rower as screensaver.
- 🆚 **[Compare](#compare-trainings)** two to four trainings side by side: who was in front, pace, power, heart rate and force.
- 🏁 **Summary** after each training: new record or not, your last three, heart rate, power and an estimated VO2max.
- 📈 **[Progress](#progress):** your fitness, times and distances, from the last week to two years, with a dot for every training.
- 📊 **[Trainings](#trainings):** graphs of pace, power, force and heart rate, FIT files for Garmin Connect or Strava, and all
  of them in one download. New: watts per kg and watts per heartbeat.
- 🗂️ **Prepared for the new rowing FIT files:** PiRowFlo already writes the open
  [Rowing Data Standard](https://github.com/Rowing-Industry-Trade-Association/rowing-data-standard) of the Rowing Industry
  Trade Association, with every single stroke. See [Rowing FIT](#trainings).
- ✋ **[Ready](#connections):** nothing counts until you tap it, then your first pull starts the timer.
- 🔧 **[Maintenance](#maintenance):** a drawing of your rower shows what needs care, and keeps the date of everything you did.
  Water rowers now follow the times in WaterRower's own guide. With more than one rower, the name is a drop-down.
- 💾 **[Backup](#system)** of everything in one file, and protection against power cuts while you row.
- 🎨 **New look** for all pages: day or night, eight colours, full screen, and your own way to write times and dates.
- ✨ **Pages in motion:** pages build up from left to right and lists from top to bottom, on your PC, tablet and phone.
  The [Connections](#connections) page shows your rower as a drawing with its sensors. If you prefer it calm, turn on
  "reduce motion" or "remove animations" on your device.
- 🔗 **One training stays one training,** also when the SmartRow drops out for a moment or an app sends a reset.

<p align="center">
  <img src="docs/webserver/web-motion.gif" width="720" alt="Tapping trainings one after the other: the numbers slide in and the graphs are drawn from left to right">
</p>

## Which rowers work

| Rower (choose one) | Connection | Good to know |
|---|---|---|
| WaterRower S4 monitor | USB cable from the S4 to the Pi | The simplest setup. The S4 beeps once when PiRowFlo starts. |
| SmartRow | Bluetooth, straight from the SmartRow | No phone needed, but the SmartRow app can't be connected at the same time. Shows the force curve of every stroke. |
| FTMS rower | Bluetooth | Any rower with the Fitness Machine Service (FTMS), whatever the brand. See [FTMS rowers](#ftms-rowers). |
| Concept2 PM5 | USB cable, or Bluetooth | Shows the force curve of every stroke. **Experimental:** not tested on a real PM5 yet. See [Concept2 PM5](#concept2-pm5). |
| ANT+ rower | ANT+ stick | For a Concept2 PM5 without a cable that keeps its Bluetooth for ErgData. **Experimental:** not tested on a real PM5 yet. |

What has been tested: [docs/Tested-devices.md](docs/Tested-devices.md). For developers: [docs/Develop.MD](docs/Develop.MD).

Read the [LICENSE](LICENSE) first. By using this software you agree to it.

### Request your rower

Your rower is not in the list? Try it as an [FTMS rower](#ftms-rowers) first: FTMS is the Bluetooth standard for fitness
machines, and any rower that speaks it should work.

If it doesn't work, [request your rower](https://github.com/inonoob/pirowflo/issues/new?template=add_my_rower.yml) and we will
check if it is possible:

- **It has FTMS** but does not work with PiRowFlo: send the request with the log.
- **It has no FTMS:** only rowers that send a **force curve** are looked at. For the normal numbers, such as pace,
  distance and power, please ask the maker for FTMS.

It helps most if you can test a trial version. A request is a wish, not a promise.

## Quick start

1. **Prepare the Pi:** write *Raspberry Pi OS Lite* (trixie) to an SD card, plug in the USB sticks and start it.
2. **Install PiRowFlo** once over SSH (about 10 minutes, then the Pi reboots):

       sudo apt-get update && sudo apt-get install -y git
       git clone https://github.com/inonoob/pirowflo.git
       cd pirowflo
       sudo ./install.sh          # add --screen if you have the OLED screen

3. **Connect:** open `http://<hostname>.local` in a browser, go to **Connections**, pick your rower and where
   to send the data, and press **Start connection**.
4. **Connect your watch or app** (optional): on a Garmin watch start an indoor rowing activity and pair the
   fitness equipment over ANT+. In an app pick PiRowFlo as the Bluetooth rower.
5. **Row:** put the handle back, tap **Ready**, and your first pull starts the timer.

The steps in detail are below.

## Contents

- [What's new](#whats-new)
- [Which rowers work](#which-rowers-work): [request your rower](#request-your-rower)
- [Installation](#installation): [what you need](#what-you-need), [step by step](#step-by-step)
- [Using the web page](#using-the-web-page): [Connections](#connections), [Rowing](#rowing), [Trainer](#trainer),
  [Trainings](#trainings), [Progress](#progress), [Athletes](#athletes), [Devices](#devices),
  [Maintenance](#maintenance), [System](#system)
- [FTMS rowers](#ftms-rowers): any rower with Bluetooth FTMS
- [Reed contact upgrade](#reed-contact-upgrade): watts for a Christopeit WP 1500
- [Concept2 PM5](#concept2-pm5): over USB, Bluetooth or ANT+
- [SmartRow app and Garmin watch at the same time](#smartrow-app-and-garmin-watch-at-the-same-time)
- [OLED screen](#oled-screen)
- [Updating](#updating)
- [Troubleshooting](#troubleshooting)
- [Credits](#credits)

## Installation

### What you need

| Part | Needed for | Notes |
|---|---|---|
| Raspberry Pi (Zero W, 3 or 4) | always | Pi 1 and 2 work too, but have no built-in Bluetooth |
| Micro SD card + 5 V / 2 A power supply | always | |
| USB cable S4 to Pi | S4 input | the Zero W needs a micro USB adapter |
| USB Bluetooth dongle (not 5.0, e.g. LogiLink BT0015) | SmartRow or FTMS input | the built-in radio serves the apps, the dongle talks to the rower. With a second dongle, the two dongles do both jobs. A Pi without built-in Bluetooth needs two dongles of **different** brands |
| ANT+ USB stick (avoid CYCPLUS) | ANT+ output or an ANT+ rower | |
| USB hub | Zero W with more than one USB device | a USB hub HAT keeps it compact |
| OLED screen HAT (SH1106, 3 keys and a joystick) | optional | see [docs/Hardware](docs/Hardware) |

<table>
  <tr>
    <td align="center"><img src="docs/Hardware/IMG_20210104_155452.jpg" height="170"><br><sub>ANT+ stick and dongle</sub></td>
    <td align="center"><img src="docs/Hardware/IMG_20210104_155756.jpg" height="170"><br><sub>Pi 3 kit</sub></td>
    <td align="center"><img src="docs/Hardware/IMG_20210104_155825.jpg" height="170"><br><sub>Pi Zero W kit</sub></td>
  </tr>
</table>

### Step by step

1. **Write the SD card.** Use Raspberry Pi Imager 2.0 or newer and choose *Raspberry Pi OS Lite* (trixie). Set the
   hostname, user, Wi-Fi and SSH in its settings (older versions of the Imager don't apply them to trixie).
2. **Plug everything in:** the ANT+ stick and, for SmartRow or FTMS, the USB Bluetooth dongle. With an S4, the
   USB cable to the monitor. Start the Pi. The first start of a Zero W takes 5 to 10 minutes.
3. **Log in** from your computer: `ssh <user>@<hostname>.local`
4. **Install:**

       sudo apt-get update
       sudo apt-get install -y git
       git clone https://github.com/inonoob/pirowflo.git
       cd pirowflo
       sudo ./install.sh

   With the OLED screen HAT use `sudo ./install.sh --screen` instead. Don't use that option without the screen: it
   watches the pins of the buttons, and one of them restarts the Pi.
5. **Wait for the reboot.** The installation takes about 10 minutes on a Pi 3, longer on a Zero W.
6. **Open the web page:** `http://<hostname>.local`, for example `http://raspberrypi.local`, or the Pi's IP address.

Run the script with `sudo` from your normal user, not logged in as root. If you plug in the ANT+ stick later, run
`sudo ./install.sh` again: your trainings and settings stay.

If your connection to the Pi is shaky, run the installation so that it goes on without you, and follow the log:

    nohup sudo ./install.sh > ~/pirowflo-install.log 2>&1 &
    tail -f ~/pirowflo-install.log

## Using the web page

<p align="center">
  <img src="docs/webserver/hero-devices.png" width="860" alt="The PiRowFlo web interface on a PC, a tablet and a phone">
  <br><sub>Row, follow your progress and set everything up from any browser on your network: PC, tablet or phone.</sub>
</p>

Open **`http://<hostname>.local`** in a browser on your PC, tablet or phone. Everyday use needs no SSH and no commands.
A tablet or phone on the rower works as its display: the button at the top right shows the page in full screen, and the
screen stays on while you row.

| Page | What it is for |
|---|---|
| [Rowing](#rowing) | set up a training, row it, see the summary |
| [Trainings](#trainings) | everything you rowed, with graphs and FIT files |
| [Progress](#progress) | your fitness, times and distances over time |
| [Connections](#connections) | choose the rower and the outputs, start and stop |
| [Devices](#devices) | pick the rower you row on and the heart rate strap you wear |
| [Maintenance](#maintenance) | reminders to look after the rower (optional) |
| [System](#system) | colours, backup, update, shut down, log |
| [Your name](#athletes) | who rows now, and the athletes: heart rate, FTP, weight, height |

### Connections

Start here. The Pi has to be connected to your rower before you can row.

<p align="center">
  <img src="docs/webserver/web-connect.gif" width="720" alt="Connections page: the rower with its sensors, then Start connection, the steps one after the other, and Ready">
</p>

1. **Who is rowing:** tap the name at the top right and pick yourself, if you added [athletes](#athletes).
2. **Your rower** is drawn with its sensors. Tap the one to use: S4 Monitor (USB), SmartRow or FTMS rower (both
   Bluetooth), or ANT+ rower. You see the sensors of the rower you picked
   under [Devices](#devices). With more than one rower, tap its name to pick another one here too.
3. **Send the data to:** switch on Bluetooth for apps, ANT+ for watches, or both.
4. Press **Start connection**. Pull the handle once if the rower is asleep.
5. When the rower is connected, put the handle back. Tap **Go to Rowing in PiRowFlo** to row with the
   [Rowing](#rowing) page, or **READY and go to your app** to row with an app.

**Connections** on the right shows whether the rower, the heart rate, the app and the watch are connected. Below the
rower and the heart rate stands what you chose under [Devices](#devices), so you see before the start what PiRowFlo connects to.

<p align="center">
  <img src="docs/webserver/web-connections.png" width="720" alt="Connections page before the start: the rower and the heart rate strap that PiRowFlo connects to">
</p>

- **Why Ready?** Nothing counts until you tap it, so the pull that wakes the rower doesn't start the timer. PiRowFlo
  then sets the SmartRow or the S4 back to 0. An S4 with a programmed workout is not reset. FTMS and ANT+ rowers need no
  tap: the timer starts when their numbers go up.
- **Stop connection** saves the session and disconnects everything. Stop first to change the rower or the outputs.

### Rowing

Row without any other app: this page sets up the training, shows it while you row and keeps the result. It
is the page the Pi's address opens. If you like, apps and your watch get the data at the same time.

Choose a training on the left, change it with **−** and **+**, and tap **Ready**.
Your first pull starts the clock. Without a connected rower the button is orange and says **Start connection**. On a phone
the kind of training is one button with a list.

<p align="center">
  <img src="docs/webserver/web-setup.png" width="620" alt="Rowing page: setting up 5.000 m with a target pace, half marathon and marathon beside it">
</p>

| Training | What you set |
|---|---|
| **Just row** | nothing, row as long as you like |
| **Distance** | 2.000, 5.000, 6.000, 10.000 m, a half marathon (21.097 m), a marathon (42.195 m) or your own, and a target |
| **Time** | 20, 30, 45, 60 min or your own, and a target |
| **Pyramid** | steps that get longer and shorter again, by time or distance, with pauses, warm-up and cool-down |
| **HIIT** | hard parts and pauses, the number of rounds, warm-up and cool-down |
| **Own steps** | up to 30 steps, each with its own time or distance and its own target |

In a pyramid or HIIT training, tap a step or a pause to change only that one.

**Target:** the button **Pace ⇄ Watt** switches between a pace per 500 m and a power in % of your FTP, with the watts
beside it. For power, fill in your FTP under [Athletes](#athletes). A training set in % fits everyone who rows it.
The pace that goes with a power is an estimate, your rower's own watts can differ a little.

**Race against** adds a rival to the bar at the top: your **target pace**, or **My current record** for that distance or
time. In a pyramid, HIIT and own steps the record is your best average pace over the same blocks with the same pauses; your
rival then rows every block at the pace of that day. **Off** rows without one.

#### Your own trainings

<p align="center">
  <img src="docs/webserver/web-steps.png" width="620" alt="Rowing page, own steps: step 2 of 7, 8 minutes at 90 % of the FTP, raced against the current record">
</p>

**Own steps** is a training you put together yourself: tap a step in the drawing and set its length and target. **Add step**
copies the step, **Delete** takes it out, **‹ Move** and **Move ›** change its place. Four ready-made ones are there to start from.
The colour of a step follows your power zones: light for zones 1 and 2, Recovery and Endurance (up to 68 % of your FTP), darker for
zone 3, Tempo (to 82 %), and full from zone 4, Threshold. A step in zone 1 or 2 has a target, but no race against it.

<p align="center">
  <img src="docs/webserver/web-mine.png" width="620" alt="Rowing page, HIIT: the list My trainings with three saved trainings">
</p>

- **Save as…** keeps a HIIT, a pyramid or own steps under a name, on the Pi, for every tablet and phone and for all athletes.
- **My trainings** lists them. When you change one, the button says so, and **Save as…** replaces it or keeps both.
- **Rename or delete** is the last line of the list. Keep **Delete** pressed, a short tap does nothing.
- The name is on the page while you row, in the summary and in [Trainings](#trainings).

#### While you row

You see (picture under [What's new](#whats-new)) what is left, the time, pace, stroke rate, power and
heart rate, and when you will finish compared with your record. With a SmartRow or a Concept2 PM5 you also see the **force curve**: how
hard you pull from the start to the end of each stroke.

<p align="center">
  <img src="docs/webserver/web-power-zone.png" width="620" alt="Rowing page during a step at 75 % of the FTP: power in zone 3, below it the seven zones, a bar that shows how much of the zone is used, and Tempo, 15 W to zone 4; the same for the heart rate">
</p>

- **Your zone:** below power and heart rate you see your zones (seven for power, five for heart rate) and in which one you row. The
  bar below them is your zone alone: it fills up from the start of the zone to the next one. Below it stand the name and the room that
  is left, for example "Tempo, 15 W to zone 4". Power needs your FTP and takes the average of the last 10 seconds, heart rate needs your
  max heart rate.
- **The race:** the bar is light green while you are in front of your rival and light red while you are behind. The gap is
  written below it. Every finished part stays green or red.
- **Pull : recovery** compares the time you pull with the time you roll back, as an average of the last strokes: 1 : 2.0
  means the way back takes twice as long. It needs a SmartRow, an S4 or a Concept2 PM5. The summary, the details of a training and Compare
  show it too, also for every 500 m.
- A set training stops and saves by itself at the end, exactly at the distance or time you set.
- **Stop session** saves what you rowed so far. Sessions under 100 m are not kept.
- **Dismiss session** ends it without keeping it. Keep it pressed, a short tap does nothing.
- **Stop your watch yourself.** The page counts down to the finish so you can stop it in time. Garmin watches ignore the stop signal that PiRowFlo sends over ANT+.

<p align="center">
  <img src="docs/webserver/web-summary.png" width="620" alt="Summary after rowing: result, record and VO2max">
</p>

**The summary** shows your result, whether it is a new record, your last three of the same kind, and these tabs:
**Fitness** (an estimated VO2max), **Heart rate**, **Power**, **Stroke**, **Pull and recovery** and **Level**. For the VO2max
PiRowFlo needs your weight and sex under [Athletes](#athletes), and a Distance or Time training of at least 4 minutes
and 1.000 m rowed to its end. It takes the average power of your equal 2.000 m time, and there is one formula for men
and one for women. The page names the one it used, marked with an asterisk (*):

| | VO2max in ml/min, W = average power over 2.000 m | Source |
|---|---|---|
| Men | 10.96 × W + 1168 | [Jensen et al. 2021](https://doi.org/10.1123/ijspp.2019-0932), A Maximal Rowing Ergometer Protocol to Predict Maximal Oxygen Uptake |
| Women | 8.8 × W + 1631 | [Klusiewicz and Faff 2003](https://www.researchgate.net/publication/47619695_Indirect_methods_of_estimating_maximal_oxygen_uptake_on_the_rowing_ergometer), Indirect methods of estimating maximal oxygen uptake on the rowing ergometer |

Divided by your weight, that is the ml/kg/min on the page.

**Level** comes after a Distance training rowed to its end. It shows your distance and time, and a link to
[Rowing Level](https://rowinglevel.com/), where you type them in to see how good your time is for your sex, age and weight.
Its levels are for the Concept2 RowErg. A SmartRow compares well with it. The S4 counts more metres, about 10.6 % in
[one test](https://www.reddit.com/r/Rowing/comments/dtm8v7/) with both on the same rower, so after a row with the S4 the page shows an
estimate of your time with a SmartRow. Your rower can differ, and the training itself keeps the S4's own numbers.

The link is there with the kind permission of Michael Clark, founder of Strength Level, the makers of Rowing Level (December 2026).
Thank you! The permission is for the link: PiRowFlo holds none of their levels or tables.

<p align="center">
  <img src="docs/webserver/web-level.png" width="620" alt="Summary, Level: 5.000 m, time as a SmartRow about 23:02, the S4 said 20:49, and the button Compare on Rowing Level">
</p>

#### Trainer

Still experimental: this part needs more work, so take its tips as a hint.

The trainer tells you which part of your stroke to work on. It is off until you switch it on under **System** →
**Trainer**: **After the row** adds a page to the summary, **While rowing too** also gives you tips on the rowing page. It
needs the force curve of a SmartRow or a [Concept2 PM5](#concept2-pm5) (USB or its own Bluetooth).

<p align="center">
  <img src="docs/webserver/web-trainer.gif" width="720" alt="Trainer page after rowing: a box for every 500 m, the force curve over the easy stroke, the moving rower and what to do">
  <br><sub>After the row: tap a box to see where force is missing, and what to do about it.</sub>
</p>

<p align="center">
  <img src="docs/webserver/web-trainer-live.gif" width="720" alt="Rowing page with a tip of the trainer: Strong finish, and the moving rower beside the force curve">
  <br><sub>While rowing: a tip on the force curve, with the moving rower beside it.</sub>
</p>

It knows your **easy stroke**: the average of your calm strokes, half from your last five rows and half from the first
minutes of today. A few strokes of a short test row don't change it: at one stroke rate it needs 60 of them. Every stroke
is compared with it at the nearest stroke rate, and drawn over it with the same peak, so only the shape and the length count,
not how hard you pull. From the second half of your rows it learns your **usual sprint**, at rates that your calm strokes
don't have. For a stroke rate that your last five rows don't have, it looks further back through all your trainings, the newest
first, and says which month the strokes are from. As soon as you row at that rate again, the new strokes take over.

It also checks the **curve itself**, so it finds a mistake that you always make, and one in a sprint it can't compare yet: a
good curve is one smooth hill, with its peak at about 40 % of the pull, and the strokes look alike. A higher rate changes
the stroke, so a part more than 3 strokes a minute away from everything it knows is not compared: its box is grey and says
"Curve OK" when the curve has no clear mistake.

| Tip | What it saw | What to do |
|---|---|---|
| **Legs first** | the force comes late | push with your legs, and keep your arms straight until your legs are almost straight |
| **More back** | the force drops after the peak | swing your back while your legs still push |
| **Strong finish** | the pull fades early | swing back first, then pull the handle through to your ribs |
| **Longer strokes** | your strokes are at least 4 % shorter than your easy stroke, or shorter than 65 % of your height | all the way forward, all the way to your ribs |
| **Same strokes** | the shape of your strokes differs a lot from one to the next (only after the row) | row slower and make every stroke the same |

- **While you row** it gets to know your stroke of today first, for about 45 strokes. Then it looks at your last 8 strokes. A tip
  stays for some strokes, and comes back later if nothing changed.
- **After the row** every 500 m has its verdict, in at most ten boxes; a pyramid or HIIT training has one for every hard
  block. Tap a box to see its curve, what happened and what to do.
- **Show the rower** (System, below Trainer, off by default) adds a moving figure that repeats your stroke, with its handle at
  the same place as the dot on the force curve. The part of the body that works lights up, the part of the tip is pink.
  **To correct me**: while you row it comes with a new tip for 5 strokes, then the heart rate graph is back. **All the time**: it
  stays in place of the heart rate graph; the heart rate itself stays. After the row it repeats your average stroke of the
  whole row, or of the box you tap, in slow motion and in your own rhythm there: with a pull of 0.9 s and a recovery of 2.1 s
  it goes back 2.3 times as slowly as it pulled. Rows from before PiRowFlo measured this are shown as 1 : 2, and say so. The bar below
  the rower fills with the pull, then with the recovery. The SmartRow only measures the handle, so the figure shows how the stroke should look, not how you sat.
- **Common mistakes** shows six of them, each with the force curve it makes, and says which PiRowFlo can notice. **Compare with the
  right way** puts the right rower beside the wrong one and both curves in one graph. The curves are examples, drawn from what the
  sources say and not measured; a mistake that no source gives a curve for has none. It is help for
  everyone, not a verdict on your row. They come from
  [Concept2](https://www.concept2.com/training/improve-your-rowing-technique) and [BOXROX](https://www.boxrox.com/?p=160840).

  <p align="center"><img src="docs/webserver/web-mistakes.gif" width="720" alt="Common mistakes: the force curves of the wrong and the right way in one graph, and both rowers side by side"></p>

- In **Trainings** the trainer is the last part of a training's details page. While it is off, nothing of it is shown.
- **Compared with**, on every page, says how many strokes your easy stroke is made of, at what rate and length, and from which
  rows. A pink box also says how much force is missing, and what PiRowFlo's own limit is. The curve of the SmartRow ends
  just before 150 cm, so on longer strokes the last centimetres are not compared.
- **"Good" means like your own easy stroke, without a clear mistake in the curve**, not a perfect stroke. There is no official
  curve, and every rower has a personal one, so the limits of that check are wide. Force that drops and comes back by more
  than 4 % of the peak is a dip: [Concept2](https://www.concept2.com/blog/improving-your-rows-with-the-force-curve) wants a
  smooth curve. A peak after 55 % of the pull is late, as in [biomex.studio](https://biomex.studio/rowing/) after Kleshnev;
  [measured](https://ojs.ub.uni-konstanz.de/cpa/article/view/853/779) on a rowing machine it was at 37 to 41 %. Strokes may
  differ by 7 % of the peak: those of people who don't row
  [differ about three times as much](https://pubmed.ncbi.nlm.nih.gov/23756001/) as those of the best. The 4 and 7 % are our own choice.
- The length has a limit of its own too, 65 % of your height (117 cm at 180 cm). People who were never shown how to row pull
  [54 to 64 %](https://pubmed.ncbi.nlm.nih.gov/23756001/) on average, trained rowers [77](https://pubmed.ncbi.nlm.nih.gov/15947728/) to 88 %. Without
  your height under [Athletes](#athletes) it takes an [average one](https://ourworldindata.org/human-height) and says so.
  Strokes below that limit never become your easy stroke.
  What a short stroke lacks is pink, at the end of the curve and at both ends of the rower's handle: the SmartRow can't tell
  whether you start too late or stop too early. The curve shows
  where force is missing, and the usual order of legs, back and arms tells what that means. It is not a real coach.

**Sources:** below every tip, exercise and common mistake the page names where it comes from, with a link. How many slow strokes to
practise, and how much force may be missing (7 to 18 %), are PiRowFlo's own choice.

**Where the idea comes from:** the trainer is inspired by the projects [SmartRowBridge](https://github.com/madooroy/SmartRowBridge)
and [Oarlink](https://github.com/oarlink/oarlink), which compare you with your own easy strokes. PiRowFlo's
trainer is written from scratch with other tips and limits. What the shape of a force curve means comes from
[Concept2](https://www.concept2.com/blog/improving-your-rows-with-the-force-curve),
[RowIQ](https://rowiqapp.com/blog/how-to-analyze-your-concept2-force-curve) and
[Biomex](https://biomex.studio/rowing/).

### Trainings

Every session is saved on the Pi: when a training ends, when you stop, when the monitor is reset, or after 5 minutes
without rowing. If the SmartRow drops out for a moment, or an app sends a reset, it stays one training.

<p align="center">
  <img src="docs/webserver/web-trainings.png" width="720" alt="Trainings page: the list and one training beside it">
</p>

<p align="center">
  <img src="docs/webserver/web-trainings-rower.png" width="720" alt="Trainings page with two rowers: the name of the rower stands below each training">
</p>

- **On top:** what you rowed in the last 7 days, in the last 30 days and in total.
- **Find a training:** filter by kind and by week or month, and sort by newest, distance, pace or TSS.
- **The name** is the one you saved the training under. Without one you see what it was, such as "HIIT, 8 x 1 min".
- **Just row or External app:** a training without a set distance or time is called **External app** when an app or watch was
  connected over Bluetooth and you started nothing on the Rowing page. All others are called **Just row**. The details
  show the name of the app. A watch on ANT+ only listens, so PiRowFlo can't see it.
- **The rower** stands below the name when you row on more than one, and always beside the date of an open training.
- **Not counted** below the date: the rower has **Count in Progress** off ([Devices](#devices)), so the training is left out of
  Progress, FTP, VO2max and your records. Switch it on, and the mark is gone.
- **Your records** have a ★: the best training of each set distance or time. Choose **Records** instead of **All kinds** to
  see only them.
- **Click a training** to see it beside the list. **Details** opens the full page with graphs of pace, power, force,
  heart rate, stroke rate, distance per stroke, and pull and recovery, the time in each zone, watts per kg (with your
  weight under [Athletes](#athletes)) and watts per heartbeat. **Summary** opens the summary you saw after rowing.
- **Download** beside a training has two files. **FIT** is for Garmin Connect (**Import data**), Strava and other sites:
  indoor rowing with strokes, pace, power, heart rate and a lap every 500 m.
- **Rowing FIT** is the second one, for rowing programs that read the
  [Rowing Data Standard](https://github.com/Rowing-Industry-Trade-Association/rowing-data-standard), with every single
  stroke. With a SmartRow or S4 it also has the exact time of each stroke, and with the S4 the time of the pull and
  the recovery. Upload only one of the two files.
- **Download** above the list saves all trainings shown in it as one ZIP file.
- **Delete** removes a training. Keep it pressed, a short tap does nothing. The totals stay, like an odometer.

<p align="center">
  <img src="docs/webserver/web-details.png" width="720" alt="One training in full: pace, power, force and heart rate">
</p>

#### Compare trainings

Tap **Compare**, tick two to four trainings in the list, and tap **Compare** again.

<p align="center">
  <img src="docs/webserver/web-compare.png" width="720" alt="Two trainings of 5.000 m side by side, with the gap between them">
</p>

- **One sentence** says which one was faster, and by how much. The numbers are listed below it, with the water level.
- **The gap** shows who would have been in front at each moment if both had started together.
- **The graphs** lie over each other: pace, power, heart rate, stroke rate and force, over distance or over time.

PiRowFlo keeps up to 5 GB of trainings (an hour takes about 0.2 MB), less when the SD card is getting full. The oldest
are then deleted first.

### Progress

<p align="center">
  <img src="docs/webserver/web-progress.png" width="720" alt="Progress page: VO2max over a month and ten tiles">
</p>

Pick all trainings, one kind, or one distance or time such as 5.000 m, and a period from the last week to two years. Tap
a tile to see it as a graph: VO2max, FTP, time rowed or your best time, pace, power, power per kg, heart rate, stroke
rate, distance and calories. The small line in each tile compares with the time before.

- **Every dot** is a training in Week and Month, and the average of a week or a month in the longer periods. Tap one to see
  its value.
- **Faster is lower:** times and pace go down when you get faster. Everything else goes up.
- **The average** of the period is below the large number.

**FTP** is an estimate from your hard rows. Until there is one, the tile shows the FTP you typed in.

<p align="center">
  <img src="docs/webserver/web-ftp.png" width="720" alt="Progress page, FTP: five tests in six months, the button Use 209 W and a forecast of 209 to 218 W">
</p>

- **The test:** tap **Row the 20 min test**, warm up, and row 20 minutes as hard as you can keep up. Your FTP is about 95 %
  of that power.
- **Other rows** count when their best 6 to 60 minutes show more than the FTP in use. Easy rows never lower it, only a
  test does. Trainings you saved before count too.
- **You decide:** tap **Use … W** to take the new value for your power zones and targets. It never changes by itself. The
  dashed line is the FTP in use.
- **The forecast** for the next 6 weeks comes after three hard rows over at least four weeks. It is a range, not a promise.

### Athletes

Tap the name at the top right to say who rows now. **Edit athletes** at the end of the list opens this page.

<p align="center">
  <img src="docs/webserver/web-athletes.png" width="720" alt="Athletes page: editing a profile">
</p>

**Add athlete** makes a profile for everyone who rows. Only the name is needed. The rest adds something:

| If you fill in | You get |
|---|---|
| Max heart rate | heart rate zones, on the page and in the FIT file (you can change where each zone starts) |
| FTP (the power you can hold for about an hour) | power zones, normalized power, IF and TSS, and [targets](#rowing) in % of it |
| Weight and sex | the VO2max estimate |
| Height | how long your strokes should be, for the [trainer](#trainer) |
| ANT+ strap, Bluetooth strap | PiRowFlo picks this athlete by itself when the strap is connected. A strap that sends both ways can be set in both |

**Select** says who rows now. **Guest** is for visitors: basic FIT file, no zones.

### Devices

PiRowFlo remembers your rowers, like a phone remembers Wi-Fi networks. Pick the one you row on, and it connects to that
one and no other.

<p align="center">
  <img src="docs/webserver/web-devices.png" width="720" alt="Devices page: the list of rowers, with the chosen one and its sensors beside it">
</p>

**Known rowers** (tap **Currently selected rower** at the top):

1. Wake the rower with a pull and tap **Add a rower**. PiRowFlo looks around for 30 seconds and shows what it finds at once:
   what it probably is, with a picture if there is one, what it sends, and which one is closest to you. An S4 or a PM5 on the USB cable is listed too.
2. Tap **Add** next to yours. PiRowFlo only asks when there is a choice: a Concept2 can use Bluetooth, the USB cable or ANT+,
   and an S4 and a SmartRow may be on the same rower. The rower gets a name, which you can change, and is chosen at once.
3. Next time, tap the rower you row on. Its sensors and settings open at once.

How PiRowFlo talks to the rower, and where the data goes, you set on [Connections](#connections).

<p align="center">
  <img src="docs/webserver/web-another-rower.png" width="720" alt="Devices page: rowers found around you, each with what it probably is and what it sends">
</p>

- **Not in the list?** **Add it by hand**: give it a name, choose its model and tick the sensors it has. Only those that fit the model
  are listed; for a rower that isn't in the list of models, choose "Another model". PiRowFlo takes the first sensor of that kind it finds, and remembers it once you have rowed.
- **Location**: if you like, write down where the rower is, for example "At home" or the name of a hotel. It shows below its name
  and you can change it at any time. It stays on your Pi.
- **Only once, for example in a hotel?** Tap it and **Forget this rower** afterwards. Its trainings stay.

<p align="center">
  <img src="docs/webserver/web-new-rower.png" width="560" alt="A new rower by hand: its name, its model, where it is and its sensors">
</p>

**Connection** has a drawing of the rower you tapped, if there is one, and its sensors. An S4, a SmartRow and a tablet that sends the data on can all be on
one rower. **Add a sensor** adds one, or moves it over from another rower. It only offers what fits:

| Rower | What can be on it | Not supported yet |
|---|---|---|
| WaterRower | S4 Monitor, SmartRow, a tablet that passes the SmartRow on (FTMS) | SmartRow handle, WaterRower's Power Handle, an S4 on a serial cable |
| Concept2 | Bluetooth, USB cable, ANT+ | |
| Christopeit WP 1500 | its own Bluetooth, the [C3 sensor](#reed-contact-upgrade) | |
| Another known rower | its own Bluetooth | |

<p align="center">
  <img src="docs/webserver/web-add-sensor.png" width="720" alt="Devices page: add a sensor to a WaterRower, only what fits is offered">
</p>

**Known sensors** has them all in one drop-down, so you can add one that is switched off or not nearby: PiRowFlo takes the first one of that
kind it finds, and remembers it once you have rowed. What is on the rower already or isn't supported yet is grey.

With no sensor saved, PiRowFlo takes the first rower it finds.

**Options for this rower**:

- **Count in Progress**: the numbers of two rowers often don't compare. Switch it off, and the trainings of
  that rower are still saved, but don't count for Progress, FTP and VO2max, and are never a record. This also goes for the
  trainings it already has, and you can change it back at any time.
- **Maintenance**: [reminders](#maintenance) for this rower only, off until you turn them on.
- **Water level** (button below its name, water rowers only): the litres in the tank. They are saved with each training, so you can
  compare fairly after a refill. You can leave it empty.

<p align="center">
  <img src="docs/webserver/web-second-rower.png" width="720" alt="Devices page: a rower that doesn't count in Progress, with Maintenance off">
</p>

**Known heart rate straps** (tap **Currently selected heart rate strap** at the top) work in the same way: tap the one you wear, and
PiRowFlo connects to that one and no other. It reads two kinds:

- **Bluetooth:** any strap, armband or watch that sends its heart rate in the standard way. It needs no extra hardware.
- **ANT+:** needs the ANT+ stick and the ANT+ output switched on.

<p align="center">
  <img src="docs/webserver/web-straps.png" width="720" alt="Devices page: the list of heart rate straps, with the chosen one and its options beside it">
</p>

<p align="center">
  <img src="docs/webserver/web-add-strap.png" width="720" alt="Devices page: heart rate straps found over Bluetooth and ANT+">
</p>

- **Add a strap**: put it on first. PiRowFlo looks around for 30 seconds; **Add** saves the strap and selects it. A strap
  that sends both ways is listed twice, choose either. Many straps take only one or two Bluetooth connections, so close the app on your
  phone if yours isn't found. An ANT+ strap can also be **added by hand** with its number.
- **First strap found** takes any strap. Choose it when several people row here: each strap picks its [athlete](#athletes).
- **No strap yet?** PiRowFlo takes the first one it finds and remembers it once you have rowed.
- **Heart rate from**: the rower, the strap, or Auto (the rower first, then the strap).

A scan and another rower or strap need the connection stopped. Changes apply at the next start.

### Maintenance

Off until you turn it on for a rower, on the [Devices](#devices) page. It reminds you to look after that rower,
by distance or by time. A rower without it still counts its metres.

<p align="center">
  <img src="docs/webserver/web-maintenance.png" width="720" alt="Maintenance page: drawing of the rower with the state of its parts">
</p>

<p align="center">
  <img src="docs/webserver/web-maintenance-water.png" width="720" alt="Maintenance page of a water rower of another brand, with its own drawing">
</p>

- **Tap a part** in the drawing to see when it is due, and **Done** when you did it. **Change intervals** sets how often,
  or turns a check off.
- **The date is saved** each time you tap **Done**, and listed under the part with the metres on the rower at that moment.
  Tapped by mistake? **Undo** takes it back at once, later **Change** or **Remove** puts it right. **Add a date** is for work done
  before PiRowFlo: fill in the day and the metres.
- **The checks follow your rower:** bolts, seat rollers, strap and rail for all of them, water, chlorine, belt, recoil,
  bungee and monitor batteries for water rowers, fan and chain for air rowers. Set the type under **My rower**, **Edit**.
- **Standard times for water rowers** come from the
  [WaterRower M1 Preventative Maintenance and Troubleshooting Guide (WRM7074)](https://waterrowerservice.com/wp-content/uploads/2026/09/WRM7074-M1-Maintenance-and-Troubleshooting-Guide.pdf).
  Checks that are due every week only show on the Maintenance page. Intervals you changed yourself stay.
- **Water:** note the date of each water change (it goes by date, not by metres), the level and the chlorine tablets.
  Dyed water gets a reminder after 12 months.
- **Lifetime:** everything rowed on this rower. You can add what was rowed before PiRowFlo.
- **More than one rower:** when it is on for two or more, the name at the top left is a drop-down: tap it to see another
  rower. A line below the name tells you when a rower you are not looking at needs care, except for the checks that are due
  every week.

<p align="center">
  <img src="docs/webserver/web-rowers.png" width="720" alt="Maintenance page with two rowers: the list under the rower's name shows what is due on each one">
</p>

When something is due, the Connections page shows a short note.

### System

<p align="center">
  <img src="docs/webserver/web-system.png" width="720" alt="System page: options with the trainer and the rower, information about the Pi, update and shut down">
</p>

- **Night or day** and **Colour** change the look, on this device only.
- **Time** and **Date** set how all pages and the names of downloads write them, on all devices: 18:05 or 6:05 PM, and
  31 Dec 2026 or Dec 31, 2026.
- **Screensaver** sets when the [small screen](#oled-screen) dims and shows the turning rower: after 1, 5, 10 or 30
  minutes, or never.
- **Travel access point** is for a place where the Pi knows no Wi-Fi, such as a hotel gym, and works without the small screen.
  Switch it on and choose a password before you leave. After 2 minutes without a network the Pi makes its own Wi-Fi
  `PiRowFlo`: connect to it and open `http://10.42.0.1`. It has no internet. While nobody is connected, the Pi looks every
  10 minutes whether a Wi-Fi it knows is back, and then goes back to it. [Access point](#oled-screen) on the small screen
  uses the same password. **Show** lets you read it again later.
- **The time without internet:** the Pi has no clock with a battery. Where it has no internet, for example on its own
  Wi-Fi, it takes the time from the phone, tablet or computer that opens the page, so your trainings get the right date.
  This happens by itself, but never while you row. **Time** under About this Pi shows where the time comes from. If the
  small screen shows "Time not set", open the page once before you row.

<p align="center">
  <img src="docs/webserver/web-time.png" width="516" alt="About this Pi on the System page: the time comes from the phone or computer">
</p>

- **Power cut protection** saves the running session every 30 seconds. After a power cut it is in your trainings when the
  Pi starts again.
- **Backup:** **Download backup** saves everything in one ZIP file: trainings, your own trainings, athletes,
  devices, maintenance and settings. Keep it on another device. It holds personal data, so don't share it. **Restore backup** shows what is in
  the file and asks whether to restore everything or only the trainings. It never deletes a training or adds one twice.
- **Full reset to default** deletes all of that, like a new install. It asks again first and offers a backup. Wi-Fi and
  the PiRowFlo version stay.
- **Update PiRowFlo:** see [Updating](#updating).
- **Shut down** switches the Pi off safely. Do this before you unplug it.
- **About this Pi** shows the address, the Bluetooth and ANT+ sticks and the version. **Log** shows what PiRowFlo is
  doing, and **Copy** copies it for a bug report.

<p align="center">
  <img src="docs/webserver/web-travel-access-point.png" width="516" alt="Travel access point on the System page: the switch and the password">
</p>

## FTMS rowers

FTMS (Fitness Machine Service) is the Bluetooth standard for fitness machines. PiRowFlo reads any rower that speaks it,
whatever the brand, and sends its data on to your apps and your watch.

| Rower | Tested |
|---|---|
| SmartRow app with its FTMS rebroadcast | works, see [below](#smartrow-app-and-garmin-watch-at-the-same-time) |
| WaterRower with the Bluetooth ComModule (no USB cable needed) | not confirmed yet |
| Concept2 RowErg (PM5 monitor) | not tested yet, see [Concept2 PM5](#concept2-pm5) |
| Other FTMS rowers | not tested yet |

If you try one, please [tell us how it went](https://github.com/inonoob/pirowflo/issues/new?template=test_report.md).
Does yours not work? [Request your rower](#request-your-rower).

1. **Wake the rower:** switch on its monitor or pull the handle, and turn on Bluetooth if it has a setting for it. Close
   other apps that are connected to the rower.
2. **Save it** (recommended): stop the connection, open [Devices](#devices), press **Scan** and save your rower. PiRowFlo
   then always takes this one, also when another FTMS machine is nearby.
3. **Connect:** on [Connections](#connections) pick **FTMS rower** and where to send the data, and press **Start
   connection**.
4. **Row.** No Ready is needed: the timer starts when the rower's numbers go up.

Good to know:

- Some rowers don't say over Bluetooth that they are FTMS rowers. PiRowFlo also knows many of them by name, for
  example from Sole, Spirit, Xterra and Xebex. These take about 10 seconds longer to find.
- PiRowFlo only reads from the rower. It doesn't change its settings or set it back to 0. Only a rower that stays
  silent after connecting gets a start command.
- The heart rate comes from the rower if it sends one, otherwise from your heart rate strap (Bluetooth or ANT+).
- If the connection is lost, PiRowFlo searches again while your apps stay connected.
- FTMS has no force curve. That needs a SmartRow connected directly, or a [Concept2 PM5](#concept2-pm5).
- A USB Bluetooth dongle is recommended: it talks to the rower while the built-in Bluetooth serves the apps.

## Reed contact upgrade

The Christopeit WP 1500 counts about the same metres for every stroke, soft or hard, and sends no watts over its own Bluetooth. A small
ESP32-C3 on its two sensor cables reads the handle speed instead and gives watts, a pace that follows your effort, stroke length,
and pull and recovery. Other rowers with two reed contacts on the strap reel may work too; only the WP 1500 has been tested, and PiRowFlo
shows every one of them as a WP 1500. Parts, wiring, the list of rowers and firmware are in their own project:
**[Reed contact upgrade for water rowers](https://github.com/inonoob/rower-reed-contact-upgrade)**.

1. Add the WP 1500 on [Devices](#devices), then tap **Add a sensor** and choose the C3 sensor (`WP1500-C3`).
2. Type the **Water level** of the tank there too. PiRowFlo sends it to the sensor at every connection, because the watts depend on it.
3. If the rower has both, tap the one to use on [Connections](#connections). Only that one is connected.

<p align="center">
  <img src="docs/webserver/web-c3-sensor.png" width="720" alt="Connections page: a rower with its own Bluetooth and the C3 sensor, which is chosen">
</p>

<p align="center">
  <img src="docs/webserver/web-water-level.png" width="720" alt="Devices page: the water level of a rower">
</p>

The watts are an estimate: good for comparing your rows on this rower, not with another one. If yours don't compare with the
rower you had before, switch **Count in Progress** off.

## Concept2 PM5

**Experimental: nobody has tried this on a real PM5 yet.** If you have one, please
[tell us how it went](https://github.com/inonoob/pirowflo/issues/new?template=test_report.md), with your firmware number.

Update the PM5 with ErgData first. There are four ways to connect it:

| | PM5 USB | PM5 Bluetooth | ANT+ rower | FTMS rower |
|---|---|---|---|---|
| Force curve and [Trainer](#trainer) | yes | yes | no | no |
| ErgData at the same time | should work | probably not | should work | not known |
| PM3 and PM4 | may work | no | no | no |
| Needed on the Pi | USB cable, square end in the PM5 | Bluetooth | ANT+ USB stick | Bluetooth |
| Your watch over ANT+ | takes the PM5 or PiRowFlo | takes the PM5 or PiRowFlo | takes the PM5 | takes PiRowFlo |

With a cable within reach, **PM5 USB** is the best choice: it shows everything and leaves the PM5's Bluetooth free.

<p align="center">
  <img src="docs/webserver/web-pm5.png" width="720" alt="Connections page with a Concept2 rower on a USB cable: connected and ready to row">
</p>

1. Connect the PM5:
   - **PM5 USB:** plug the cable into the PM5 and the Pi.
   - **PM5 Bluetooth:** wake the PM5 and turn on wireless on its screen. Close ErgData.
   - **ANT+ rower:** plug the ANT+ stick into the Pi and wake the PM5.
2. On [Connections](#connections) pick the same one and press **Start connection**, over ANT+ before you row: the metres
   then count from the moment PiRowFlo hears the PM5.
3. **Row.** No Ready is needed. A new workout on the PM5 starts a new training in PiRowFlo.

<p align="center">
  <img src="docs/webserver/web-pm5-curve.png" width="720" alt="Rowing page with a PM5: the force curve of the last stroke, its work, peak and length">
</p>

Good to know:

- PiRowFlo only reads. It doesn't set workouts on the PM5 or send it back to 0. Over Bluetooth it only asks the PM5 to send
  its numbers more often.
- **The force curve:** the peak, the length and the work of a stroke are the PM5's own numbers. Where in the pull the peak is
  comes close: the PM5 doesn't tell how fast the handle moves during the pull.
- **Intervals:** the metres and the time of the parts are added up, rests don't count.
- **Your watch:** with PM5 USB and PM5 Bluetooth you can switch on ANT+ in PiRowFlo. A PM5 sends ANT+ itself, so a watch can
  then see two rowers: pair it with one of them. With **ANT+ rower** PiRowFlo sends no ANT+.
- **More than one PM5 nearby:** save yours under [Devices](#devices). **Scan** finds it over Bluetooth. Over ANT+, connect
  once and save it while it is connected. SkiErgs and BikeErgs are skipped.

## SmartRow app and Garmin watch at the same time

To keep the SmartRow app *and* record the workout on a Garmin watch or in another app, use the app's FTMS
rebroadcast:

1. Connect the SmartRow sensor to the SmartRow app as usual and turn on its FTMS rebroadcast.
2. On the Connections page, pick **FTMS rower** and **ANT+** (and Bluetooth if you also
   want an app), then press **Start connection**.
3. On the watch, start an indoor rowing activity and pair the ANT+ fitness equipment (the Pi).
4. Start rowing. The Connections page shows the SmartRow app as connected.

If several FTMS rowers are around, save the right one under [Devices](#devices).

## OLED screen

<p align="center">
  <img src="docs/Screen/screensaver.gif" width="528" alt="The screensaver of the small screen: a rower that turns round while someone rows on it">
  <br><sub>The screensaver: a small rower that turns round while it is rowed.</sub>
</p>

With the OLED screen HAT (installed with `--screen`) you can do the same on the Pi itself:

- **KEY1** starts PiRowFlo and, once the rower is connected, says that you are ready to row (see
  [Connections](#connections)). While you row, pressing it twice ends and saves the session.
- **KEY2** stops PiRowFlo and saves the session first.
- **KEY3** and then KEY3 again restarts the Pi; KEY3 and then KEY2 shuts it down.
- **Joystick left/right** switches between Home, Training, Input / Output, Connections and Access point. On Training and
  Input / Output, move up/down to highlight and press to select.
- **Training** sets the next session: the last one again, Just row, a distance, a time, HIIT or a pyramid. Own
  steps are set on the web page; the small screen shows them while you row and can start the last one again. It also
  picks the athlete. In a list, joystick left goes back. The training starts after KEY1 (ready); Home then shows
  what is left of it, or of its current part, and how far you are ahead of or behind your record. The session ends
  and is saved by itself at the end.
- **Home** shows the status and the IP address, and the live data while you row. After a pause of 60 s it
  shows a summary of the workout.
- **Connections** shows the rower, Bluetooth and ANT+ status, like the web page.
- **Access point** (joystick left from Home) lets the Pi make its own Wi-Fi, for a place without a network it knows.
  Press the joystick straight in to turn it on, connect your phone, tablet or laptop to the Wi-Fi `PiRowFlo` with the password on the screen, and
  open `http://10.42.0.1`. This Wi-Fi has no internet; if your phone asks, stay connected. The password stays the same
  next time. Press the joystick again to turn it off. With one Wi-Fi adapter the Pi leaves the network it is on, so it asks for a
  second press; it goes back when you turn the access point off or restart the Pi.
- **The screensaver** starts after 5 minutes without use, or the time set on the [System](#system) page. Below the turning
  rower you see the status, the IP address and the time, one after the other. The first press only wakes the screen. A joystick
  press on Home starts it at once.

<table>
  <tr>
    <td align="center"><img src="docs/Screen/screen-home.png" width="200"><br><sub>Home: ready, input &gt; output, IP address</sub></td>
    <td align="center"><img src="docs/Screen/screen-training.png" width="200"><br><sub>Training: choose what to row</sub></td>
    <td align="center"><img src="docs/Screen/screen-live.png" width="200"><br><sub>Live: pace, strokes per minute, metres, watts, heart rate</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/Screen/screen-record.png" width="200"><br><sub>A set distance, against your record</sub></td>
    <td align="center"><img src="docs/Screen/screen-hiit.png" width="200"><br><sub>HIIT: what is left of the hard part</sub></td>
    <td align="center"><img src="docs/Screen/screen-summary.png" width="200"><br><sub>Summary after the workout</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/Screen/screen-settings.png" width="200"><br><sub>Input / Output page</sub></td>
    <td align="center"><img src="docs/Screen/screen-connections.png" width="200"><br><sub>Connections: rower, BLE, ANT+</sub></td>
    <td align="center"><img src="docs/Screen/screen-access-point.png" width="200"><br><sub>Access point: the Pi's own Wi-Fi</sub></td>
  </tr>
</table>

<details>
<summary>All screen states</summary>

<img src="docs/Screen/screen-all-states.png" width="800">

</details>

## Updating

Press **Update PiRowFlo** on the System page. The Pi fetches the new version, installs it and reboots. Your trainings and
settings stay. The page shows every step, comes back by itself after the restart and then says that PiRowFlo is updated.

<p align="center">
  <img src="docs/webserver/web-update.png" width="720" alt="System page during an update: five steps, the second one is running">
</p>

If the update stops, the page says why, for example without internet or when the PiRowFlo folder was changed by hand. Your
installation then stays as it is. If it says that the Pi asks for a password, install once by hand; after that the button
works:

    cd ~/pirowflo && sudo ./install.sh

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

**Something does not connect.** Look at the Connections page and the Log (System page) first: they show
whether the rower is found, which device is connected over Bluetooth and whether ANT+ is broadcasting.

**Apps connect but get no data (S4 input).**
- Listen for the reset beep of the S4 when PiRowFlo starts. No beep means the USB connection is not working:
  unplug and plug the cable in again.
- Try another USB cable; cheap ones break from plugging in and out.

**Permission errors on `venv` or `src/pirowflo.log`.** Files were created by root, from an older installer.
Fix with `sudo chown -R $USER:$USER ~/pirowflo`, or run `sudo ./install.sh` again.

Still stuck? [Open an issue](https://github.com/inonoob/pirowflo/issues/new/choose) with the log from the System page.
Settings for special cases, such as choosing the Bluetooth radio, are in [docs/Develop.MD](docs/Develop.MD#settings).

## Credits

Big thanks to **[Davidver1](https://github.com/Davidver1)**, whose pull requests inspired the restart of PiRowFlo: the FTMS
input ([#93](https://github.com/inonoob/pirowflo/pull/93)), Debian 13
([#88](https://github.com/inonoob/pirowflo/pull/88)) and many fixes for the S4, SmartRow, Bluetooth and ANT+
([#89](https://github.com/inonoob/pirowflo/pull/89), [#90](https://github.com/inonoob/pirowflo/pull/90),
[#91](https://github.com/inonoob/pirowflo/pull/91), [#92](https://github.com/inonoob/pirowflo/pull/92),
[#94](https://github.com/inonoob/pirowflo/pull/94)).

### Ideas and sources

The [trainer](#trainer) is inspired by the projects [SmartRowBridge](https://github.com/madooroy/SmartRowBridge) and
[Oarlink](https://github.com/oarlink/oarlink). A big thank you to both!

A big thank you also to the sources of its tips:

- [Concept2](https://www.concept2.com/training/improve-your-rowing-technique)
- [British Rowing](https://www.britishrowing.org/indoor-rowing/go-row-indoor/how-to-indoor-row/british-rowing-technique/)
- [RowIQ](https://rowiqapp.com/blog/how-to-analyze-your-concept2-force-curve)
- [BOXROX](https://www.boxrox.com/?p=160840)
- [Hydrow](https://hydrow.com/blog/legs-only-drill/)
- [Biomex](https://biomex.studio/rowing/)
- [Kleshnev](https://ojs.ub.uni-konstanz.de/cpa/article/view/853/779)
- [Cerne](https://pubmed.ncbi.nlm.nih.gov/23756001/)

### Based on

Parts of the code are based on these projects, rewritten for PiRowFlo:

- [bfritscher/waterrower](https://github.com/bfritscher/waterrower): reading the WaterRower data over USB
- [PunchThrough/espresso-ble](https://github.com/PunchThrough/espresso-ble): BLE GATT server and advertiser, based on the BlueZ example
- [WouterJD/FortiusANT](https://github.com/WouterJD/FortiusANT): ANT+
- [techdiem/RasPi-OLED-Menu](https://github.com/techdiem/RasPi-OLED-Menu): the screen
- [Lucide](https://lucide.dev): the icons of the web page (ISC licence, `src/adapters/web/static/LICENSE-icons.txt`)

