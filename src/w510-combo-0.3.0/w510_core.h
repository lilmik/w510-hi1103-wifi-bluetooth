/* SPDX-License-Identifier: GPL-2.0 */
/* Shared by Kbuild and the offline fault-injection tests. The caller serializes
 * notifications and transitions, and supplies one dedicated PCIe endpoint. */
#ifndef W510_CORE_H
#define W510_CORE_H
enum w510_state { W510_UP, W510_DOWN, W510_FAULT };
enum w510_op { W510_OFF = 0, W510_ON = 1, W510_OFF_NO_MSG = 2 };
typedef int (*w510_cb)(void *);
struct w510_port {
    enum w510_state state;
    w510_cb on, off;
    void *arg;
};

static int pci_power_notify_register(struct w510_port *port, w510_cb on,
                                      w510_cb off, void *arg)
{
    if (!on && !off && arg)
        return -EINVAL;
    port->on = on;
    port->off = off;
    port->arg = arg;
    return 0;
}

struct w510_ops {
    int (*quiesce)(void *dev);
    int (*wait_link)(void *dev);
};

static int pci_rp_power_ctrl(struct w510_port *port, int op,
                             const struct w510_ops *ops, void *dev)
{
    bool up = op == W510_ON;
    w510_cb cb = up ? port->on : port->off;
    int ret;

    if (op != W510_ON && op != W510_OFF && op != W510_OFF_NO_MSG)
        return -EINVAL;
    if (port->state == W510_FAULT)
        return -EIO;
    if (port->state == (up ? W510_UP : W510_DOWN))
        return 0;
    if (!cb)
        return -ENXIO;
    if (!up) {
        ret = ops->quiesce(dev);
        if (ret)
            goto fault;
    }
    ret = cb(port->arg);
    if (ret)
        goto fault;
    if (up) {
        ret = ops->wait_link(dev);
        if (ret)
            goto fault;
    }
    port->state = up ? W510_UP : W510_DOWN;
    return 0;
fault:
    /* A failed transition may leave the rail or DMA in an unknown state. */
    port->state = W510_FAULT;
    return ret < 0 ? ret : -EIO;
}

#define W510_WLAN_LEN 0x600u /* last vendor record at 0x580, 128 bytes */
#define W510_MAC_LEN 12u    /* hex ASCII, no separators */
struct w510_cal {
    unsigned char wlan[W510_WLAN_LEN], mac[W510_MAC_LEN];
    bool valid;
};

static int DrvEepromRead(const struct w510_cal *cal, const char *part,
                         unsigned int off, char *buf, unsigned int len)
{
    const unsigned char *data;
    unsigned int size;

    if (!part || !buf || !len || len > 128)
        return -EINVAL;
    if (!strcmp(part, "WLAN")) {
        data = cal->wlan;
        size = sizeof(cal->wlan);
    } else if (!strcmp(part, "MACWLAN")) {
        data = cal->mac;
        size = sizeof(cal->mac);
    } else {
        return -ENOENT;
    }
    if (off >= size || len > size - off)
        return -ERANGE;
    if (!cal->valid)
        return -ENODATA;
    memcpy(buf, data + off, len);
    return 0;
}

typedef int (*w510_reader)(void *, unsigned int, size_t, void *);
static int w510_read_cal(struct w510_cal *cal, w510_reader readfn, void *dev,
                         unsigned int wlan, unsigned int mac)
{
    unsigned int i;
    int ret;
    unsigned char addr[6];

    cal->valid = false;
    if (wlan > UINT_MAX - W510_WLAN_LEN || mac > UINT_MAX - W510_MAC_LEN ||
        (wlan < mac + W510_MAC_LEN && mac < wlan + W510_WLAN_LEN))
        return -EINVAL;
    for (i = 0; i < W510_WLAN_LEN; i += 128) {
        ret = readfn(dev, wlan + i, 128, cal->wlan + i);
        if (ret != 128)
            return ret < 0 ? ret : -EIO;
    }
    ret = readfn(dev, mac, W510_MAC_LEN, cal->mac);
    if (ret != W510_MAC_LEN)
        return ret < 0 ? ret : -EIO;
    /* Reject a blank, incorrectly mapped or unrelated chip. These are
     * format checks, not proof of RF calibration for this specific board. */
    if (memcmp(cal->wlan, "pa2ga0=", 7) ||
        memcmp(cal->wlan + 0x100, "pa2gccka0=", sizeof("pa2gccka0=")-1))
        return -EBADMSG;
    if (hex2bin(addr, (const char *)cal->mac, sizeof(addr)) ||
        !is_valid_ether_addr(addr))
        return -EBADMSG;
    cal->valid = true;
    return 0;
}

/* Host-only snapshot, no EEPROM padding or unknown partitions. */
#define W510_IMAGE_LEN (W510_WLAN_LEN + W510_MAC_LEN)
static inline int w510_snapshot_read(void *ctx, unsigned int off, size_t len, void *buf)
{
    if (off > W510_IMAGE_LEN || len > W510_IMAGE_LEN - off)
        return -ERANGE;
    memcpy(buf, (unsigned char *)ctx + off, len);
    return (int)len;
}
static inline int w510_load_snapshot(struct w510_cal *dst, void *image, size_t len)
{
    if (!image || len != W510_IMAGE_LEN) {
        dst->valid = false;
        return -EINVAL;
    }
    return w510_read_cal(dst, w510_snapshot_read, image, 0, W510_WLAN_LEN);
}
#endif
