// SPDX-License-Identifier: GPL-2.0
/*
 * Copyright (C) 2016-2017 Linaro Ltd., Rob Herring <robh@kernel.org>
 */
/* W510 adaptation of Linux 6.18.48 serdev-ttyport.c.
 * Deepin lacks CONFIG_SERIAL_DEV_CTRL_TTYPORT. Claim the registered TTY
 * exclusively, checking ancestry before allowing any UART operations. */
#include <linux/tty_flip.h>
#include <linux/kernel.h>
#include <linux/module.h>
#include "w510_buart.h"
#include <linux/serdev.h>
#include <linux/tty.h>
#include <linux/tty_driver.h>
#include <linux/poll.h>

/* One physical port. Never record HCI payloads or device addresses. */
static atomic64_t buart_rx = ATOMIC64_INIT(0);
static atomic64_t buart_tx = ATOMIC64_INIT(0);
static atomic_t buart_opens = ATOMIC_INIT(0);
static unsigned int last_requested, last_termios;

static int w510_stats_get(char *buf, const struct kernel_param *kp)
{
	return sysfs_emit(buf, "opens=%d tx_queued=%lld rx_seen=%lld requested=%u termios=%u\n",
			  atomic_read(&buart_opens), atomic64_read(&buart_tx),
			  atomic64_read(&buart_rx), READ_ONCE(last_requested),
			  READ_ONCE(last_termios));
}
static const struct kernel_param_ops w510_stats_ops = { .get = w510_stats_get };
module_param_cb(w510_buart_stats, &w510_stats_ops, NULL, 0444);

#define SERPORT_ACTIVE		1

struct serport {
	struct device *host;
	struct tty_port *port;
	struct tty_struct *tty;
	dev_t number;
	unsigned long flags;
};

/*
 * Callback functions from the tty port.
 */

static size_t ttyport_receive_buf(struct tty_port *port, const u8 *cp,
				  const u8 *fp, size_t count)
{
	struct serdev_controller *ctrl = port->client_data;
	struct serport *serport = serdev_controller_get_drvdata(ctrl);
	size_t ret;

	if (!test_bit(SERPORT_ACTIVE, &serport->flags))
		return 0;

	atomic64_add(count, &buart_rx);
	ret = serdev_controller_receive_buf(ctrl, cp, count);

	dev_WARN_ONCE(&ctrl->dev, ret > count,
				"receive_buf returns %zu (count = %zu)\n",
				ret, count);
	if (ret > count)
		return count;

	return ret;
}

static void ttyport_write_wakeup(struct tty_port *port)
{
	struct serdev_controller *ctrl = port->client_data;
	struct serport *serport = serdev_controller_get_drvdata(ctrl);
	struct tty_struct *tty;

	tty = tty_port_tty_get(port);
	if (!tty)
		return;

	if (test_and_clear_bit(TTY_DO_WRITE_WAKEUP, &tty->flags) &&
	    test_bit(SERPORT_ACTIVE, &serport->flags))
		serdev_controller_write_wakeup(ctrl);

	/* Wake up any tty_wait_until_sent() */
	wake_up_interruptible(&tty->write_wait);

	tty_kref_put(tty);
}

static const struct tty_port_client_operations client_ops = {
	.receive_buf = ttyport_receive_buf,
	.write_wakeup = ttyport_write_wakeup,
};

/*
 * Callback functions from the serdev core.
 */

#ifdef W510_TX_INT
static int
#else
static ssize_t
#endif
ttyport_write_buf(struct serdev_controller *ctrl, const u8 *data, size_t len)
{
	struct serport *serport = serdev_controller_get_drvdata(ctrl);
	struct tty_struct *tty = serport->tty;

	if (!test_bit(SERPORT_ACTIVE, &serport->flags))
		return 0;

	set_bit(TTY_DO_WRITE_WAKEUP, &tty->flags);
	ssize_t written = tty->ops->write(tty, data, len);
	if (written > 0)
		atomic64_add(written, &buart_tx);
	return written;
}

static void ttyport_write_flush(struct serdev_controller *ctrl)
{
	struct serport *serport = serdev_controller_get_drvdata(ctrl);
	struct tty_struct *tty = serport->tty;

	tty_driver_flush_buffer(tty);
}

static void w510_restore_port(struct serport *sp)
{
	struct tty_port *port = sp->port;

	tty_buffer_lock_exclusive(port);
	port->client_ops = &tty_port_default_client_ops;
	port->client_data = NULL;
	sp->tty = NULL;
	sp->port = NULL;
	tty_buffer_unlock_exclusive(port);
}

static int ttyport_open(struct serdev_controller *ctrl)
{
	struct serport *serport = serdev_controller_get_drvdata(ctrl);
	struct tty_struct *tty;
	struct ktermios ktermios;
	int ret;

	struct device *ancestor;
	struct tty_port *port;

	tty = tty_kopen_exclusive(serport->number);
	if (IS_ERR(tty))
		return PTR_ERR(tty);
	port = tty->port;
	for (ancestor = tty->dev; ancestor && ancestor != serport->host;
	     ancestor = ancestor->parent)
		;
	if (!ancestor || strcmp(tty->name, W510_TTY_NAME) || !port ||
	    !tty->ops->open || !tty->ops->close || !tty->ops->write) {
		ret = -ENODEV;
		goto err_unlock;
	}

	tty_buffer_lock_exclusive(port);
	if (port->client_data || port->client_ops != &tty_port_default_client_ops) {
		tty_buffer_unlock_exclusive(port);
		ret = -EBUSY;
		goto err_unlock;
	}
	serport->port = port;
	serport->tty = tty;
	port->client_data = ctrl;
	port->client_ops = &client_ops;
	tty_buffer_unlock_exclusive(port);

	ret = tty->ops->open(serport->tty, NULL);
	if (ret)
		goto err_close;

	tty_unlock(serport->tty);

	/* Bring the UART into a known 8 bits no parity hw fc state */
	ktermios = tty->termios;
	ktermios.c_iflag = 0;
	ktermios.c_oflag &= ~OPOST;
	ktermios.c_lflag &= ~(ECHO | ECHONL | ICANON | ISIG | IEXTEN);
	ktermios.c_cflag &= ~(CSIZE | PARENB | CSTOPB);
	ktermios.c_cflag |= CS8 | CREAD;
	ktermios.c_cflag |= CRTSCTS;
	/* Hangups are not supported so make sure to ignore carrier detect. */
	ktermios.c_cflag |= CLOCAL;
	tty_set_termios(tty, &ktermios);

	atomic_inc(&buart_opens);
	set_bit(SERPORT_ACTIVE, &serport->flags);

	return 0;

err_close:
	tty->ops->close(tty, NULL);
	w510_restore_port(serport);
err_unlock:
	tty_unlock(tty);
	tty_kclose(tty);

	return ret;
}

static void ttyport_close(struct serdev_controller *ctrl)
{
	struct serport *serport = serdev_controller_get_drvdata(ctrl);
	struct tty_struct *tty = serport->tty;

	clear_bit(SERPORT_ACTIVE, &serport->flags);

	tty_lock(tty);
	if (tty->ops->close)
		tty->ops->close(tty, NULL);
	w510_restore_port(serport);
	tty_unlock(tty);

	tty_kclose(tty);
}

static unsigned int ttyport_set_baudrate(struct serdev_controller *ctrl, unsigned int speed)
{
	struct serport *serport = serdev_controller_get_drvdata(ctrl);
	struct tty_struct *tty = serport->tty;
	struct ktermios ktermios = tty->termios;

	ktermios.c_cflag &= ~CBAUD;
	tty_termios_encode_baud_rate(&ktermios, speed, speed);

	/* tty_set_termios() return not checked as it is always 0 */
	tty_set_termios(tty, &ktermios);
	WRITE_ONCE(last_requested, speed);
	WRITE_ONCE(last_termios, tty_termios_baud_rate(&tty->termios));
	return READ_ONCE(last_termios);
}

static void ttyport_set_flow_control(struct serdev_controller *ctrl, bool enable)
{
	struct serport *serport = serdev_controller_get_drvdata(ctrl);
	struct tty_struct *tty = serport->tty;
	struct ktermios ktermios = tty->termios;

	if (enable)
		ktermios.c_cflag |= CRTSCTS;
	else
		ktermios.c_cflag &= ~CRTSCTS;

	tty_set_termios(tty, &ktermios);
}

static int ttyport_set_parity(struct serdev_controller *ctrl,
			      enum serdev_parity parity)
{
	struct serport *serport = serdev_controller_get_drvdata(ctrl);
	struct tty_struct *tty = serport->tty;
	struct ktermios ktermios = tty->termios;

	ktermios.c_cflag &= ~(PARENB | PARODD | CMSPAR);
	if (parity != SERDEV_PARITY_NONE) {
		ktermios.c_cflag |= PARENB;
		if (parity == SERDEV_PARITY_ODD)
			ktermios.c_cflag |= PARODD;
	}

	tty_set_termios(tty, &ktermios);

	if ((tty->termios.c_cflag & (PARENB | PARODD | CMSPAR)) !=
	    (ktermios.c_cflag & (PARENB | PARODD | CMSPAR)))
		return -EINVAL;

	return 0;
}

static void ttyport_wait_until_sent(struct serdev_controller *ctrl, long timeout)
{
	struct serport *serport = serdev_controller_get_drvdata(ctrl);
	struct tty_struct *tty = serport->tty;

	tty_wait_until_sent(tty, timeout);
}

static int ttyport_get_tiocm(struct serdev_controller *ctrl)
{
	struct serport *serport = serdev_controller_get_drvdata(ctrl);
	struct tty_struct *tty = serport->tty;

	if (!tty->ops->tiocmget)
		return -EOPNOTSUPP;

	return tty->ops->tiocmget(tty);
}

static int ttyport_set_tiocm(struct serdev_controller *ctrl, unsigned int set, unsigned int clear)
{
	struct serport *serport = serdev_controller_get_drvdata(ctrl);
	struct tty_struct *tty = serport->tty;

	if (!tty->ops->tiocmset)
		return -EOPNOTSUPP;

	return tty->ops->tiocmset(tty, set, clear);
}

static int ttyport_break_ctl(struct serdev_controller *ctrl, unsigned int break_state)
{
	struct serport *serport = serdev_controller_get_drvdata(ctrl);
	struct tty_struct *tty = serport->tty;

	if (!tty->ops->break_ctl)
		return -EOPNOTSUPP;

	return tty->ops->break_ctl(tty, break_state);
}

static const struct serdev_controller_ops ctrl_ops = {
	.write_buf = ttyport_write_buf,
	.write_flush = ttyport_write_flush,
	.open = ttyport_open,
	.close = ttyport_close,
	.set_flow_control = ttyport_set_flow_control,
	.set_parity = ttyport_set_parity,
	.set_baudrate = ttyport_set_baudrate,
	.wait_until_sent = ttyport_wait_until_sent,
	.get_tiocm = ttyport_get_tiocm,
	.set_tiocm = ttyport_set_tiocm,
	.break_ctl = ttyport_break_ctl,
};


struct serdev_controller *w510_tty_alloc(struct device *host)
{
	struct serdev_controller *ctrl;
	struct serport *sp;
	dev_t number;
	int ret;

	ret = tty_dev_name_to_number(W510_TTY_NAME, &number);
	if (ret)
		return ERR_PTR(ret);
	#ifdef W510_OLD_CTRL
	ctrl = serdev_controller_alloc(host, sizeof(*sp));
#else
	ctrl = serdev_controller_alloc(host, host, sizeof(*sp));
#endif
	if (!ctrl)
		return ERR_PTR(-ENOMEM);
	sp = serdev_controller_get_drvdata(ctrl);
	sp->host = host;
	sp->number = number;
	ctrl->ops = &ctrl_ops;
	return ctrl;
}
