obj-m += nspanel-reboot-prep.o

KDIR ?= /work/out/86p/kbuild
KSRC ?= /work/src/rk-kernel-5.10

modules:
	$(MAKE) -C $(KSRC) M=$(CURDIR) O=$(KDIR) ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- modules

clean:
	$(MAKE) -C $(KSRC) M=$(CURDIR) O=$(KDIR) ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- clean
