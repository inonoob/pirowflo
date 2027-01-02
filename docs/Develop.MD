# For developers

How to install and use PiRowFlo is in the [README](../README.MD). This file is about running it by hand, its settings and
the code.

- [How it works](#how-it-works)
- [Running and debugging](#running-and-debugging)
- [Settings](#settings)
- [How a session starts and ends](#how-a-session-starts-and-ends)
- [Notes on the code](#notes-on-the-code)

## How it works

```mermaid
flowchart LR
    S4["WaterRower S4 monitor"] -- USB --> Pi
    CM["WaterRower ComModule"] -- "BLE (FTMS)" --> Pi
    SR["SmartRow pulley"] -- BLE --> Pi
    FTMS["Any other FTMS rower"] -- "BLE (FTMS)" --> Pi
    SRA["SmartRow pulley"] -- SmartRow --> APP["SmartRow app<br/>FTMS rebroadcast"] -- "BLE (FTMS)" --> Pi
    PM5["ANT+ rower,<br/>e.g. Concept2 PM5"] -- "ANT+ (FE)" --> Pi
    C2["Concept2 PM5"] -- "USB (CSAFE) or its own BLE service" --> Pi
    Pi["Raspberry Pi<br/>running PiRowFlo"] -- BLE --> Apps["Apps<br/>Kinomap, CityRow Go,<br/>Coxswain, Holofit, ..."]
    Pi -- ANT+ --> Watch["Garmin watch"]
```

You only need the following for debugging or development. Log in to the Pi over SSH (`ssh <user>@<hostname>.local`).

## Running and debugging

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
    venv/bin/python3 src/waterrowerthreads.py -i {s4,sr,ftms,fec,pmusb,pmble} [-b] [-a]

| Option | Meaning |
|---|---|
| `-i s4` / `-i sr` / `-i ftms` / `-i fec` / `-i pmusb` / `-i pmble` | input: S4 monitor over USB, SmartRow pulley, FTMS rower over Bluetooth, a rower over ANT+, or a Concept2 PM5 over USB or over its own Bluetooth |
| `-b` | send the data over BLE |
| `-a` | send the data over ANT+ (not with `-i fec`: that rower sends ANT+ itself) |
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


**Tests.** `python3 -m pytest src/testing/test_*.py`

## Settings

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
| `PIROWFLO_ANT_ROWER_DEVICE` | first ANT+ rower heard | ANT+ device number of the rower to listen to (`-i fec`) |
| `PIROWFLO_PM5_DEVICE` | first PM5 found | Bluetooth address or name of the PM5 to use (`-i pmble`) |
| `PIROWFLO_ANT_HRM_DEVICE` | `0` (first strap found) | device number of the ANT+ heart rate strap to use |

Without a USB dongle, the built-in radio does both the BLE output and the rower connection.
With two USB dongles, they do the BLE output and the rower connection and the built-in radio is left free
(it shares its antenna with the Wi-Fi). "First" and "second" go by USB port, so they stay the same when the
hci numbers change after a reboot.

Other settings:

- **Heart rate:** with FTMS input it comes from the rower (or its Heart Rate service), otherwise from an ANT+ strap.
- **ANT+ rower:** `src/adapters/ant/antrower.py` listens to pages 16, 18, 22 and 80 of the ANT+ FE profile. The totals are
  rolling bytes, so they count from the first message. Written from the profile, not tested on a real rower yet.
- **Concept2 PM5:** `src/adapters/pm5`. `csafe.py` has the USB frames, `usbrower.py` asks the monitor about ten times a second,
  `blerower.py` listens to its own Bluetooth service, and `monitor.py` makes PiRowFlo's values of both. `install.sh` adds a
  udev rule for USB vendor 17a4. The force curve comes as points in time and is spread evenly over the length of the pull.
  Written from Concept2's documents, not tested on a real PM5 yet.
- **Known rowers:** `src/adapters/known_rowers.json` lists the rowers with their Bluetooth names, ways to connect and what they
  send. The Devices page shows it for a rower that a scan finds. To add one, add an entry there; the file explains its fields. Its `drawing`
  names the picture: a line drawing in `web/static/app.js` (`PARTS` and a function), without brand names.
- **Finding an FTMS rower:** by the FTMS service in its advertisement. If none is found in 10 seconds, also by the
  names in `src/adapters/known_rowers.json`, for rowers that leave the service out. A rower that is still not found
  can be set by its MAC address with `PIROWFLO_FTMS_DEVICE`.
- **Rowers named `EW-ST-...`** (Christopeit WP 1500, experimental) have no FTMS. `src/adapters/ftms/sportstech.py` asks
  them in their own protocol, taken from qdomyos-zwift, and turns the answers into Rower Data. The WP 1500 counts
  7 m for every stroke, however hard it is, and sends no power and no heart rate. The raw answers go to `rower-raw.csv` (web page: System, Log, "Rower data").
- **The C3 sensor** (`WP1500-C3`, [own project](https://github.com/inonoob/rower-reed-contact-upgrade)) is an ESP32-C3 on the two sensor cables of a WP 1500. It is an FTMS rower with power and a
  pace that follow the effort; `src/adapters/ftms/c3sensor.py` reads what it sends besides, after every stroke: pull, recovery, length, work.
  With both on a rower, the one chosen on the Connections page is used (at first the one added last): `picked` in `src/adapters/maintenance.py`.
  The water level that is set for the rower on the Devices page is sent to the sensor at every connection, as its watts depend on it.
- **FTMS connection:** normally nothing is written to the rower. Only if it sends no data for 5 seconds after
  connecting, it gets the standard FTMS start command once. If the connection is lost, PiRowFlo searches again
  while the apps stay connected.
- **Reset by an app:** without a session it resets the S4 or the SmartRow. During a session (from 100 m on) only the
  numbers for the apps go back to 0 (`src/adapters/ble/apptotals.py`); the training, the watch and the pages go on.
- **SmartRow connection:** if it comes back at 0 during a session, the metres from before are added. If it is
  connected but sends no data, PiRowFlo asks again after 5 seconds and connects again after 15.
- **iOS connection parameters:** `services/update-bt-cfg.sh` sets them on the BLE output radio. For another
  radio, pass it as first argument in `ExecStart` of `/etc/systemd/system/update-bt-cfg.service` (e.g.
  `.../update-bt-cfg.sh hci1`) and run `sudo systemctl daemon-reload`.
- **More log output:** in `src/logging.conf`, set `level=DEBUG` under `[handler_consoleHandler]`.

## How a session starts and ends

- ANT+ follows the FE state machine of the ANT+ Fitness Equipment profile (Rev 5.0, section 6.1). The
  state is sent in every General FE Data and Rower Data page:

  | FE state | When PiRowFlo sends it |
  |---|---|
  | READY (2) | PiRowFlo runs, no stroke yet |
  | IN_USE (3) | from the first stroke; again on the next stroke after a saved session |
  | FINISHED (4) | after Stop session, the end of a set training, 5 min without rowing, a monitor reset, or Stop connection (2 s before the signal goes) |

  The profile (section 6.3) says a watch *should* start its timer on IN_USE and stop it on FINISHED. It
  is a recommendation, and nothing in it saves an activity.
- Tested December 2026 with a Garmin Forerunner 970 (Row Indoor activity): the watch ignores these FE
  states. It neither starts nor pauses its timer; start, stop and save the activity on the watch
  yourself. How apps react to the FTMS status depends on the app.
- For your own button (GPIO, Bluetooth remote): `supervisorctl signal USR1 <program>` on the Pi, or a
  POST with a JSON body to `/api/end-workout` of the web server, saves the session the same way
  (see `src/adapters/workout.py`).

## Notes on the code

Older notes from the first versions.

### Hardware

It only works with a linux system which uses the Bluez Official Linux Bluetooth protocol stack. Therefore, a raspberry 
pi is perfect for this project. 

### Software

for gatt server : 

https://github.com/oscaracena/pygattlib#python-pip

When using deque. If the thread agruments are only 1 arguement then the deque is not working and will automaticily see 
the stored value. In this case the dict for ant. If I had more arguemnet then it is not changed and stays as a deque object
and there for the pop() methode can be called. That's so odd ?
The solution is within the arg=[variable]

[link](https://stackoverflow.com/questions/49120190/passing-arguments-to-threading-thread)

This error appears if you pass in the args paramter on the variable. If it is a list it will be process a list of args and 
not as list it self.  

    t3 = threading.Thread(target=ANTService, args=(ant_q))

    Traceback (most recent call last):
      File "/usr/lib/python3.7/threading.py", line 917, in _bootstrap_inner
        self.run()
      File "/usr/lib/python3.7/threading.py", line 865, in run
        self._target(*self._args, **self._kwargs)
    TypeError: ANTService() takes 1 positional argument but 2 were given

to fix that you have to put parenthese to make threading understand it is not a list of argument to pars but the list
is the arguement ! 

    t3 = threading.Thread(target=ANTService, args=(ant_q))


When you install a fresh Raspbian on a raspberry pi and want to use the script you first must add the user pi to the
group bluetooth. Or your will have an error acces denied. 

Tip: if you see on the nFR app when try to read or write and it say 0x03 no write to write then
you have error in you python code !!!

DO NOT UPDATE after bluez 5.50 because then you will have 2 Device Information 0x180A and Coxswain will check the first
won't see the Software revision string and won't perform the reset! If you do you will see 2 Device Information with 
the first havoing PnP up thing "device information pnp device" !!!

In order to get this working: [link](https://git.kernel.org/pub/scm/bluetooth/bluez.git/commit/?id=d5e07945c4aa36a83addc3c269f55c720c28afdb)

remove the code part from the source and compile the source. By doing this you repair the issue. As it is not documented how to remove it 
via the main.conf file in etc. 

for the exchange between the threads, I choose to use the deque in order to pass the value dict from the waterrower listern to the ble module 
for the reset I used the queue module. I might switch to have a uniq system [link](https://stackoverflow.com/questions/29949697/multithreading-overwrite-old-value-in-queue)

### the script itself

The project consists of 3 python scripts and 1 custom library 

- WaterrowerThreads.py
- WaterrowerInterface.py
- WaterrowerBle.py with the library ble.py

#### WaterrowerThread 

This is the main script which is called. It starts 2 threads which are the WaterrowerInterface and WaterrowerBle
In order to pass the "reset command" and also the "waterrower S4 values", the library queue and deque. 
 - The "reset" command coming from the WaterrowerBle thread is store in the queue. 
 - The waterrower dictionary with the values coming from the WaterrowerInterface uses the deque module
 in order to only use the newest value. 
 
#### WaterrowerInterface

TODO: might wanna thing about using the callback function as is would be helpfull to only react on callback and not
create concurent thread which could conflict by race condition problems 

Implemented. SO now A logger.py file is available 

This script when start does the following: 

- Start the main thread 
- init the class Rower 
    - the init class Rower will start 3 daemon threads "start_requesting", "start_capturing", "event_BLE". Those 
    threads will run even no connection is available to the waterrower. They will just idle as long as 
    the main thread is running. 
- next the connection to the Waterrower is established, the script looks automatically for
"/dev/ttyACM0". If not fount the script will retry until a connection is found 
- Request a reset of the rower in order to have a clean start and have the waterrower ready 
- Start the while True loop. 
- check every 0.1 seconds if a reset request have been made via bluetooth by checking the queue.
also populate the deque variable with the latest value from the waterrower. This will then be used
by the WaterrowerBle script to send it over bluetooth Low Energy. 

If Reset send 
- Set reset to True  
- Set all values to 0 
If reset True 

If Reset send paddle still turning 
- Set reset to true 

##### bug coxswain 

Reminder to my self

Might wanna set the instantaneous pace to 65535 (0xff 0xff) if the Waterrower is at standstill. This is due to the fact
that the Com module sends 0xff 0xff as it stands still. In coxswain the speed is calc as follows: 

    if (fields.flag(3)) {
		setSpeed(500 * 100 / fields.get(Fields.UINT16)); // instantaneous pace
						
If instantaneous pace is 0 this results in the equation being divided by 0 which brakes the code. This results in the
code part to check reset has been performed not to be executed and then not working properly. 
Solution : 

either set during standstill the instantaneous pace to 65535 (0xff 0xff) or Coxswain fixes the code in order to be 
more robust against dividing by 0: 

    if (fields.flag(3)) {
        if (fields.get(Fields.UINT16 == 0 || (fields.get(Fields.UINT16 == 65536){ // check if instantaneous pace is zero or 65536 to avoid to divid by 0
            setSpeed(0);
        }else{
            setSpeed(500 * 100 / fields.get(Fields.UINT16)); // instantaneous pace
        }
    }

#### WaterrowerBle

##### Setting up BLE part 

### BLE  
So I started looking for projects on github and found the MostTornBrain repo "Waterrower" [link](https://github.com/MostTornBrain/Waterrower)
But he had implemented as indoor-bike in order to use it with Zwift. He used the BLE gatt server and Advertiser from 
the bluez ble example. But I needed the BLE profile for rowing. 
So I digged into the not very well documented BLE documentation which is high level and on some points theroatical and 
not very partical. (Check for Developer section for more details)




This script has 2 main function: 

- create the GATT server with the FTMP (Fitness Maschine Profile) in this case the rowing one
- create the Advertiser for the GATT server 

This script is based of the BLE expresso machine example from punchthrough: 
[Link to repo](https://github.com/PunchThrough/espresso-ble), [Link to blog](https://punchthrough.com/

Every GATT server has the following: 

- APP
    - Service_0 
        - Characteristic_0
            - Description_0 
        - Characteristic_1
        - Characteristic_2
    - Service_1
        - Characteristic_0 
        - Characteristic_1
            - Description_1
        - Characteristic_2
    - ....
    
Then once a Gatt server build you advertise the service available 
- Advertiser: 
    - App
        - Service_0
        - Service_1 
        - ....

In order to make it work we are going to talk from the python script via dbus with bluez which is the Linux Bluetooth protocol stack
I won't go to much into the details of DBUS. But is like a network between programs which expose api in order 
talk to the different programs. For more details check this DBUS tutorial: [Link](https://dbus.freedesktop.org/doc/dbus-tutorial.html)
Bluez gives in the source code file an example of a gatt and advertiser in python. 

In order to customise it for our needs, we need to create customized classes which bases on the main gatt
and advertiser classes. 

Before me define our customized classes we need to check the bluetooth specification. We wanna build a 
Fitness equipment service. So let's check what UUID is available and also how is the behavior defined.
[Link](https://www.bluetooth.com/specifications/gatt/). The needed documents are FTMP for profile
and FTMS for service. 

From the available information the following service are available (FTMP pdf): 

|Service | Fitness Machine | uuid | 
| :--- | :---| :---|
|Fitness Machine Service | Mandatory | 1826
| User Data Service| Optional | ----
| Device Information Service | Optional | 180A

So as I only need Fitness Machine Service and Device Information Service, I quick check the available 
characteristic for each of those service. Check the FTMS pdf and also get the Bluetooth UUID overview (PDF): [Link](https://specificationrefs.bluetooth.com/assigned-values/16-bit%20UUID%20Numbers%20Document.pdf)
to know which UUID is used for which Service and Characteristic. 

Start to create the custom classes for those service based on the main service class. e.g 

    class FTMservice(Service):
    FITNESS_MACHINE_UUID = '1826'

    def __init__(self, bus, index):
        Service.__init__(self, bus, index, self.FITNESS_MACHINE_UUID, True)
        ==> characteristic_0 of service FTMservice
        ==> characteristic_1 of service FTMservice
        ...

At that point I had 2 service create which are "Device Information" and "Fitness Machine Service". But those
services are still empty and don't have any characteristics defined, yet. For each of service a full load of
characteristics exists. In order to know which one is needed and also available, it is necessary to check
the FTMS again. As here every Characteristics of each service is defined. 

For this project only 4 Characteristics are needed. 

 - FTMservice
    - Fitness Machine Feature (2acc): Use to define the machine abilities which is read by the client
    - Rowing Data (2ad1): the rowing profile and the corresponding data which is notified to the client without feedback
    - Fitness Machine Control Point (2ad9): is used to get control over the Rower and to initate a reset by writing
    to the server with a feedback from the server if it worked.
- Device Information
    - Software version string (2a29): this can be read by the client 
    
to define a custom charateristic, a class with needed information is created and sub-classed from the main
charaterisitc class: 

    class ManufacturerNameString(Characteristic):
    MANUFACTURER_NAME_STRING_UUID = '2a29'

    def __init__(self, bus, index, service):
        Characteristic.__init__(
            self, bus, index,
            self.MANUFACTURER_NAME_STRING_UUID,
            ['read'],
            service)
        self.notifying = False
        self.ManuName = bytes('WaterRower', 'utf-8')
        self.value = dbus.Array(self.ManuName) 
    
This Service and corresponding charateristics are used for the project as the consumer of the information
in this case the Coxswain android app don't need more information. 

Once all the Service and Charateristics have been defined. It is time to add those services to the advertiser
    
    class FTMPAdvertisement(Advertisement):
    def __init__(self, bus, index):
        Advertisement.__init__(self, bus, index, "peripheral")
        self.add_manufacturer_data(
            0xFFFF, [0x77, 0x72],   # [W, R] for WaterRower but it is not official from Bluetooth
        )
        self.add_service_uuid(DeviceInformation.DEVICE_INFORMATION_UUID)
        self.add_service_uuid(FTMservice.FITNESS_MACHINE_UUID)

        self.add_local_name("XXXXXX") #  The name which the Advertiser should display the GATT server
        self.include_tx_power = True # if the transmission power should be sent (dB)



Fitness Machine Control Point

The response is made by replying with the following byte code (table 4.24)

0x80 reponse code field 
the seco

FMCP = Fitness Machine control point

|Service | Fitness Machine | uuid | 
| :--- | :---| :---|
| 0x80 Responce Code OP code FMCP| 0x00 (request control)| 0x01 (Success)
| 0x80 Responce Code OP code FMCP| 0x01 (request reset) | 0x01 (Succes)


##### Feeding the Characteristics with information

##### main function

The main script:
- Bus is initialised
- Advertiser class is initialised 
- App with Services are initialised
- init the main loop
- Start to register the Advertiser and start broadcasting 
- start the app with the services 
- GLib mainloop is started

### ANT+ 

Before adding anythin we have to add the ant+ dongle as ttyUSB0 module. In order to do that we must call the FTDI driver.
First check lsusb for vendorid and productid

    pi@raspberrypi:/dev $ lsusb
    Bus 001 Device 002: ID 0fcf:1008 Dynastream Innovations, Inc. ANTUSB2 Stick

We do this by creating a udev rule in /etc/udev/rules.d/99-ftdi.rules 

    ACTION=="add", ATTRS{idVendor}=="0fcf", ATTRS{idProduct}=="1008", RUN+="/sbin/modprobe ftdi_sio" RUN+="/bin/sh -c 'echo 0fcf 1008 > /sys/bus/usb-serial/drivers/ftdi_sio/new_id'"



in order to make the Ant+ stick work under linux without root rights create a file in /etc/udev/rules.d/99-garmin.rules and add the following
this will ensure that the pyusb has acces to the ant+ stick as non-root. Also check if the $USER is part of the "dialout" group
Check in "/dev/" if the stick ist ttyUSB0 or ttyAMA0 which is on the raspberry pi zero

    SUBSYSTEM=="usb", ATTR{idVendor}=="0fcf", ATTR{idProduct}=="1008", MODE="666"


## Resources: 

### Converter e.g dec to hex 

Convert dec to hex and so on[link](https://www.binaryhexconverter.com/decimal-to-hex-converter)

### Waterrower Serial 

interface to Waterrower serial [link](https://github.com/bfritscher/waterrower/blob/master/waterrower/interface.py)

Water Rower S4 S5 USB Protocol Iss 1 04.pdf is the document specifying the USB specification.   

Waterrower interface [link](https://github.com/bfritscher/waterrower)


### DBUS

Dbus Tutorial: [Link](https://dbus.freedesktop.org/doc/dbus-tutorial.html)

Python dbus Tutorial: [Link](https://dbus.freedesktop.org/doc/dbus-python/tutorial.html)

Python dbus types: [Link](https://dbus.freedesktop.org/doc/dbus-python/tutorial.html#basic-types)

### BLE

BLE uart server [link](https://scribles.net/creating-ble-gatt-server-uart-service-on-raspberry-pi/)

BLE waterrower cycling profile: [link to waterrower BLE cycling](https://github.com/MostTornBrain/Waterrower)

BLE erg cycling with rs232 + ble [link](https://github.com/weinzmi/ergoFACE)

use rs232.py as loop with global available variable + thrading ble and rs232 + ant+ 

BLE example [link](https://scribles.net/creating-ibeacon-using-bluez-example-code-on-raspberry-pi/#Step01)

BLE expresso machine example from punchthrough: 
[Link to repo](https://github.com/PunchThrough/espresso-ble), [Link to blog](https://punchthrough.com/creating-a-ble-peripheral-with-bluez/)

Bluez API overview: [link to Bluez gatt-api](https://git.kernel.org/pub/scm/bluetooth/bluez.git/tree/doc/gatt-api.txt), [Link](https://git.kernel.org/pub/scm/bluetooth/bluez.git/tree/doc)

BLE Server exposing Treadmill Data Characteristics and Control Points. This is written for an Arduino ESP-32.: [Link](https://github.com/changer65535/hangermill)

BLE Gatt description: [link](http://software-dl.ti.com/lprf/sdg-latest/html/ble-stack-3.x/gatt.html)

BLE Gatt server example: [link](https://scribles.net/running-ble-gatt-server-example-on-raspbian-stretch/)

Bluetooth format types: [Link](https://www.bluetooth.com/specifications/assigned-numbers/format-types/)

Bluetooth UUID overview (PDF): [Link](https://specificationrefs.bluetooth.com/assigned-values/16-bit%20UUID%20Numbers%20Document.pdf)

Bluetooth GATT specifications: [Link](https://www.bluetooth.com/specifications/gatt/)

Android app nRF Connect for Mobile: [Link](https://play.google.com/store/apps/details?id=no.nordicsemi.android.mcp&hl=en_US&gl=US)

BLE gatt server micropython [link](https://github.com/micropython/micropython/blob/master/examples/bluetooth/ble_advertising.py)

Gatt clietn python [link](https://github.com/oscaracena/pygattlib#python-pip)

### ANT+ 

common pages D00001198 

Most up to date ant+ lib [link](https://github.com/mch/python-ant)

Track heart rate Ant+ and Raspberry pi: [Link](https://johannesbader.ch/blog/track-your-heartrate-on-raspberry-pi-with-ant/)

ANT+ Virtual Power Meter: [Link](https://github.com/dhague/vpower)

Kettler Ant+ Support: [Link](https://github.com/joekearney/kettler-to-ant)

GoldenCheetah [link](https://github.com/GoldenCheetah/GoldenCheetah/blob/master/src/ANT/ANTMessage.cpp)

hacking ant [link](https://hackingantblog.wordpress.com/)

udev rules for ant+ stick [link](https://unix.stackexchange.com/questions/81754/how-to-match-a-ttyusbx-device-to-a-usb-serial-device))
udev rules for ant+ stick so it can be viewed as ttyUSB0 [link](https://unix.stackexchange.com/questions/67936/attaching-usb-serial-device-with-custom-pid-to-ttyusb0-on-embedded)
udev rules for more serial stuff [link](https://medium.com/@inegm/persistent-names-for-usb-serial-devices-in-linux-dev-ttyusbx-dev-custom-name-fd49b5db9af1)

### bash 

[link](https://ryanstutorials.net/bash-scripting-tutorial/bash-if-statements.php)
