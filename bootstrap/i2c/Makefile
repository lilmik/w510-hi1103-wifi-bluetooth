ifneq ($(W510_DW),0)
obj-m += i2c-designware-core.o i2c-designware-platform.o
i2c-designware-core-y := i2c-designware-common.o i2c-designware-master.o
i2c-designware-platform-y := i2c-designware-platdrv.o
endif
ifneq ($(W510_CHAR),0)
obj-m += i2c-dev.o
endif
