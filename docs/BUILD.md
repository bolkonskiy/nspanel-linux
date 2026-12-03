# Build the 86P images

Use a Debian 12 x86-64 build host as a regular user. Allow roughly 80 GB of free disk space for sources, toolchains and output. WPE WebKit is the largest part of the build.

Install the host tools. Refer to the [Buildroot host requirements](https://buildroot.org/downloads/manual/manual.html#requirement) for your distribution.

```bash
sudo apt install build-essential git wget curl cpio unzip rsync file bc bison flex \
  libssl-dev libelf-dev libncurses-dev kmod patch python3 perl \
  gcc-aarch64-linux-gnu libc6-dev-arm64-cross
```

From the repository root, build in a user-writable workspace. Use an empty secrets directory for a fresh image without an embedded SSH authorization key.

```bash
export SRC_ROOT="$PWD/work/src"
export KSRC="$SRC_ROOT/rk-kernel-5.10"
export BR_SRC="$SRC_ROOT/buildroot"
export RTL_SRC="$SRC_ROOT/rtl8723ds"
export OUT_DIR="$PWD/work/out/86p"
export NSPANEL_SECRETS_DIR="$PWD/work/empty-secrets"
mkdir -p "$NSPANEL_SECRETS_DIR"
./scripts/build_all.sh
(cd "$OUT_DIR" && sha256sum -c SHA256SUMS.txt)
```

The build fetches [Rockchip Linux](https://github.com/rockchip-linux/kernel), [Buildroot](https://github.com/buildroot/buildroot) and the [RTL8723DS driver](https://github.com/benetti-engineering/rtl8723ds) at pinned commits, builds the board kernel and modules, builds the kiosk root filesystem, then builds the RAM recovery image. The PDM module is built along with the kernel. Use dedicated upstream checkouts because the scripts apply board changes in place. The pin definitions are in [fetch_sources.sh](../scripts/fetch_sources.sh).

| File under `OUT_DIR` | Purpose |
| --- | --- |
| `resource.img` | Rockchip resource image with 86P device tree |
| `boot.img` | Kernel and initramfs for the normal boot |
| `system.img` | Read-only Buildroot root filesystem |
| `recovery.img` | Standalone RAM-based recovery image |
| `SHA256SUMS.txt` | Manifest for the generated images |

Retain the build log and source revisions with the images. A private build can add a public key via `NSPANEL_SECRETS_DIR/authorized_keys`. Use a fresh output directory for release candidates, since Buildroot reuses target files from earlier builds. The modified U-Boot used for menu-triggered recovery is outside this build.

Continue with the [backup and install guide](INSTALL.md).
