/* SPDX-License-Identifier: GPL-2.0 */
#ifndef W510_BUART_H
#define W510_BUART_H
struct device;
struct spi_device;
#ifdef W510_LOCAL_SC
#define W510_TTY_NAME "ttyWSC0"
int w510_sc_add(struct spi_device *spi);
void w510_sc_del(struct device *dev);
#else
#define W510_TTY_NAME "ttySC0"
#endif
struct serdev_device;
struct bus_type;
struct device;
struct serdev_controller *w510_tty_alloc(struct device *host);
const struct bus_type *w510_serial_bus(void);
int w510_uart_attach(struct serdev_device *);
void w510_uart_detach(struct serdev_device *);
int w510_spi_start(void);
bool w510_spi_ready(void);
int w510_cached_pair(unsigned char *pair);
int w510_bt_addr_load(void);
int w510_bt_addr_copy(unsigned char *out);
void w510_bt_abort(void);
bool w510_bt_allowed(void);
#endif
