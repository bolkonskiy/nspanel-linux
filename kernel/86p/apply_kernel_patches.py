#!/usr/bin/env python3
"""Idempotent kernel tree patcher for Sonoff NSPanel Pro 86P on Rockchip 5.10.

1. Disables HYN_POWER_ON_UPDATA in drivers/input/touchscreen/hyn/hyn_cfg.h so generic
   sample firmware in cst226se_fw.h NEVER overwrites factory touch calibration in flash.
2. Updates cst226se_init / cst226se_rst in hyn_cst226se.c to use client->addr (supports
   both 0x5A and 0x1A boards), read panel info directly without bootloader flashing,
   put CST226SE straight into NOMAL_MODE, and return -ENODEV cleanly on the unpopulated
   secondary I2C address so GPIO ownership falls through to the populated address.
3. Registers sonoff-nspanel-pro-86p.dtb in arch/arm64/boot/dts/rockchip/Makefile.
"""

import pathlib
import subprocess
import sys


def patch_kernel(kdir: pathlib.Path, repo_dir: pathlib.Path) -> None:
    subprocess.run(
        ["git", "-C", str(kdir), "checkout", "--",
         "drivers/input/touchscreen/hyn/",
         "drivers/net/wireless/rockchip_wlan/rtl8723ds/Makefile",
         "drivers/soc/rockchip/sdmmc_vendor_storage.c",
         "drivers/mfd/rk808.c"],
        check=True,
    )
    # 1. Copy DTS
    dts_src = repo_dir / "kernel/86p/dts/sonoff-nspanel-pro-86p.dts"
    dts_dst = kdir / "arch/arm64/boot/dts/rockchip/sonoff-nspanel-pro-86p.dts"
    dts_dst.write_text(dts_src.read_text())

    # 2. Add DTB to rockchip Makefile if absent
    mk_path = kdir / "arch/arm64/boot/dts/rockchip/Makefile"
    mk_txt = mk_path.read_text()
    dtb_entry = "dtb-$(CONFIG_ARCH_ROCKCHIP) += sonoff-nspanel-pro-86p.dtb\n"
    if "sonoff-nspanel-pro-86p.dtb" not in mk_txt:
        mk_path.write_text(mk_txt + "\n" + dtb_entry)

    # 3. Disable HYN_POWER_ON_UPDATA in hyn_cfg.h
    cfg_path = kdir / "drivers/input/touchscreen/hyn/hyn_cfg.h"
    cfg_txt = cfg_path.read_text()
    cfg_txt = cfg_txt.replace("#define HYN_POWER_ON_UPDATA\t (1)", "#define HYN_POWER_ON_UPDATA\t (0)")
    cfg_txt = cfg_txt.replace("#define HYN_APK_DEBUG_EN\t  (1)", "#define HYN_APK_DEBUG_EN\t  (0)")
    cfg_path.write_text(cfg_txt)

    # 4. Patch cst226se_init & cst226se_rst to probe client->addr safely without boot-mode flash
    chip_path = kdir / "drivers/input/touchscreen/hyn/hyn_chips/hyn_cst226se.c"
    chip_txt = chip_path.read_text()
    marker = "/* NSPanel Pro 86P safe init */"
    if marker not in chip_txt:
        old_init = """static int cst226se_init(struct hyn_ts_data* ts_data)
{
\tint ret = 0;
\tu8 buf[4];
\tHYN_ENTER();
\thyn_226data = ts_data;
\tret = cst226se_enter_boot();
\tif(ret){
\t\tHYN_ERROR("cst226se_enter_boot failed");
\t\treturn -1;
\t}
\thyn_226data->fw_updata_addr = (u8*)fw_bin;
\thyn_226data->fw_updata_len = CST226SE_BIN_SIZE;
\thyn_226data->hw_info.ic_fw_checksum = cst226se_read_checksum();
\thyn_wr_reg(hyn_226data,0xA006EE,3,buf,0); //exit boot
\tcst226se_rst();
\tmdelay(50);
\thyn_set_i2c_addr(hyn_226data,MAIN_I2C_ADDR);
\thyn_226data->need_updata_fw = cst226se_updata_judge((u8*)fw_bin,CST226SE_BIN_SIZE);
\tif(hyn_226data->need_updata_fw){
\t\tHYN_INFO("need updata FW !!!");
\t}
\treturn 0;
}"""
        new_init = """static int cst226se_init(struct hyn_ts_data* ts_data)
{
\t/* NSPanel Pro 86P safe init */
\tint ret = 0;
\tu8 addr = ts_data->client->addr;
\t(void)cst226se_enter_boot;
\t(void)cst226se_updata_judge;
\t(void)fw_bin;
\tHYN_ENTER();
\thyn_226data = ts_data;
\tcst226se_rst();
\tmdelay(50);
\thyn_set_i2c_addr(hyn_226data, addr);
\tret = cst226se_updata_tpinfo();
\tif (ret) {
\t\tHYN_ERROR("cst226se no response at i2c 0x%02x (ret=%d)", addr, ret);
\t\treturn -ENODEV;
\t}
\tret = cst226se_set_workmode(NOMAL_MODE, 0);
\thyn_226data->need_updata_fw = 0;
\treturn ret;
}"""
        if old_init in chip_txt:
            chip_txt = chip_txt.replace(old_init, new_init, 1)
        else:
            raise RuntimeError("Unexpected cst226se_init body in hyn_cst226se.c")
        chip_txt = chip_txt.replace(
            "if(hyn_226data->work_mode==ENTER_BOOT_MODE){\n\t\thyn_set_i2c_addr(hyn_226data,MAIN_I2C_ADDR);\n\t}",
            "if(hyn_226data->work_mode==ENTER_BOOT_MODE){\n\t\thyn_set_i2c_addr(hyn_226data, hyn_226data->client->addr);\n\t}",
        )
        chip_path.write_text(chip_txt)

    # 4b. Fix MT Protocol B tracking ID bug in hyn_core.c (input_mt_report_slot_state already assigns
    # monotonic ABS_MT_TRACKING_ID; overwriting it with pos_id=0 triggers libevdev double tracking ID 0 errors)
    core_path = kdir / "drivers/input/touchscreen/hyn/hyn_core.c"
    core_txt = core_path.read_text()
    core_txt = core_txt.replace(
        "\t\tinput_mt_report_slot_state(dev, MT_TOOL_FINGER, 1);\n\t\tinput_report_abs(dev, ABS_MT_TRACKING_ID, rep_frame->pos_info[idx].pos_id);",
        "\t\tinput_mt_report_slot_state(dev, MT_TOOL_FINGER, 1);",
    )
    core_txt = core_txt.replace(
        "\t\tinput_report_abs(dev, ABS_MT_TRACKING_ID, -1);\n\t\tinput_mt_report_slot_state(dev, MT_TOOL_FINGER, 0);",
        "\t\tinput_mt_report_slot_state(dev, MT_TOOL_FINGER, 0);",
    )
    core_txt = core_txt.replace(
        "\t\t\t\tinput_report_abs(ts_data->input_dev, ABS_MT_TRACKING_ID, -1);\n\t\t\t\tinput_mt_report_slot_state(ts_data->input_dev, MT_TOOL_FINGER, false);",
        "\t\t\t\tinput_mt_report_slot_state(ts_data->input_dev, MT_TOOL_FINGER, false);",
    )
    core_path.write_text(core_txt)

    # 5. Patch Realtek rtl8723ds Makefile for pure Linux (no Android wakelock requirement, quiet logs)
    rtl_mk = kdir / "drivers/net/wireless/rockchip_wlan/rtl8723ds/Makefile"
    rmk = rtl_mk.read_text()
    rmk = rmk.replace(
        "EXTRA_CFLAGS += -DCONFIG_LITTLE_ENDIAN -DCONFIG_PLATFORM_ANDROID -DCONFIG_PLATFORM_ROCKCHIPS",
        "EXTRA_CFLAGS += -DCONFIG_LITTLE_ENDIAN -DCONFIG_PLATFORM_ROCKCHIPS",
    )
    rmk = rmk.replace("EXTRA_CFLAGS += -DCONFIG_RESUME_IN_WORKQUEUE", "# EXTRA_CFLAGS += -DCONFIG_RESUME_IN_WORKQUEUE")
    rmk = rmk.replace("CONFIG_RTW_DEBUG = y", "CONFIG_RTW_DEBUG = n")
    rtl_mk.write_text(rmk)

    # 6. Clear Smatek U-Boot user_reboot_count in vendor_storage item 15 on every successful kernel boot!
    # Stock U-Boot increments item 15 on each power-up; if it reaches 5 without kernel clearing it,
    # U-Boot sets smatekrepair=1 and diverts boot into 'recovery' (which would wipe & flash 2.x from stback).
    vs_path = kdir / "drivers/soc/rockchip/sdmmc_vendor_storage.c"
    vs_txt = vs_path.read_text()
    target_hook = "\t\trk_vendor_register(emmc_vendor_read, emmc_vendor_write);"
    replacement_hook = """\t\trk_vendor_register(emmc_vendor_read, emmc_vendor_write);
\t\t{
\t\t\tu32 bootcnt = 0;
\t\t\tif (emmc_vendor_read(15, &bootcnt, sizeof(bootcnt)) == sizeof(bootcnt) && bootcnt != 0) {
\t\t\t\tu32 zero = 0;
\t\t\t\temmc_vendor_write(15, &zero, sizeof(zero));
\t\t\t\tpr_info("nspanel: cleared Smatek user_reboot_count (was %u) in vendor_storage id 15\\n", bootcnt);
\t\t\t}
\t\t}"""
    if target_hook not in vs_txt:
        raise RuntimeError("Could not find rk_vendor_register in sdmmc_vendor_storage.c")
    vs_path.write_text(vs_txt.replace(target_hook, replacement_hook, 1))

    # 7. On SYS_RESTART do not restore RK809 POWER_EN_SAVE. That snapshot can
    # turn SWITCH_REG1 off; CRU first-global does not reload the PMIC, and
    # stock U-Boot hangs until a cold power cycle. Keep DCDC1-4 and both
    # switches on, and do not leave BUCK1 (vdd_logic) below 1.10 V.
    rk_path = kdir / "drivers/mfd/rk808.c"
    rk_txt = rk_path.read_text()
    rk_marker = "/* NSPanel 86P: keep PMIC rails across CRU reset */"
    rk_anchor = """\tdata = container_of(nb, struct rk817_reboot_data_t, reboot_notifier);
\tdev = &data->rk808->i2c->dev;

\tregmap_read(data->rk808->regmap, RK817_POWER_EN_SAVE0,"""
    rk_insert = f"""\tdata = container_of(nb, struct rk817_reboot_data_t, reboot_notifier);
\tdev = &data->rk808->i2c->dev;

\tif (action == SYS_RESTART) {{
\t\t{rk_marker}
\t\tregmap_write(data->rk808->regmap, RK817_POWER_EN_SAVE0, 0);
\t\tregmap_write(data->rk808->regmap, RK817_POWER_EN_SAVE1, 0);
\t\tregmap_write(data->rk808->regmap, RK817_POWER_EN_REG(0), 0xff);
\t\tregmap_write(data->rk808->regmap, RK817_POWER_EN_REG(3),
\t\t\t     BIT(2) | BIT(6) | BIT(3) | BIT(7));
\t\tregmap_update_bits(data->rk808->regmap, RK817_BUCK1_ON_VSEL_REG,
\t\t\t\t   0x7f, 48);
\t\tdev_info(dev, "reboot: kept 86P rails, skipped POWER_EN restore\\n");
\t\treturn NOTIFY_OK;
\t}}

\tregmap_read(data->rk808->regmap, RK817_POWER_EN_SAVE0,"""
    if rk_marker not in rk_txt:
        if rk_anchor not in rk_txt:
            raise RuntimeError("Could not find rk817 reboot notifier anchor in rk808.c")
        rk_path.write_text(rk_txt.replace(rk_anchor, rk_insert, 1))

    print("Kernel patches, Smatek bootcount reset, rtl8723ds flags, and sonoff-nspanel-pro-86p.dts applied cleanly.")


if __name__ == "__main__":
    patch_kernel(pathlib.Path(sys.argv[1]).resolve(), pathlib.Path(sys.argv[2]).resolve())
