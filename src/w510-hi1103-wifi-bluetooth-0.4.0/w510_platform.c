// SPDX-License-Identifier: GPL-2.0
/* W510 / PGU-WBY0 only. Boot firmware enumerates the endpoint. The board
 * callbacks drive WLAN_EN. Keep the upstream port active, never reset the
 * bridge, and leave PCI config save/restore to the vendor EDMA driver. */
#include <linux/module.h>
#include <linux/hex.h>
#include <linux/pci.h>
#include <linux/pm_runtime.h>
#include <linux/acpi.h>
#include <linux/dmi.h>
#include <linux/nvmem-consumer.h>
#include <linux/etherdevice.h>
#include <linux/delay.h>
#include <linux/fs.h>
#include <linux/i2c.h>
#include "w510_core.h"
#include "w510_phy.h"
#include "w510_ring.h"
#include "w510_buart.h"

static DEFINE_MUTEX(port_lock);
static struct pci_dev *endpoint;
static struct w510_port port;
static struct w510_cal cal;
static bool enable;
static bool use_snapshot;
module_param_named(w510_snapshot, use_snapshot, bool, 0400);
MODULE_PARM_DESC(w510_snapshot, "Use local W510 calibration snapshot (off by default)");
static char *store;
static unsigned int wlan_base = UINT_MAX, mac_base = UINT_MAX;
module_param_named(w510_enable, enable, bool, 0400);
module_param_named(w510_nvmem, store, charp, 0400);
module_param_named(w510_wlan_base, wlan_base, uint, 0400);
module_param_named(w510_mac_base, mac_base, uint, 0400);
MODULE_PARM_DESC(w510_enable, "Experimental W510 board power control (off by default)");
MODULE_PARM_DESC(w510_nvmem, "Confirmed WLAN NVMEM device name, never guessed");
MODULE_PARM_DESC(w510_wlan_base, "Confirmed WLAN calibration byte offset");
MODULE_PARM_DESC(w510_mac_base, "Confirmed MACWLAN ASCII byte offset");

static int match_store(struct device *dev, const void *name)
{
    return !strcmp(dev_name(dev), name);
}

static int read_store(void *nvmem, unsigned int offset, size_t n, void *buf)
{
    return nvmem_device_read(nvmem, offset, n, buf);
}

static int load_local_snapshot(void)
{
    struct file *file;
    struct inode *inode;
    loff_t pos = 0;
    void *data;
    ssize_t n;
    int ret = -EPERM;

    file = filp_open("/run/hi1103-wifi-bt/calibration.bin",
                     O_RDONLY | O_NOFOLLOW | O_NONBLOCK, 0);
    if (IS_ERR(file))
        return PTR_ERR(file);
    inode = file_inode(file);
    if (!S_ISREG(inode->i_mode) || !uid_eq(inode->i_uid, GLOBAL_ROOT_UID) ||
        (inode->i_mode & 0077) || i_size_read(inode) != W510_IMAGE_LEN)
        goto out;
    data = kmalloc(W510_IMAGE_LEN, GFP_KERNEL);
    if (!data) {
        ret = -ENOMEM;
        goto out;
    }
    n = kernel_read(file, data, W510_IMAGE_LEN, &pos);
    ret = n < 0 ? (int)n : w510_load_snapshot(&cal, data, n);
    kfree_sensitive(data);
out:
    filp_close(file, NULL);
    return ret;
}

static unsigned char radio_bt[12];
static bool from_eeprom;

int w510_cached_pair(unsigned char *pair)
{
    if (!from_eeprom)
        return -ENODATA;
    if (!cal.valid)
        return -EBADMSG;
    memcpy(pair, cal.mac, 12);
    memcpy(pair + 12, radio_bt, 12);
    return 0;
}

static int read_live_board(void)
{
    struct acpi_device *adev;
    struct i2c_adapter *adap;
    struct i2c_client *client;
    struct device *parent;
    acpi_handle handle;
    u8 *ring, *block;
    unsigned int off, pos = 0;
    int ret;

    if (ACPI_FAILURE(acpi_get_handle(NULL, "\\_SB_.I2C1", &handle)))
        return -ENODEV;
    adev = acpi_fetch_acpi_dev(handle);
    if (!adev || strcmp(acpi_device_hid(adev), "HISI02A2"))
        return -ENODEV;
    adap = i2c_get_adapter_by_fwnode(acpi_fwnode_handle(adev));
    if (!adap)
        return -ENODEV;
    parent = adap->dev.parent;
    ret = -ENODEV;
    if (!parent || strcmp(dev_name(parent), "HISI02A2:01") ||
        ACPI_HANDLE(parent) != handle ||
        !i2c_check_functionality(adap, I2C_FUNC_I2C))
        goto put;
    client = i2c_new_dummy_device(adap, 0x54);
    if (IS_ERR(client)) {
        ret = PTR_ERR(client);
        goto put;
    }
    /* A kmalloc buffer is suitable even for adapters using DMA. */
    ret = -ENOMEM;
    ring = kvzalloc(W510_SPACE, GFP_KERNEL);
    block = kmalloc(W510_CHUNK, GFP_KERNEL);
    if (!ring || !block)
        goto done;
    for (off = 0; off <= W510_RING; off += W510_CHUNK) {
        ret = i2c_master_recv(client, (char *)block, W510_CHUNK);
        if (ret != W510_CHUNK) {
            if (ret >= 0)
                ret = -EIO;
            goto done;
        }
        memcpy(ring + off, block, W510_CHUNK);
    }
    ret = w510_find_record(ring, &pos);
    if (ret)
        goto done;
    memcpy(cal.wlan, ring + pos, sizeof(cal.wlan));
    memcpy(cal.mac, ring + pos + W510_WLAN_OFF, sizeof(cal.mac));
    memcpy(radio_bt, ring + pos + W510_BT_OFF, sizeof(radio_bt));
    cal.valid = true;
    from_eeprom = true;
    pr_info("W510 EEPROM I2C1: validated WLAN, MACWLAN and MACBT in memory\n");
done:
    kfree_sensitive(block);
    if (ring) {
        memzero_explicit(ring, W510_SPACE);
        kvfree(ring);
    }
    i2c_unregister_device(client);
put:
    i2c_put_adapter(adap);
    return ret;
}

static int load_calibration(void)
{
    struct nvmem_device *nv;
    int ret;

    if (use_snapshot) {
        if (store || wlan_base != UINT_MAX || mac_base != UINT_MAX)
            return -EINVAL;
        return load_local_snapshot();
    }
    if (!store && wlan_base == UINT_MAX && mac_base == UINT_MAX)
        return read_live_board();
    if (!store || !*store || wlan_base == UINT_MAX || mac_base == UINT_MAX)
        return -ENODATA;
    nv = nvmem_device_find(store, match_store);
    if (IS_ERR_OR_NULL(nv))
        return nv ? PTR_ERR(nv) : -ENODEV;
    ret = w510_read_cal(&cal, read_store, nv, wlan_base, mac_base);
    nvmem_device_put(nv);
    return ret;
}

/* Use the validated board identity, never a randomized interface address. */
int w510_phy_address(unsigned char *out)
{
    u8 mac[ETH_ALEN];

    if (!cal.valid || hex2bin(mac, (const char *)cal.mac, ETH_ALEN) ||
        !is_valid_ether_addr(mac))
        return -ENODATA;
    memcpy(out, mac, ETH_ALEN);
    return 0;
}

int w510_eeprom(u8 *part, u32 off, char *buf, u32 len)
{
    return DrvEepromRead(&cal, (const char *)part, off, buf, len);
}

static int quiesce(void *dev)
{
    struct pci_dev *ep = dev;
    u16 cmd;
    if (pci_dev_is_disconnected(ep))
        return -ENODEV;
    pci_clear_master(ep);
    if (pci_read_config_word(ep, PCI_COMMAND, &cmd) || (cmd & PCI_COMMAND_MASTER))
        return -EIO;
    return pci_wait_for_pending_transaction(ep) ? 0 : -ETIMEDOUT;
}

static int wait_endpoint(void *dev)
{
    struct pci_dev *ep = dev;
    struct pci_dev *rp = pci_upstream_bridge(ep);
    unsigned long deadline = jiffies + msecs_to_jiffies(1200);
    u16 status;
    u32 id;

    /* Avoid configuration cycles while the link is training. */
    msleep(100);
    do {
        if (pci_dev_is_disconnected(ep))
            return -ENODEV;
        if (!pcie_capability_read_word(rp, PCI_EXP_LNKSTA, &status) &&
            status != 0xffff && (status & PCI_EXP_LNKSTA_NLW) &&
            !(status & PCI_EXP_LNKSTA_LT) &&
            (!rp->link_active_reporting || (status & PCI_EXP_LNKSTA_DLLLA)) &&
            !pci_read_config_dword(ep, PCI_VENDOR_ID, &id) &&
            id == 0x110319e5)
            return 0;
        msleep(20);
    } while (time_before(jiffies, deadline));
    return -ETIMEDOUT;
}

static const struct w510_ops ops = {
    .quiesce = quiesce, .wait_link = wait_endpoint,
};

bool w510_endpoint_matches(struct pci_dev *pdev)
{
    return pdev && pdev == endpoint;
}

int w510_notify(struct pci_dev *pdev, int (*on)(void *), int (*off)(void *), void *arg)
{
    int ret;
    mutex_lock(&port_lock);
    ret = (pdev && pdev == endpoint) ?
        pci_power_notify_register(&port, on, off, arg) : -ENODEV;
    mutex_unlock(&port_lock);
    return ret;
}

int w510_power(struct pci_dev *pdev, int op)
{
    struct pci_dev *rp;
    int ret = -ENODEV;

    mutex_lock(&port_lock);
    if (!pdev || pdev != endpoint || !enable)
        goto out;
    rp = pci_upstream_bridge(pdev);
    if (!rp || pci_dev_is_disconnected(rp))
        goto out;
    ret = pm_runtime_resume_and_get(&rp->dev);
    if (ret < 0)
        goto out;
    ret = pci_rp_power_ctrl(&port, op, &ops, pdev);
    pm_runtime_put(&rp->dev);
out:
    mutex_unlock(&port_lock);
    return ret;
}

void w510_release(void)
{
    pci_dev_put(endpoint);
    endpoint = NULL;
    from_eeprom = false;
    memzero_explicit(radio_bt, sizeof(radio_bt));
    memzero_explicit(&cal, sizeof(cal));
}

static int check_files(void)
{
    static const char * const names[] = {
        "board.ini", "wifi_cfg", "bfgx_cfg", "bfgx_and_wifi_cfg",
        "WL_ITCM.bin", "PLAT_RAM_EXCEPTION.bin", "VECTORS.bin", "RAM_VECTOR.bin",
    };
    char path[128];
    int i;

    for (i = 0; i < ARRAY_SIZE(names); i++) {
        struct file *file;
        struct inode *inode;
        bool ok;
        snprintf(path, sizeof(path), "/run/hi1103-wifi-bt/%s", names[i]);
        file = filp_open(path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK, 0);
        if (IS_ERR(file))
            return PTR_ERR(file);
        inode = file_inode(file);
        ok = S_ISREG(inode->i_mode) && uid_eq(inode->i_uid, GLOBAL_ROOT_UID) &&
             !(inode->i_mode & 0022) && i_size_read(inode) > 0;
        filp_close(file, NULL);
        if (!ok)
            return -EPERM;
    }
    return 0;
}

int w510_prepare(void)
{
    struct pci_dev *rp;
    int ret = -ENODEV;

    if (!enable || !dmi_match(DMI_PRODUCT_NAME, "HUAWEIPGU-WBY0") ||
        !acpi_dev_present("HISI1103", NULL, -1))
        return -ENODEV;
    endpoint = pci_get_domain_bus_and_slot(0, 4, PCI_DEVFN(0, 0));
    if (!endpoint)
        return -ENODEV;
    rp = pci_upstream_bridge(endpoint);
    if (!rp || rp->vendor != 0x19e5 || rp->device != 0xa120 ||
        rp->devfn != PCI_DEVFN(12, 0) || rp->bus->number != 0 ||
        endpoint->vendor != 0x19e5 || endpoint->device != 0x1103 ||
        endpoint->revision != 2 || endpoint->driver ||
        !list_is_singular(&endpoint->bus->devices))
        goto fail;
    ret = check_files();
    if (!ret)
        ret = load_calibration();
    if (!ret)
        ret = wait_endpoint(endpoint);
    if (!ret)
        return 0;
fail:
    pr_err("W510: preflight failed (%d), not starting Wi-Fi\n", ret);
    w510_release();
    return ret;
}
