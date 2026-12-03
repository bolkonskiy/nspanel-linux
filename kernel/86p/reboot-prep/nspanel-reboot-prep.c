// SPDX-License-Identifier: GPL-2.0
/*
 * Failed PX30 warm-reset experiment. Not built into the image and not
 * loaded by nspanel-reboot.sh.
 *
 * PSCI and the clk driver write CRU first-global (0xff2b00b8 = 0xfdb9).
 * This module instead suspends the USB PHY, pulses eMMC reset, slows the
 * PLLs and writes second-global (0xff2b00bc = 0xeca8). On the 86P bedroom
 * board, 15.11.2026, that still left the rails up and the screen black
 * until a human power cycle. The working reboot is RK809 DEV_OFF plus an
 * RTC alarm in userspace. See docs/FIRMWARE.md.
 */

#include <linux/delay.h>
#include <linux/gpio.h>
#include <linux/gpio/driver.h>
#include <linux/io.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/processor.h>
#include <linux/reboot.h>

#define PHY_SUS_PHYS	0xff2c0100UL
#define PHY_SUS_VAL	0x01ff01d1U

#define GPIO1_PHYS	0xff250000UL
#define EMMC_RST_PIN	11

#define CRU_PHYS	0xff2b0000UL
#define PMUCRU_PHYS	0xff2bc000UL
#define MODE_CON	0xa0
#define GLB_SRST_SND	0xbc
#define PMU_MODE	0x20

static void __iomem *phy_sus;
static void __iomem *cru;
static void __iomem *pmucru;
static int emmc_rst = -1;

static int match_gpio1(struct gpio_chip *gc, void *data)
{
	struct device_node *np;
	const __be32 *reg;
	int len;

	if (!gc->parent || !gc->parent->of_node)
		return 0;
	np = gc->parent->of_node;
	reg = of_get_property(np, "reg", &len);
	if (!reg || len < 8)
		return 0;
	return be32_to_cpu(reg[1]) == (u32)GPIO1_PHYS;
}

static void snd_reset(void)
{
	if (!cru || !pmucru)
		return;

	/* Same PLL slow-mode sequence as BL31, then second-global reset. */
	writel(0x00030000, pmucru + PMU_MODE);
	writel(0x000c0000, cru + MODE_CON);
	writel(0x00c00000, cru + MODE_CON);
	writel(0x00030000, cru + MODE_CON);
	wmb();
	writel(0xeca8, cru + GLB_SRST_SND);
	wmb();

	while (1)
		cpu_relax();
}

static int nspanel_restart(struct notifier_block *nb, unsigned long mode,
			   void *cmd)
{
	if (phy_sus)
		writel(PHY_SUS_VAL, phy_sus);

	if (emmc_rst >= 0) {
		gpio_set_value(emmc_rst, 0);
		udelay(5);
		gpio_set_value(emmc_rst, 1);
		udelay(200);
	}

	snd_reset();
	return NOTIFY_DONE;
}

static struct notifier_block nspanel_restart_nb = {
	.notifier_call = nspanel_restart,
	.priority = 255,
};

static int __init nspanel_reboot_prep_init(void)
{
	struct gpio_chip *gc;
	int ret;

	phy_sus = ioremap(PHY_SUS_PHYS, 4);
	cru = ioremap(CRU_PHYS, 0x100);
	pmucru = ioremap(PMUCRU_PHYS, 0x40);
	if (!phy_sus)
		pr_err("nspanel-reboot-prep: PHY ioremap failed\n");
	if (!cru || !pmucru)
		pr_err("nspanel-reboot-prep: CRU ioremap failed\n");

	gc = gpiochip_find(NULL, match_gpio1);
	if (!gc) {
		pr_err("nspanel-reboot-prep: GPIO1 not found\n");
	} else {
		emmc_rst = gc->base + EMMC_RST_PIN;
		ret = gpio_request(emmc_rst, "nspanel-emmc-rst");
		if (ret) {
			pr_err("nspanel-reboot-prep: eMMC RST gpio %d: %d\n",
			       emmc_rst, ret);
			emmc_rst = -1;
		} else {
			gpio_direction_output(emmc_rst, 1);
		}
	}

	ret = register_restart_handler(&nspanel_restart_nb);
	if (ret) {
		pr_err("nspanel-reboot-prep: register restart: %d\n", ret);
		return ret;
	}

	pr_info("nspanel-reboot-prep: snd %s, phy %s, emmc rst %d\n",
		(cru && pmucru) ? "armed" : "absent",
		phy_sus ? "mapped" : "absent", emmc_rst);
	return 0;
}

static void __exit nspanel_reboot_prep_exit(void)
{
	unregister_restart_handler(&nspanel_restart_nb);
	if (emmc_rst >= 0)
		gpio_free(emmc_rst);
	if (phy_sus)
		iounmap(phy_sus);
	if (cru)
		iounmap(cru);
	if (pmucru)
		iounmap(pmucru);
}

module_init(nspanel_reboot_prep_init);
module_exit(nspanel_reboot_prep_exit);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("NSPanel 86P: second-global reset before PSCI");
