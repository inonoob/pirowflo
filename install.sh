#!/bin/bash
# https://stackoverflow.com/questions/9449417/how-do-i-assign-the-output-of-a-command-into-an-array

echo " "
echo " "
echo " "
echo " "
echo "  PiRowFlo for Waterrower"
echo "                                                             +-+"
echo "                                           XX+-----------------+"
echo "              +-------+                 XXXX    |----|       | |"
echo "               +-----+                XXX +----------------+ | |"
echo "               |     |             XXX    |XXXXXXXXXXXXXXXX| | |"
echo "+--------------X-----X----------+XXX+------------------------+-+"
echo "|                                                              |"
echo "+--------------------------------------------------------------+"
echo " "
echo " This script will install all the needed packages and modules "
echo " to make the Waterrower Ant and BLE Raspbery Pi Module working"
echo " "

set -e  # Exit the script if any command fails

# Run with or without sudo: everything in the repo (venv, logs, settings) belongs to the
# normal user, and pirowflo, the screen and supervisor jobs run as that user, not as root.
CURRENT_USER="${SUDO_USER:-$(whoami)}"
if [ "$CURRENT_USER" = root ]; then
    echo "Run install.sh as your normal user (or with sudo from it), not as root."
    exit 1
fi
as_user() { if [ "$(id -u)" = 0 ]; then sudo -u "$CURRENT_USER" "$@"; else "$@"; fi; }
export repo_dir=$(cd $(dirname $0) > /dev/null 2>&1; pwd -P)
cd "$repo_dir"

# Optional OLED screen HAT (SH1106 display, 3 buttons and a joystick):
#   --screen     install and enable the screen service
#   --no-screen  disable it
# Without either, a new installation leaves the screen off and an update keeps it as it was.
screen_mode=keep
for arg in "$@"; do
    case "$arg" in
        --screen) screen_mode=on ;;
        --no-screen) screen_mode=off ;;
        *) echo "Unknown option: $arg (use --screen or --no-screen)"; exit 1 ;;
    esac
done
if [ "$screen_mode" = keep ]; then
    if systemctl is-enabled --quiet screen 2>/dev/null; then
        screen_mode=on
    else
        screen_mode=off
    fi
fi

echo " "
echo "-------------------------------------------------------------"
echo "updates the list of latest updates available for the packages"
echo "-------------------------------------------------------------"
echo " "
sudo apt-get update

echo " "
echo "----------------------------------------------"
echo "install needed packages for python          "
echo "----------------------------------------------"
echo " "

sudo apt-get install -y \
    python3 \
    python3-gi \
    python3-gi-cairo \
    gir1.2-gtk-3.0 \
    python3-pip \
    python3-venv \
    python3-dev \
    build-essential \
    pkg-config \
    libdbus-1-dev \
    libglib2.0-dev \
    libgirepository1.0-dev \
    libcairo2-dev \
    zlib1g-dev \
    libfreetype-dev \
    liblcms2-dev \
    libopenjp2-7 \
    libtiff6 \
    rfkill \
    dnsmasq-base \
    iw \
    net-tools \
    swig \
    liblgpio-dev

echo " "
echo "----------------------------------------------"
echo "set up virtual environment        "
echo "----------------------------------------------"
echo " "

# a venv made earlier by root (old "sudo ./install.sh") cannot be used by the normal user
if [ -d venv ] && [ "$(stat -c %U venv)" != "$CURRENT_USER" ]; then
    sudo chown -R "$CURRENT_USER:$CURRENT_USER" venv
fi
[ -x venv/bin/pip ] || { rm -rf venv; as_user python3 -m venv venv; }

echo " "
echo "----------------------------------------------"
echo "install needed python3 modules for the project        "
echo "----------------------------------------------"
echo " "

as_user venv/bin/pip install --upgrade pip
# rpi-lgpio replaces RPi.GPIO (same "RPi.GPIO" module name); remove the old one when updating
as_user venv/bin/pip uninstall -y RPi.GPIO > /dev/null 2>&1 || true
as_user venv/bin/pip install -r requirements.txt

echo " "
echo "-------------------------------------------------------"
echo "check for Ant+ dongle in order to set udev rules       "
echo "Load the Ant+ dongle with FTDI driver                  "
echo "and ensure that the user pi has access to              "
echo "-------------------------------------------------------"
echo " "

# https://unix.stackexchange.com/questions/67936/attaching-usb-serial-device-with-custom-pid-to-ttyusb0-on-embedded

IFS=$'\n'
arrayusb=($(lsusb | cut -d " " -f 6 | cut -d ":" -f 2))

for i in "${arrayusb[@]}"
do
  if [ $i == 1008 ]|| [ $i == 1009 ] || [ $i == 1004 ]; then
    echo "Ant dongle found"
    # sudo tee: a plain ">" fails (and stops the script) when not run as root
    echo 'ACTION=="add", ATTRS{idVendor}=="0fcf", ATTRS{idProduct}=="'$i'", RUN+="/sbin/modprobe ftdi_sio" RUN+="/bin/sh -c '"'echo 0fcf $i > /sys/bus/usb-serial/drivers/ftdi_sio/new_id'\""'' | sudo tee /etc/udev/rules.d/99-garmin.rules > /dev/null
    echo 'SUBSYSTEM=="usb", ATTR{idVendor}=="0fcf", ATTR{idProduct}=="'$i'", MODE="666"' | sudo tee -a /etc/udev/rules.d/99-garmin.rules > /dev/null
    echo "udev rule written to /etc/udev/rules.d/99-garmin.rules"
    break
  else
    echo "No Ant stick found !"
  fi

done
unset IFS

echo "----------------------------------------------"
echo " Add current user to bluetooth and dialout groups"
echo " (pirowflo should be run by this user) "
echo "----------------------------------------------"

sudo usermod -a -G bluetooth "$CURRENT_USER"
# new Bluetooth dongles can come up rfkill soft-blocked; let the bluetooth group lift that
# (PiRowFlo runs "rfkill unblock" before it uses a radio)
echo 'KERNEL=="rfkill", GROUP="bluetooth", MODE="0664"' | sudo tee /etc/udev/rules.d/99-pirowflo-rfkill.rules > /dev/null
# a Concept2 monitor on a USB cable (input "PM5 USB cable")
echo 'SUBSYSTEM=="usb", ATTR{idVendor}=="17a4", MODE="0666"' | sudo tee /etc/udev/rules.d/99-pirowflo-pm5.rules > /dev/null
sudo udevadm control --reload-rules && sudo udevadm trigger --subsystem-match=misc --sysname-match=rfkill || true
sudo udevadm trigger --subsystem-match=usb --attr-match=idVendor=17a4 || true
sudo usermod -a -G dialout "$CURRENT_USER"

echo " "
echo "-----------------------------------------------"
echo " Change bluetooth name of the pi to PiRowFlo"
echo "-----------------------------------------------"
echo " "

# Set the name instead of appending it, so running install.sh again (e.g. from the updater)
# does not add a line each time.
if grep -q "^PRETTY_HOSTNAME=" /etc/machine-info 2>/dev/null; then
  sudo sed -i 's/^PRETTY_HOSTNAME=.*/PRETTY_HOSTNAME=PiRowFlo/' /etc/machine-info
else
  echo "PRETTY_HOSTNAME=PiRowFlo" | sudo tee -a /etc/machine-info > /dev/null
fi
#echo "PRETTY_HOSTNAME=S4 Comms PI" | sudo tee -a /etc/machine-info > /dev/null




echo " "
echo "------------------------------------------------------"
echo " configuring supervisor (advanced page on port 9001, from the Pi itself only) "
echo "------------------------------------------------------"
echo " "

# generate supervisord.conf from supervisord.conf.orig with updated paths
#
export python3_path=$repo_dir/venv/bin/python3
export supervisord_path=$repo_dir/venv/bin/supervisord
export supervisorctl_path=$repo_dir/venv/bin/supervisorctl

cp services/supervisord.conf.orig services/supervisord.conf
sed -i 's@#PYTHON3#@'"$python3_path"'@g' services/supervisord.conf
sed -i 's@#REPO_DIR#@'"$repo_dir"'@g' services/supervisord.conf
sed -i 's@#USER#@'"$CURRENT_USER"'@g' services/supervisord.conf

# configure a systemd service to start supervisord automatically at boot
#
cp services/supervisord.service services/supervisord.service.tmp
sed -i 's@#REPO_DIR#@'"$repo_dir"'@g' services/supervisord.service.tmp
sed -i 's@#SUPERVISORD_PATH#@'"$supervisord_path"'@g' services/supervisord.service.tmp
sed -i 's@#SUPERVISORCTL_PATH#@'"$supervisorctl_path"'@g' services/supervisord.service.tmp
sudo mv services/supervisord.service.tmp /etc/systemd/system/supervisord.service
sudo chown root:root /etc/systemd/system/supervisord.service
sudo chmod 644 /etc/systemd/system/supervisord.service
sudo systemctl enable supervisord
sudo rm -f /tmp/pirowflo*
sudo rm -f /tmp/supervisord.log

echo " "
echo "------------------------------------------------------------"
echo " Update bluetooth settings according to Apple specifications"
echo "------------------------------------------------------------"
echo " "
# Bluetooth is soft-blocked by default on a fresh Raspberry Pi OS (trixie).
# systemd-rfkill keeps this state across reboots.
sudo rfkill unblock bluetooth

# update bluetooth configuration and start supervisord from rc.local
#
cp services/update-bt-cfg.service services/update-bt-cfg.service.tmp
sed -i 's@#REPO_DIR#@'"$repo_dir"'@g' services/update-bt-cfg.service.tmp
sudo mv services/update-bt-cfg.service.tmp /etc/systemd/system/update-bt-cfg.service
sudo chown root:root /etc/systemd/system/update-bt-cfg.service
sudo chmod 644 /etc/systemd/system/update-bt-cfg.service
sudo systemctl enable update-bt-cfg


echo " "
echo "------------------------------------------------------------"
echo " setup the PiRowFlo web interface (port 80)                 "
echo "------------------------------------------------------------"
echo " "

cp services/web.service services/web.service.tmp
sed -i 's@#PYTHON3#@'"$python3_path"'@g' services/web.service.tmp
sed -i 's@#REPO_DIR#@'"$repo_dir"'@g' services/web.service.tmp
sed -i 's@#USER#@'"$CURRENT_USER"'@g' services/web.service.tmp
sudo mv services/web.service.tmp /etc/systemd/system/pirowflo-web.service
sudo chown root:root /etc/systemd/system/pirowflo-web.service
sudo chmod 644 /etc/systemd/system/pirowflo-web.service
sudo systemctl enable pirowflo-web

echo " "
echo "------------------------------------------------------------"
echo " setup screen setting to start up at boot                   "
echo "------------------------------------------------------------"
echo " "

if [ "$screen_mode" = on ]; then
sudo sed -i 's/#dtparam=spi=on/dtparam=spi=on/g' /boot/firmware/config.txt
# keep screen settings made on the Pi when installing again (updates)
if [ ! -f src/adapters/screen/settings.ini ]; then
    cp src/adapters/screen/settings.ini.orig src/adapters/screen/settings.ini
fi
sed -i 's@#REPO_DIR#@'"$repo_dir"'@g' src/adapters/screen/settings.ini

cp services/screen.service services/screen.service.tmp
sed -i 's@#PYTHON3#@'"$python3_path"'@g' services/screen.service.tmp
sed -i 's@#REPO_DIR#@'"$repo_dir"'@g' services/screen.service.tmp
sed -i 's@#USER#@'"$CURRENT_USER"'@g' services/screen.service.tmp
sudo mv services/screen.service.tmp /etc/systemd/system/screen.service
sudo chown root:root /etc/systemd/system/screen.service
sudo chmod 644 /etc/systemd/system/screen.service
sudo systemctl enable screen
else
    echo "No screen HAT: screen service not enabled (install.sh --screen enables it)"
    if [ -f /etc/systemd/system/screen.service ]; then
        sudo systemctl disable screen
    fi
fi

echo " "
echo "-----------------------------------------------"
echo " update bluart file as it prevents the start of"
echo " internal bluetooth if usb bluetooth dongle is "
echo " present                                       "
echo "-----------------------------------------------"
echo " "

[ -f /usr/bin/btuart ] && sudo sed -i 's/hci0/hci2/g' /usr/bin/btuart || echo "/usr/bin/btuart not found (no pi-bluetooth package), skipping"

echo " "
echo "----------------------------------------------"
echo " Add absolut path to the logging.conf file    "
echo "----------------------------------------------"
echo " "

# keep log settings (e.g. console level=DEBUG) when installing again
[ -f src/logging.conf ] || cp src/logging.conf.orig src/logging.conf
sed -i 's@#REPO_DIR#@'"$repo_dir"'@g' src/logging.conf

# files written by root during the install must belong to the normal user
sudo chown -R "$CURRENT_USER:$CURRENT_USER" "$repo_dir"

echo " "
echo "----------------------------------------------"
echo " installation done ! After the reboot open      "
echo " http://${HOSTNAME}.local in your browser       "
echo " rebooting in 3, 2, 1 "
echo "----------------------------------------------"
sleep 3
sudo reboot
echo " "
exit 0
