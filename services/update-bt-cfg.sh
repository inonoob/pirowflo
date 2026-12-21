#!/bin/sh
# This script will update the bluetooth interface for iOS compatibility
# usage:
# update-bt-cfg.sh [interface] [conn_min_interval] [conn_max_interval] [supervision_timeout]
# if no interface is given, the script uses the adapter that hosts the BLE server: the first
# USB dongle if there are two or more, else the one that is not on USB (the Pi's built-in
# radio), or hci0. Other defaults: 12, 12, 500
# https://stackoverflow.com/questions/55189681/unable-to-maintain-ble-connection-bluez-linux-ios/55228279?fbclid=IwAR1Icm-sRfzDsBzFJzTp2KYzhIgM6FTyW0t-WbDdHh2DpGeQ9lhEUCgxu28#55228279
#
print_bt_config() {
  conn_min_interval=$(cat ${bt_dir}/conn_min_interval)
  conn_max_interval=$(cat ${bt_dir}/conn_max_interval)
  conn_max_interval=$(cat ${bt_dir}/conn_max_interval)
  supervision_timeout=$(cat ${bt_dir}/supervision_timeout)
  echo "conn_min_interval : ${conn_min_interval}"
  echo "conn_max_interval : ${conn_max_interval}"
  echo "supervision_timeout : ${supervision_timeout}"
}

device_id="$1"
if [ -z "${device_id}" ] ; then
  # same choice as src/adapters/btadapters.py: with two or more USB dongles the first one
  # (by USB port) hosts the BLE server, otherwise the built-in radio
  usb=$(for d in /sys/class/bluetooth/hci* ; do
          # skip active connections, which show up as e.g. hci0:64
          case "$(basename "$d")" in *:*) continue ;; esac
          case "$(readlink -f "$d")" in */usb*) echo "$(readlink -f "$d") $(basename "$d")" ;; esac
        done | sort)
  if [ "$(echo "${usb}" | grep -c hci)" -ge 2 ] ; then
    device_id=$(echo "${usb}" | head -n 1 | cut -d " " -f 2)
  else
    for d in /sys/class/bluetooth/hci* ; do
      case "$(basename "$d")" in *:*) continue ;; esac
      case "$(readlink -f "$d")" in
        */usb*) ;;
        *) device_id=$(basename "$d") ; break ;;
      esac
    done
  fi
fi
device_id="${device_id:-hci0}"
echo "device: ${device_id}"

bt_dir="/sys/kernel/debug/bluetooth/${device_id}/"
if [ ! -d ${bt_dir} ] ; then
    echo "${bt_dir} does not exist"
    exit 1
fi

echo "----------------------------"
echo "original values:"
print_bt_config

# update config values for iOS compatibility
echo "${2:-12}" > ${bt_dir}/conn_min_interval
echo "${3:-12}" > ${bt_dir}/conn_max_interval
echo "${4:-500}" > ${bt_dir}/supervision_timeout

echo "----------------------------"
echo "updated values:"
print_bt_config
