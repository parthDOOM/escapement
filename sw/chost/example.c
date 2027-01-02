/* Sends "Host" through the chip with the image of `esc header my-uart --name my_uart --out my_uart.h`. The frames go over three
 * output pins and one input; replace pin_write, pin_read and the two waits by your board's, or the whole of exchange() by its SPI
 * driver (mode 0, highest bit first, both directions in one buffer). */
#include "escapement.h"
#include "my_uart.h"

enum pin { CS_N, SCK, MOSI, MISO };
extern void pin_write(enum pin p, int level);
extern int pin_read(enum pin p);
extern void wait_ns(unsigned ns);
extern void wait_ms(unsigned ms);

#define HALF_NS 200   /* half an SCK period: at least 4 of the chip's clock periods, 160 ns at 25 MHz */

static int exchange(void *user, uint8_t *buf, size_t n)
{
    (void)user;
    pin_write(CS_N, 0);
    wait_ns(HALF_NS);
    for (size_t i = 0; i < n; i++) {
        uint8_t out = buf[i], in = 0;
        for (int bit = 7; bit >= 0; bit--) {
            pin_write(MOSI, out >> bit & 1);
            wait_ns(HALF_NS);
            in = (uint8_t)(in << 1 | (pin_read(MISO) & 1));
            pin_write(SCK, 1);
            wait_ns(HALF_NS);
            pin_write(SCK, 0);
        }
        buf[i] = in;
    }
    wait_ns(HALF_NS);
    pin_write(CS_N, 1);
    wait_ns(HALF_NS);
    return 0;
}

esc_result send_host(void)
{
    static uint8_t buf[ESC_BUFFER(16)];
    esc_host chip;
    esc_result r;
    if ((r = esc_open(&chip, exchange, NULL, buf, sizeof buf)) || (r = esc_load(&chip, &my_uart, 25000000)) || (r = esc_start(&chip)))
        return r;
    for (const char *p = "Host"; *p; p++) {
        int tries = 100;                            /* the chip sends a byte in 87 us */
        while ((r = esc_push(&chip, 0, (uint8_t)*p)) == ESC_FULL && --tries)
            wait_ms(1);
        if (r)
            return r;
    }
    return ESC_OK;
}
