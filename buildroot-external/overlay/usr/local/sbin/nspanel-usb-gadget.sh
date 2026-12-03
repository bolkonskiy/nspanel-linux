#!/bin/sh
# Configure USB OTG port (ff300000.usb) as composite CDC-ECM Ethernet (usb0 = 172.16.42.2/24) + ACM Serial (ttyGS0)
set -eu

G="/sys/kernel/config/usb_gadget/nspanel"
if [ -d "$G" ]; then
    exit 0
fi

mountpoint -q /sys/kernel/config || mount -t configfs none /sys/kernel/config
UDC=$(ls /sys/class/udc 2>/dev/null | head -n 1 || true)
if [ -z "$UDC" ]; then
    echo "usb-gadget: no UDC found"
    exit 0
fi

mkdir -p "$G"
echo 0x1d6b > "$G/idVendor"
echo 0x0104 > "$G/idProduct"
echo 0x0100 > "$G/bcdDevice"
echo 0x0200 > "$G/bcdUSB"

mkdir -p "$G/strings/0x409"
SERIAL=$(tr -d '\0' < /proc/device-tree/serial-number 2>/dev/null || echo "nspanel86p")
echo "$SERIAL" > "$G/strings/0x409/serialnumber"
echo "Sonoff" > "$G/strings/0x409/manufacturer"
echo "NSPanel Pro Linux" > "$G/strings/0x409/product"

mkdir -p "$G/configs/c.1/strings/0x409"
echo "ECM+ACM" > "$G/configs/c.1/strings/0x409/configuration"
echo 500 > "$G/configs/c.1/MaxPower"

mkdir -p "$G/functions/ecm.usb0"
echo "02:86:00:00:00:02" > "$G/functions/ecm.usb0/dev_addr"
echo "02:86:00:00:00:01" > "$G/functions/ecm.usb0/host_addr"
ln -s "$G/functions/ecm.usb0" "$G/configs/c.1/"

mkdir -p "$G/functions/acm.gs0"
ln -s "$G/functions/acm.gs0" "$G/configs/c.1/"

echo "$UDC" > "$G/UDC"
ip link set usb0 up 2>/dev/null || true
