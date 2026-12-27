// SPDX-License-Identifier: GPL-2.0
/* W510-only, opt-in SC16IS750 companion for Linux 6.18.48.
 * Based on drivers/tty/serial/sc16is7xx_spi.c. The board ACPI describes
 * the SPI UART, but has no UartSerialBus resource for the combo chip.
 */
#include <linux/acpi.h>
#include <linux/dmi.h>
#include <linux/etherdevice.h>
#include <linux/fs.h>
#include <linux/module.h>
#include <linux/hex.h>
#include <linux/serdev.h>
#include <linux/spi/spi.h>
#ifdef W510_LOCAL_SC
#define sc16is7xx_remove w510_sc_del
#else
#include "sc16is7xx.h"
#endif
#include "w510_buart.h"

extern int w510_eeprom(u8 *, u32, char *, u32);
static struct serdev_controller *bridge_ctrl;
static struct serdev_device *child;
static bool active;
static bool addr_ok;
static u8 bdaddr[6];
static int probe_result = -ENODEV;

int w510_bt_addr_load(void)
{
    struct file *f;
    struct inode *inode;
    loff_t pos = 0;
    u8 pair[24], wlan[12], raw[6], wifi[6];
    int ret = -EPERM;
    ssize_t n;

    ret = w510_cached_pair(pair);
    if (!ret) {
        f = NULL;
        n = sizeof(pair);
        goto validate;
    }
    if (ret != -ENODATA)
        return ret;
    ret = -EPERM;
    f = filp_open("/run/hi1103-wifi-bt/bt.pair", O_RDONLY | O_NOFOLLOW | O_NONBLOCK, 0);
    if (IS_ERR(f))
        return PTR_ERR(f);
    inode = file_inode(f);
    if (!S_ISREG(inode->i_mode) || !uid_eq(inode->i_uid, GLOBAL_ROOT_UID) ||
        (inode->i_mode & 0077) || i_size_read(inode) != sizeof(pair))
        goto done;
    n = kernel_read(f, pair, sizeof(pair), &pos);
validate:
    ret = -EBADMSG;
    if (n != sizeof(pair) || w510_eeprom((u8 *)"MACWLAN", 0, wlan, sizeof(wlan)) ||
        memcmp(pair, wlan, 12) || hex2bin(wifi, wlan, 6) ||
        hex2bin(raw, pair + 12, 6) || !is_valid_ether_addr(raw) ||
        !memcmp(wifi, raw, 6))
        goto done;
    for (int i = 0; i < 6; i++)
        bdaddr[i] = raw[5-i];
    smp_store_release(&addr_ok, true);
    ret = 0;
done:
    if (f)
        filp_close(f, NULL);
    memzero_explicit(pair, sizeof(pair));
    return ret;
}

int w510_bt_addr_copy(u8 *out)
{
    if (!smp_load_acquire(&addr_ok))
        return -ENODATA;
    memcpy(out, bdaddr, sizeof(bdaddr));
    return 0;
}

bool w510_spi_ready(void)
{
    return smp_load_acquire(&active);
}

/* ACPI supplies no UART child. Add only to our own controller during
 * device_add(), before serdev checks whether a client exists. */
static int w510_new_serial(struct notifier_block *nb, unsigned long ev, void *data)
{
    struct serdev_controller *ctrl = bridge_ctrl;
    struct serdev_device *s;
    int ret;

    if (ev != BUS_NOTIFY_ADD_DEVICE || !ctrl || data != &ctrl->dev ||
        child || ctrl->serdev)
        return NOTIFY_DONE;
    s = serdev_device_alloc(ctrl);
    if (!s)
        return NOTIFY_DONE;
    ret = serdev_device_add(s);
    if (ret) {
        serdev_device_put(s);
        return NOTIFY_DONE;
    }
    get_device(&s->dev);
    child = s;
    return NOTIFY_OK;
}
static struct notifier_block serial_nb = { .notifier_call = w510_new_serial };

static int w510_probe_port(struct spi_device *spi)
{
    struct device *dev = &spi->dev;
    const struct bus_type *bus = w510_serial_bus();
#ifndef W510_LOCAL_SC
    struct regmap_config cfg = sc16is7xx_regcfg;
    struct regmap *maps[SC16IS7XX_MAX_PORTS] = {};
#endif
    struct acpi_device *adev = ACPI_COMPANION(dev);
    u32 hz;
    int ret;

    if (!bus || !adev || strcmp(dev_name(dev), "spi-SC16IS750:01") ||
        !acpi_dev_hid_uid_match(adev, "SC16IS750", NULL) ||
        spi_get_chipselect(spi, 0) != 1 || (spi->mode & SPI_MODE_X_MASK) ||
        spi->max_speed_hz != 4000000 || spi->irq <= 0 ||
        device_property_read_u32(dev, "clock-frequency", &hz) || hz != 64000000)
        return -ENODEV;
    spi->bits_per_word = 8;
    ret = spi_setup(spi);
    if (ret)
        return ret;
#ifdef W510_LOCAL_SC
    ret = w510_sc_add(spi);
#else
    cfg.name = sc16is7xx_regmap_name(0);
    cfg.read_flag_mask = BIT(7) | sc16is7xx_regmap_port_mask(0);
    cfg.write_flag_mask = sc16is7xx_regmap_port_mask(0);
    maps[0] = devm_regmap_init_spi(spi, &cfg);
    if (IS_ERR(maps[0]))
        return PTR_ERR(maps[0]);

    ret = sc16is7xx_probe(dev, &sc16is750_devtype, maps, spi->irq);
#endif
    if (ret)
        return ret;
    bridge_ctrl = w510_tty_alloc(dev);
    if (IS_ERR(bridge_ctrl)) {
        ret = PTR_ERR(bridge_ctrl);
        bridge_ctrl = NULL;
        goto remove_port;
    }
    ret = bus_register_notifier(bus, &serial_nb);
    if (ret)
        goto put_ctrl;
    ret = serdev_controller_add(bridge_ctrl);
    bus_unregister_notifier(bus, &serial_nb);
    if (ret) {
        dev_err(dev, "W510 serdev controller add failed: %d\n", ret);
        goto put_ctrl;
    }
    if (!child || !device_is_registered(&child->dev) || child->dev.driver) {
        ret = -ENODEV;
        goto remove_ctrl;
    }
    ret = w510_uart_attach(child);
    if (ret)
        goto remove_ctrl;
    smp_store_release(&active, true);
    dev_info(dev, "W510 BUART bridge ready via " W510_TTY_NAME ", HCI still off, IRQ %d\n", spi->irq);
    return 0;
remove_ctrl:
    serdev_controller_remove(bridge_ctrl);
put_ctrl:
    if (child) {
        serdev_device_put(child);
        child = NULL;
    }
    serdev_controller_put(bridge_ctrl);
    bridge_ctrl = NULL;
remove_port:
    sc16is7xx_remove(dev);
    return ret;
}

static bool probe_armed;
static int w510_spi_probe(struct spi_device *spi)
{
    if (!probe_armed || strcmp(dev_name(&spi->dev), "spi-SC16IS750:01"))
        return -ENODEV;
    probe_armed = false;
    probe_result = w510_probe_port(spi);
    if (probe_result)
        dev_err(&spi->dev, "W510 BUART bridge failed: %d, IRQ %d\n", probe_result, spi->irq);
    return probe_result == -EPROBE_DEFER ? -ENODEV : probe_result;
}

static void w510_spi_remove(struct spi_device *spi)
{
    smp_store_release(&active, false);
    w510_uart_detach(child);
    serdev_controller_remove(bridge_ctrl);
    serdev_controller_put(bridge_ctrl);
    bridge_ctrl = NULL;
    sc16is7xx_remove(&spi->dev);
    serdev_device_put(child);
    child = NULL;
}

/* Deliberately no MODULE_DEVICE_TABLE or boot alias for this SPI driver. */
static const struct acpi_device_id spi_acpi[] = { { "SC16IS750", 0 }, {} };
static struct spi_driver bridge_driver = {
    .driver = {
        .name = "w510-buart",
        .acpi_match_table = spi_acpi,
        .probe_type = PROBE_FORCE_SYNCHRONOUS,
        .suppress_bind_attrs = true,
    },
    .probe = w510_spi_probe,
    .remove = w510_spi_remove,
};

int w510_spi_start(void)
{
    int ret;
    if (!dmi_match(DMI_PRODUCT_NAME, "HUAWEIPGU-WBY0"))
        return -ENODEV;
    probe_armed = true;
    ret = spi_register_driver(&bridge_driver);
    probe_armed = false;
    if (ret)
        return ret;
    if (probe_result)
        spi_unregister_driver(&bridge_driver);
    return probe_result;
}
#ifndef W510_LOCAL_SC
#ifdef W510_TOKEN_NS
MODULE_IMPORT_NS(SERIAL_NXP_SC16IS7XX);
#else
MODULE_IMPORT_NS("SERIAL_NXP_SC16IS7XX");
#endif
#endif
