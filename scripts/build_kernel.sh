#!/usr/bin/env bash
# Step 1: Build Rockchip Linux 5.10 kernel, sonoff-nspanel-pro-86p.dtb, 8723ds.ko,
# minimal switch_root initramfs, resource.img (RSCE), and boot.img (ANDROID!) for stock U-Boot.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
KSRC="${KSRC:-/work/src/rk-kernel-5.10}"
OUT_DIR="${OUT_DIR:-/work/out/86p}"
KBUILD="${OUT_DIR}/kbuild"
KMOD_STAGING="${OUT_DIR}/kmod-staging"
JOBS="${JOBS:-$(nproc)}"

mkdir -p "$OUT_DIR" "$KBUILD" "$KMOD_STAGING"

echo "[kernel] Patching source tree & installing sonoff-nspanel-pro-86p.dts..."
python3 "$REPO_DIR/kernel/86p/apply_kernel_patches.py" "$KSRC" "$REPO_DIR"

echo "[kernel] Merging px30_linux_defconfig + nspanel_86p_kernel.fragment..."
make -C "$KSRC" O="$KBUILD" ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- px30_linux_defconfig
ARCH=arm64 "$KSRC/scripts/kconfig/merge_config.sh" -m -O "$KBUILD" \
    "$KBUILD/.config" \
    "$REPO_DIR/kernel/86p/nspanel_86p_kernel.fragment"
make -C "$KSRC" O="$KBUILD" ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- olddefconfig

echo "[kernel] Compiling Image, modules (8723ds.ko), and sonoff-nspanel-pro-86p.dtb (-j$JOBS)..."
make -C "$KSRC" O="$KBUILD" ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- -j"$JOBS" \
    Image modules rockchip/sonoff-nspanel-pro-86p.dtb

echo "[kernel] Installing modules into $KMOD_STAGING..."
rm -rf "$KMOD_STAGING"
mkdir -p "$KMOD_STAGING"
make -C "$KSRC" O="$KBUILD" ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- \
    INSTALL_MOD_PATH="$KMOD_STAGING" INSTALL_MOD_STRIP=1 modules_install

echo "[kernel] Building & installing Realtek RTL8723DS Wi-Fi module (8723ds.ko)..."
RTL_SRC="${RTL_SRC:-/work/src/rtl8723ds}"
if [ ! -d "$RTL_SRC/.git" ]; then
    git clone https://github.com/benetti-engineering/rtl8723ds.git "$RTL_SRC"
    git -C "$RTL_SRC" checkout 52e593e8c889b68ba58bd51cbdbcad7fe71362e4
fi
if ! grep -q "VFS_internal_I_am_really_a_filesystem_and_am_NOT_a_driver" "$RTL_SRC/os_dep/linux/os_intfs.c"; then
    sed -i '/MODULE_LICENSE/a MODULE_IMPORT_NS(VFS_internal_I_am_really_a_filesystem_and_am_NOT_a_driver);' "$RTL_SRC/os_dep/linux/os_intfs.c"
fi
KREL=$(cat "$KBUILD/include/config/kernel.release")
make -C "$KBUILD" M="$RTL_SRC" \
    ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- CC=aarch64-linux-gnu-gcc \
    CONFIG_PLATFORM_I386_PC=n CONFIG_RTL8723DS=m KVER="$KREL" KSRC="$KBUILD" \
    USER_EXTRA_CFLAGS="-DCONFIG_LITTLE_ENDIAN -DCONFIG_IOCTL_CFG80211 -DRTW_USE_CFG80211_STA_EVENT -Wno-error" \
    -j"$JOBS" modules
make -C "$KBUILD" M="$RTL_SRC" \
    ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- CC=aarch64-linux-gnu-gcc \
    INSTALL_MOD_PATH="$KMOD_STAGING" INSTALL_MOD_STRIP=1 modules_install
/sbin/depmod -b "$KMOD_STAGING" "$KREL"
if ! find "$KMOD_STAGING" -name "8723ds.ko" | grep -q "8723ds.ko"; then
    echo "ERROR: 8723ds.ko was not produced!" >&2
    exit 1
fi

cp "$KBUILD/arch/arm64/boot/Image" "$OUT_DIR/Image"
cp "$KBUILD/arch/arm64/boot/dts/rockchip/sonoff-nspanel-pro-86p.dtb" "$OUT_DIR/rk-kernel.dtb"

echo "[kernel] Packing Rockchip resource.img (RSCE with rk-kernel.dtb)..."
gcc -O2 "$KSRC/scripts/resource_tool.c" -o "$OUT_DIR/resource_tool"
(
    cd "$OUT_DIR"
    ./resource_tool --pack --image="$OUT_DIR/resource.img" rk-kernel.dtb
)

echo "[kernel] Building tiny static aarch64 switch_root initramfs so stock Android U-Boot boots /dev/mmcblk0p11..."
INITRAMFS_DIR="$OUT_DIR/initramfs-root"
rm -rf "$INITRAMFS_DIR"
mkdir -p "$INITRAMFS_DIR/dev" "$INITRAMFS_DIR/proc" "$INITRAMFS_DIR/sys" "$INITRAMFS_DIR/newroot"

cat > "$OUT_DIR/tiny_init.c" << 'EOF'
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>

int main(void) {
    mount("devtmpfs", "/dev", "devtmpfs", 0, "");
    mount("proc", "/proc", "proc", 0, "");
    mount("sysfs", "/sys", "sysfs", 0, "");

    /* Wait up to 10s for eMMC partition 11 (system = /dev/mmcblk0p11) */
    const char *root_dev = "/dev/mmcblk0p11";
    for (int i = 0; i < 100; i++) {
        if (access(root_dev, R_OK) == 0) break;
        usleep(100000);
    }

    if (mount(root_dev, "/newroot", "ext4", MS_RDONLY, "") != 0) {
        perror("mount /dev/mmcblk0p11 failed");
        sleep(10);
        return 1;
    }

    umount2("/proc", MNT_DETACH);
    umount2("/sys", MNT_DETACH);
    mount("/dev", "/newroot/dev", NULL, MS_MOVE, NULL);

    if (chdir("/newroot") != 0 || mount(".", "/", NULL, MS_MOVE, NULL) != 0 || chroot(".") != 0) {
        perror("switch_root failed");
        sleep(10);
        return 1;
    }
    chdir("/");

    char *const argv[] = { "/sbin/init", NULL };
    char *const envp[] = { "HOME=/", "TERM=linux", "PATH=/sbin:/usr/sbin:/bin:/usr/bin", NULL };
    execve("/sbin/init", argv, envp);
    perror("execve /sbin/init failed");
    sleep(10);
    return 1;
}
EOF

aarch64-linux-gnu-gcc -O2 -static "$OUT_DIR/tiny_init.c" -o "$INITRAMFS_DIR/init"
aarch64-linux-gnu-strip "$INITRAMFS_DIR/init"
chmod 755 "$INITRAMFS_DIR/init"
(
    cd "$INITRAMFS_DIR"
    find . | cpio -o -H newc --quiet | gzip -9 > "$OUT_DIR/initramfs.cpio.gz"
)

echo "[kernel] Packing Android boot.img (exact stock PX30 offsets: kernel=0x10008000, ramdisk=0x11000000, second=0x10f00000)..."
python3 "$KSRC/scripts/mkbootimg" \
    --kernel "$OUT_DIR/Image" \
    --ramdisk "$OUT_DIR/initramfs.cpio.gz" \
    --second "$OUT_DIR/resource.img" \
    --base 0x0 \
    --kernel_offset 0x10008000 \
    --ramdisk_offset 0x11000000 \
    --second_offset 0x10f00000 \
    --pagesize 2048 \
    --cmdline "earlycon=uart8250,mmio32,0xff160000 console=ttyFIQ0 loglevel=4 vt.global_cursor_default=0 root=/dev/mmcblk0p11 rootfstype=ext4 ro rootwait net.ifnames=0" \
    -o "$OUT_DIR/boot.img"

ls -lh "$OUT_DIR/Image" "$OUT_DIR/rk-kernel.dtb" "$OUT_DIR/resource.img" "$OUT_DIR/boot.img"
find "$KMOD_STAGING" -name "*.ko"
echo "[kernel] SUCCESS."
