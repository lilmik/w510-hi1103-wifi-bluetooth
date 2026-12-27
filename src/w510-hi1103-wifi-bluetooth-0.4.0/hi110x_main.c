// SPDX-License-Identifier: GPL-2.0
/*
 * HiSilicon Hi110x connectivity driver: module entry.
 *
 * The vendor code consists of a "plat" image (board/power/PCIe/firmware download/BFGX)
 * and a "wifi" image (hmac/wal/cfg80211), which the vendor kernel initialised from
 * userspace through /sys/hisys/boot/{plat,wifi} once /vendor was mounted. Here both
 * live in one module; initialisation runs from a work item once the firmware files
 * are reachable, or on demand through the same sysfs files (autoboot=0).
 */
#include <linux/module.h>
#include <linux/netdevice.h>
#include <linux/rtnetlink.h>
#include <net/cfg80211.h>
#include <net/net_namespace.h>
#include <linux/workqueue.h>
#include <linux/namei.h>
#include <linux/delay.h>
#include <linux/jiffies.h>

/* the vendor code renames its global symbols per chip family ("oneimage") */
#include "platform_oneimage_define.h"
#include "wlan_oneimage_define.h"

int32_t plat_sysfs_init(void);
void plat_sysfs_exit(void);
int32_t wifi_sysfs_init(void);
void wifi_sysfs_exit(void);
int32_t hi110x_boot_plat(void);
int32_t hi110x_boot_wifi(void);
int32_t hi110x_bluez_register(void);

#include "w510_buart.h"
extern int32_t g_wifi_init_flag, g_wifi_init_ret, g_plat_init_flag, g_plat_init_ret;
extern bool wlan_is_shutdown(void);
static bool bridge_started, hci_tried, hci_authorized;

void w510_bt_abort(void)
{
    WRITE_ONCE(hci_authorized, false);
}

bool w510_bt_allowed(void)
{
    return READ_ONCE(hci_authorized) && w510_spi_ready() && !wlan_is_shutdown();
}

/* No automatic activation, even when supplied on the insmod command line. */
static int w510_step(const char *arg, const struct kernel_param *kp)
{
    int ret;
    if (THIS_MODULE->state != MODULE_STATE_LIVE || !capable(CAP_SYS_ADMIN))
        return -EPERM;
    if (!READ_ONCE(g_plat_init_flag) || READ_ONCE(g_plat_init_ret) ||
        !READ_ONCE(g_wifi_init_flag) || READ_ONCE(g_wifi_init_ret) ||
        wlan_is_shutdown())
        return -EAGAIN;
    /* Never start the lab steps over a connected WLAN link. */
    {
        struct net_device *sta = NULL, *candidate;
        struct wireless_dev *wdev;
        /* Hi1103 keeps carrier asserted even when disassociated. */
        rtnl_lock();
        /* udev may assign a predictable name on another distribution. */
        for_each_netdev(&init_net, candidate) {
            wdev = candidate->ieee80211_ptr;
            if (!wdev || wdev->iftype != NL80211_IFTYPE_STATION)
                continue;
            if (sta) {
                rtnl_unlock();
                return -EBUSY;
            }
            sta = candidate;
        }
        wdev = sta ? sta->ieee80211_ptr : NULL;
        ret = -ENODEV;
        if (wdev) {
            wiphy_lock(wdev->wiphy);
            ret = netif_running(sta) && wdev->iftype == NL80211_IFTYPE_STATION &&
                  !wdev->connected && !wdev->conn &&
                  (!netif_carrier_ok(sta) || sta->operstate == IF_OPER_DORMANT)
                  ? 0 : -EBUSY;
            wiphy_unlock(wdev->wiphy);
        }
        rtnl_unlock();
        if (ret)
            return ret;
    }
    if (sysfs_streq(arg, "bridge")) {
        if (bridge_started)
            return -EALREADY;
        bridge_started = true;
        return w510_spi_start();
    }
    if (!sysfs_streq(arg, "hci"))
        return -EINVAL;
    if (!bridge_started || !w510_spi_ready())
        return -ENODEV;
    if (hci_tried)
        return -EALREADY;
    ret = w510_bt_addr_load();
    if (ret)
        return ret;
    hci_tried = true;
    WRITE_ONCE(hci_authorized, true);
    ret = hi110x_bluez_register();
    if (ret)
        WRITE_ONCE(hci_authorized, false);
    return ret;
}

static const struct kernel_param_ops w510_ops_bt = { .set = w510_step };
module_param_cb(w510_bt_step, &w510_ops_bt, NULL, 0200);
MODULE_PARM_DESC(w510_bt_step, "Explicit one-shot stages: bridge then hci");
static bool autoboot;
module_param(autoboot, bool, 0444);
MODULE_PARM_DESC(autoboot, "Bring up platform and WiFi automatically once the temporary files are available");

static unsigned int fw_wait = 120;
module_param(fw_wait, uint, 0444);
MODULE_PARM_DESC(fw_wait, "Seconds to wait for the firmware directory (autoboot)");

#define HI110X_FW_PROBE_PATH "/run/hi1103-wifi-bt/wifi_cfg"

static struct delayed_work hi110x_boot_work;
static unsigned long hi110x_boot_deadline;

static bool hi110x_fw_present(void)
{
	struct path p;

	if (kern_path(HI110X_FW_PROBE_PATH, LOOKUP_FOLLOW, &p))
		return false;
	path_put(&p);
	return true;
}

static void hi110x_boot_fn(struct work_struct *work)
{
	int ret;

	if (!hi110x_fw_present()) {
		if (time_before(jiffies, hi110x_boot_deadline)) {
			schedule_delayed_work(&hi110x_boot_work, HZ);
			return;
		}
		pr_err("hi110x: %s not found, giving up autoboot\n", HI110X_FW_PROBE_PATH);
		return;
	}

	ret = hi110x_boot_plat();
	if (ret) {
		pr_err("hi110x: platform init failed: %d\n", ret);
		return;
	}
	ret = hi110x_boot_wifi();
	if (ret)
		pr_err("hi110x: wifi init failed: %d\n", ret);

	
}

int w510_prepare(void);
void w510_release(void);
static int __init hi110x_module_init(void)
{
	int ret;

	ret = w510_prepare();
	if (ret)
		return ret;
	ret = plat_sysfs_init();
	if (ret) {
		w510_release();
		return ret;
	}
	ret = wifi_sysfs_init();
	if (ret) {
		plat_sysfs_exit();
		w510_release();
		return ret;
	}

	INIT_DELAYED_WORK(&hi110x_boot_work, hi110x_boot_fn);
	if (autoboot) {
		hi110x_boot_deadline = jiffies + fw_wait * HZ;
		schedule_delayed_work(&hi110x_boot_work, 0);
	}
	return 0;
}
module_init(hi110x_module_init);

/*
 * The vendor code has no complete teardown path (it was always built in), so the
 * module cannot be unloaded.
 */

MODULE_DESCRIPTION("Huawei W510 HiSilicon Hi1103 Wi-Fi and Bluetooth");
MODULE_LICENSE("GPL");
MODULE_VERSION("0.4.0");
