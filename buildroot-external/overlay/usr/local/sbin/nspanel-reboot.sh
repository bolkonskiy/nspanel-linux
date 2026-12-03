#!/bin/sh
# Reboot NSPanel Pro 86P by powering RK809 off and letting its RTC turn it
# back on. CRU first-global (0xfdb9), PSCI and second-global (0xeca8) all
# leave the board hung until a cable is pulled. DEV_RST waits for a new
# VBUS edge and does not come back while 5 V is already there.
#
# The RTC stays powered in OFF. An alarm 20 s ahead is a power-on source,
# so the next start is a cold boot. Smatek vendor_storage id 15 is cleared
# first: U-Boot increments it every boot and at 5 diverts into recovery.
set -eu

# A short SSH session sends SIGHUP as it closes. The alarm is armed after
# that, so the signal must not kill the script on the way to DEV_OFF.
trap '' HUP
restore_kiosk() {
    /bin/systemctl unmask --runtime nspanel-kiosk.service 2>/dev/null || true
    /bin/systemctl start nspanel-kiosk.service 2>/dev/null || true
}
trap restore_kiosk EXIT

# Restart=always would bring the kiosk back while the alarm is being armed.
/bin/systemctl mask --runtime nspanel-kiosk.service 2>/dev/null || true
/bin/systemctl stop nspanel-kiosk.service 2>/dev/null || true
/usr/bin/python3 /usr/local/bin/nspanel-osd.py "REBOOTING PANEL" "REBOOT..." --progress 100 --accent amber || true

sync

# Same rate the kernel reboot notifier requests (SYS_STATUS_REBOOT).
for dmc in /sys/class/devfreq/*dmc*; do
    [ -e "$dmc/governor" ] || continue
    echo userspace > "$dmc/governor" 2>/dev/null || true
    if [ -e "$dmc/userspace/set_freq" ]; then
        echo 450000000 > "$dmc/userspace/set_freq" 2>/dev/null || true
    fi
    echo "reboot: ddr $(cat "$dmc/cur_freq" 2>/dev/null || echo unknown)" >&2
done

/usr/bin/python3 - <<'PY'
import fcntl, os, struct, subprocess, sys, time

VENDOR_REQ_TAG = 0x56524551
VENDOR_READ_IO = 0xC0047601
VENDOR_WRITE_IO = 0x40047602

def log(msg):
    print(msg, file=sys.stderr, flush=True)
    try:
        fd = os.open("/data/reboot.log", os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o644)
    except OSError:
        return
    try:
        os.write(fd, (msg + "\n").encode())
        os.fsync(fd)
    finally:
        os.close(fd)

def i2cget(reg):
    out = subprocess.check_output(
        ["i2cget", "-f", "-y", "0", "0x20", f"0x{reg:02x}"],
        text=True, timeout=2,
    )
    return int(out.strip(), 0)

def i2cset(reg, val):
    subprocess.check_call(
        ["i2cset", "-f", "-y", "0", "0x20", f"0x{reg:02x}", f"0x{val:02x}"],
        timeout=2,
    )

def clear_bootcount():
    path = "/dev/vendor_storage"
    if not os.path.exists(path):
        log("reboot: no vendor_storage")
        return
    fd = os.open(path, os.O_RDWR)
    try:
        buf = bytearray(struct.pack("<IHH", VENDOR_REQ_TAG, 15, 4) + b"\x00" * 4)
        try:
            fcntl.ioctl(fd, VENDOR_READ_IO, buf, True)
            count = struct.unpack_from("<I", buf, 8)[0]
            log(f"reboot: user_reboot_count was {count}")
        except OSError as exc:
            log(f"reboot: vendor read failed: {exc}")
        buf = bytearray(struct.pack("<IHH", VENDOR_REQ_TAG, 15, 4) + b"\x00" * 4)
        fcntl.ioctl(fd, VENDOR_WRITE_IO, buf, True)
    except OSError as exc:
        log(f"reboot: vendor write failed: {exc}")
    finally:
        os.close(fd)

if os.environ.get("NSPANEL_KEEP_BOOTCOUNT") == "1":
    log("reboot: keeping user_reboot_count as requested")
else:
    clear_bootcount()

# Drop the snapshot the rk808 reboot notifier would push back onto POWER_EN.
i2cset(0x99, 0x00)
i2cset(0xA4, 0x00)
# DCDC1..4 on. High nibble of each pair is the write strobe.
i2cset(0xB1, 0xFF)
# SW1 (5V, bit2) and SW2 (3.3V LCD, bit3) on. Bits 6 and 7 are their strobes.
i2cset(0xB4, 0xCC)
# Keep vdd_logic at or above the regulator floor. sel 48 = 1.10 V.
on = i2cget(0xBB)
if (on & 0x7F) < 48:
    i2cset(0xBB, (on & ~0x7F) | 48)
slp = i2cget(0xBC)
if (slp & 0x7F) < 48:
    i2cset(0xBC, (slp & ~0x7F) | 48)
log(f"reboot: buck1=0x{i2cget(0xBB):02x}")

# The kernel RTC irq and regmap cache clear the alarm if they run after we
# arm it. Unbind the driver first. DEV_OFF is refused unless the alarm
# registers read back and are still in the future.
try:
    with open("/sys/bus/platform/drivers/rk808-rtc/unbind", "w", encoding="ascii") as fh:
        fh.write("rk808-rtc")
    log("reboot: rtc driver unbound")
except OSError as exc:
    log(f"reboot: rtc unbind failed: {exc}")

def bind_rtc():
    try:
        with open("/sys/bus/platform/drivers/rk808-rtc/bind", "w", encoding="ascii") as fh:
            fh.write("rk808-rtc")
        log("reboot: rtc driver bound again")
    except OSError as exc:
        log(f"reboot: rtc rebind failed: {exc}")

def bcd(n):
    return ((n // 10) << 4) | (n % 10)

def unbcd(v):
    return ((v >> 4) & 0xF) * 10 + (v & 0xF)

def days_in_month(month, yy):
    if month == 2:
        y = 2000 + yy
        if y % 400 == 0 or (y % 4 == 0 and y % 100 != 0):
            return 29
        return 28
    if month in (4, 6, 9, 11):
        return 30
    return 31

def read_regs():
    return (
        unbcd(i2cget(0x00) & 0x7F),
        unbcd(i2cget(0x01) & 0x7F),
        unbcd(i2cget(0x02) & 0x3F),
        unbcd(i2cget(0x03) & 0x3F),
        unbcd(i2cget(0x04) & 0x1F),
        unbcd(i2cget(0x05) & 0x7F),
    )

def read_shadow():
    # GET_TIME latches the counter into the shadow. READSEL makes the
    # time registers return that shadow instead of a half-updated counter.
    ctrl = i2cget(0x0D)
    i2cset(0x0D, (ctrl | 0xC0) & ~0x01)
    time.sleep(0.02)
    i2cset(0x0D, (ctrl | 0x80) & ~0x41)
    return read_regs()

def read_live():
    ctrl = i2cget(0x0D)
    i2cset(0x0D, ctrl & ~0x81)
    time.sleep(0.02)
    return read_regs()

def add_seconds(clock, delta):
    sec, mn, hr, day, mon, year = clock
    sec += delta
    mn += sec // 60
    sec %= 60
    hr += mn // 60
    mn %= 60
    day += hr // 24
    hr %= 24
    while day > days_in_month(mon, year):
        day -= days_in_month(mon, year)
        mon += 1
        if mon > 12:
            mon = 1
            year = (year + 1) % 100
    return sec, mn, hr, day, mon, year

def read_alarm():
    return (
        unbcd(i2cget(0x07) & 0x7F),
        unbcd(i2cget(0x08) & 0x7F),
        unbcd(i2cget(0x09) & 0x3F),
        unbcd(i2cget(0x0A) & 0x3F),
        unbcd(i2cget(0x0B) & 0x1F),
        unbcd(i2cget(0x0C) & 0x7F),
    )

def write_alarm(clock):
    sec, mn, hr, day, mon, year = clock
    i2cset(0x07, bcd(sec))
    i2cset(0x08, bcd(mn))
    i2cset(0x09, bcd(hr))
    i2cset(0x0A, bcd(day))
    i2cset(0x0B, bcd(mon))
    i2cset(0x0C, bcd(year))

def ahead(now, alarm):
    return (
        ((alarm[5] - now[5]) * 366
         + (alarm[4] - now[4]) * 31
         + (alarm[3] - now[3])) * 86400
        + (alarm[2] - now[2]) * 3600
        + (alarm[1] - now[1]) * 60
        + (alarm[0] - now[0])
    )

cut = False
try:
    shadow = read_shadow()
    live = read_live()
    skew = ahead(shadow, live)
    if skew < -2 or skew > 2:
        log(f"reboot: rtc shadow {shadow} != live {live}, power stays on")
        sys.exit(1)
    now = live
    target = add_seconds(now, 20)
    write_alarm(target)
    seen = read_alarm()
    left = ahead(read_live(), seen)
    if seen != target or left < 8:
        log(f"reboot: alarm not armed, read {seen}, {left}s ahead, power stays on")
        sys.exit(1)
    i2cset(0x0E, 0x40)
    i2cset(0x0F, i2cget(0x0F) | 0x08)
    i2cset(0xF9, i2cget(0xF9) & ~0x20)
    if (i2cget(0x0F) & 0x08) == 0 or read_alarm() != target:
        log("reboot: alarm enable did not stick, power stays on")
        sys.exit(1)
    mask = i2cget(0xF9)
    if mask & 0x20:
        log(f"reboot: rtc irq still masked 0x{mask:02x}, power stays on")
        sys.exit(1)
    log(
        f"reboot: rtc alarm {target[5]:02d}-{target[4]:02d}-{target[3]:02d} "
        f"{target[2]:02d}:{target[1]:02d}:{target[0]:02d} ({left}s)"
    )
    cfg = i2cget(0xF4)
    i2cset(0xF4, cfg | 0x01)
    cut = True
    time.sleep(0.5)
    cut = False
    log("reboot: DEV_OFF did not cut power")
    sys.exit(1)
finally:
    if not cut:
        bind_rtc()
PY
