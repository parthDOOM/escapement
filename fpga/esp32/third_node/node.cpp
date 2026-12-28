// The third CAN node: can2040 on the second Pico, from RAM. RX and an open-drain copy of TX on one pin, or a transceiver.
// It acknowledges every frame, checks the frames of two senders against their sequences, and can send a third one.
//   open KBPS SEED0 SEED1     frames whose identifiers end in 0 and 1 come from these sequences      tx SEED N    its own, ending in 2      stat      id
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include "pico/stdlib.h"
#include "pico/multicore.h"
#include "pico/util/queue.h"
#include "hardware/pio.h"
#include "hardware/clocks.h"
#include "hardware/irq.h"
extern "C" {
#include "can2040.h"
}
#include "logic.h"
#define BUS 2                                                     // GP2, pin 4: the wire
#define TXO 10                                                    // GP10: can2040's push-pull TX, nothing connected
static struct can2040 cb; static queue_t q; static volatile uint32_t lost, sent, errs, kbps; static CanCheck chk[2]; static uint32_t got, other, crc_n; static uint32_t txSeed, txN, txI;
static void onCan(struct can2040 *, uint32_t what, struct can2040_msg *m) {
  if (what == CAN2040_NOTIFY_RX) { if (!queue_try_add(&q, m)) lost = lost + 1; } else if (what == CAN2040_NOTIFY_TX) sent = sent + 1; else errs = errs + 1;
}
static void onPio() { can2040_pio_irq_handler(&cb); }
static void core1() {                                             // the interrupt runs on this core alone
  uint32_t k = multicore_fifo_pop_blocking();
  can2040_setup(&cb, 0); can2040_callback_config(&cb, onCan);
  irq_set_exclusive_handler(PIO0_IRQ_0, onPio); irq_set_priority(PIO0_IRQ_0, 0); irq_set_enabled(PIO0_IRQ_0, true);
  can2040_start(&cb, clock_get_hz(clk_sys), k * 1000, BUS, TXO);
  gpio_set_function(BUS, GPIO_FUNC_PIO1); gpio_disable_pulls(BUS);  // the output half of the pin belongs to the copier; every PIO still reads it
  multicore_fifo_push_blocking(1);
  for (;;) __wfi();
}
static void copier() {                                            // pin direction = not TX: low or released
  static const uint16_t code[] = {(uint16_t)pio_encode_mov_not(pio_osr, pio_pins), (uint16_t)pio_encode_out(pio_pindirs, 1)};
  static const pio_program_t prog = {code, 2, -1, 0};
  uint o = pio_add_program(pio1, &prog); pio_sm_config c = pio_get_default_sm_config();
  sm_config_set_in_pins(&c, TXO); sm_config_set_out_pins(&c, BUS, 1); sm_config_set_set_pins(&c, BUS, 1); sm_config_set_out_shift(&c, true, false, 32); sm_config_set_wrap(&c, o, o + 1);
  pio_sm_init(pio1, 0, o, &c); pio_sm_set_pins_with_mask(pio1, 0, 0, 1u << BUS); pio_sm_set_pindirs_with_mask(pio1, 0, 0, 1u << BUS); pio_sm_set_enabled(pio1, 0, true);
}
static void take() {
  struct can2040_msg m;
  while (queue_try_remove(&q, &m)) {
    got++; Can c; memset(&c, 0, sizeof c); c.ext = m.id >> 31; c.id = m.id & (c.ext ? 0x1FFFFFFFu : 0x7FFu); c.dlc = m.id >> 30 & 1 ? 0x80 : m.dlc; memcpy(c.d, m.data, 8); for (int k = c.dlc; k < 8; k++) c.d[k] = 0;
    uint32_t w = c.id & 3; if (w < 2) { int r = chk[w].take(c); if (r && chk[w].missed + chk[w].twice + chk[w].wrong < 20) printf("{\"ev\":\"node\",\"from\":%lu,\"what\":%d,\"id\":\"%lx\",\"next\":%lu}\n", w, r, c.id, chk[w].next); } else other++;
  }
}
static void feed() {
  while (txI < txN && can2040_check_transmit(&cb)) {
    Can c = canFrame(txSeed, txI, 4); struct can2040_msg m; m.id = c.id; m.dlc = c.dlc; memcpy(m.data, c.d, 8); if (can2040_transmit(&cb, &m) < 0) break; txI++;
  }
}
static void stat() {
  struct can2040_stats s = {}; if (kbps) can2040_get_statistics(&cb, &s);
  printf("{\"job\":\"node\",\"kbps\":%lu,\"got\":%lu,\"a\":[%lu,%lu,%lu,%lu],\"b\":[%lu,%lu,%lu,%lu],\"other\":%lu,\"lost_here\":%lu,\"sent\":%lu,\"rx_total\":%lu,\"tx_total\":%lu,\"tx_attempt\":%lu,\"parse_error\":%lu,\"level\":%d}\n", kbps, got,
         chk[0].good, chk[0].missed, chk[0].twice, chk[0].wrong, chk[1].good, chk[1].missed, chk[1].twice, chk[1].wrong, other, lost, sent, s.rx_total, s.tx_total, s.tx_attempt, s.parse_error, gpio_get(BUS));
}
int main() {
  stdio_init_all(); queue_init(&q, sizeof(struct can2040_msg), 128); gpio_init(BUS); char l[80]; int n = 0;
  for (;;) {
    take(); if (kbps) feed();
    int ch = getchar_timeout_us(0); if (ch < 0) continue;
    if (ch != '\n') { if (n < 79 && ch != '\r') l[n++] = ch; continue; }
    l[n] = 0; n = 0; uint32_t a = 0, b = 0, c = 0; char w[sizeof(struct can2040_msg)] = ""; sscanf(l, "%7s %lu %lu %lu", w, &a, &b, &c);
    if (!strcmp(w, "id")) printf("{\"id\":\"third node, can2040 v1.7.0\",\"clk\":%lu,\"level\":%d}\n", clock_get_hz(clk_sys), gpio_get(BUS));
    else if (!strcmp(w, "stat")) stat();
    else if (!strcmp(w, "open")) {
      if (kbps) { can2040_stop(&cb); multicore_reset_core1(); pio_sm_set_enabled(pio1, 0, false); pio_clear_instruction_memory(pio1); kbps = 0; }
      while (queue_try_remove(&q, w)) {} ; got = other = lost = sent = errs = 0; txN = txI = 0; for (int k = 0; k < 2; k++) { chk[k] = CanCheck(); chk[k].seed = k ? c : b; chk[k].mixed = 2 + k; }
      copier(); multicore_launch_core1(core1); multicore_fifo_push_blocking(a); multicore_fifo_pop_blocking(); kbps = a; printf("{\"ok\":true,\"cmd\":\"open\"}\n");
    }
    else if (!strcmp(w, "tx")) { txSeed = a; txI = 0; txN = b; printf("{\"ok\":true,\"cmd\":\"tx\"}\n"); }
    else printf("{\"ok\":false,\"cmd\":\"%s\"}\n", w);
  }
}
