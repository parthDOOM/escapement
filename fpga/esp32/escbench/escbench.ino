// escbench: an ESP32 DevKit V1 as the other end of the wire for the chip's bench. Its I2C, UART, CAN and infrared hardware is Espressif's, so
// what it accepts, somebody else's design accepts. One command a line on the USB serial port (115,200 baud), one JSON object a line back.
//
//   id                                who and which build
//   off                               every job ends; all five pins are inputs without pulls
//   lines                             each pin: its level, and whether a pull-up outside this board holds it
//   low PIN                           pull that one of the five low (off releases it)
//   selftest                          with nothing connected: CAN and infrared on their own pins, the UART inside itself, the test data
//   i2c KHZ SEED GAP_US [CUR]         controller of a 24C02 at 0x50: fills it, reads it back, then random writes and reads until off; after
//                                     every CUR-th read one byte more without an address, from where that read ended
//   uopen BAUD | uecho | urun SEED BYTES BURST    UART: send back what comes, or send BYTES and expect them back
//   two BAUD SEED SEED SLOT_US        only listens, on both UART pins at once: a stream of its own on each, compared byte by byte, and the gaps in slots
//   tally SEED N                      commands 1 to N, numbered, for the counter of test/pairs/tally.asm at 500,000 baud, some of them sent twice
//   iropen | irtx WORD PERCENT REPEATS START_MS    infrared: decodes frames with their carrier; sends demodulated frames
//   canopen KBPS ack|listen|self|share TX RX SEED MIXED  CAN controller (TX and RX the same pin: one open-drain wire); checks what arrives against sequence SEED
//   cantx SEED COUNT GAP_US MIXED START_MS         sends that sequence
//   oled KHZ SEED GAP_US | oledgo COUNT START_MS    controller of an SSD1306 at 0x3C: COUNT writes of 1 to 16 random picture bytes (0: until off)
//   eefind                            every address on the I2C bus that acknowledges
//   eeopen KHZ | eeprog SEED ADDR BYTES | eecheck SEED ADDR BYTES    controller of an AT24C256 at 0x50: writes byte ADDR + k of the sequence there, or compares
//   spiopen KHZ                       controller of a W25Q flash, mode 0
//   spirun SEED COUNT GAP_US FLIP START_MS         sends the frames of sequence SEED that only read; bit 0 of the last byte of frame FLIP is inverted (-1: none)
//   spiprog SEED ADDR GAP_US START_MS              erases the 4 KB at ADDR and writes them, 64 bytes at a time
//   spicheck SEED ADDR BYTES          compares the memory from ADDR with those bytes
//   drive N                           how hard SDA and SCL pull low from the next i2c on: 0 (5 mA) to 3 (40 mA), 2 as the board starts
//   tries N                           how often one transfer is tried before the job gives up (400); above 400 the driver's messages are off
//   stat                              the counters of the job
#include "logic.h"
#include "driver/gpio.h"
#include "driver/i2c_master.h"
#include "driver/mcpwm_cap.h"
#include "driver/rmt_tx.h"
#include "driver/rmt_encoder.h"
#include "driver/spi_master.h"
#include "driver/uart.h"
#include "esp_twai.h"
#include "esp_twai_onchip.h"
#include "esp_rom_gpio.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_system.h"
#include "freertos/semphr.h"
#include <stdarg.h>

#define BUILD "escbench 5, " __DATE__ " " __TIME__
static const int SDA_P = 21, SCL_P = 22, FROM_CHIP = 16, TO_CHIP = 17, CAN_P = 25, CAN_RX_P = 26, SCK_P = 18, MOSI_P = 23, MISO_P = 19, CS_P = 5;
static const int PINS[] = {SDA_P, SCL_P, FROM_CHIP, TO_CHIP, CAN_P, CAN_RX_P, SCK_P, MOSI_P, MISO_P, CS_P};
enum Job { NONE, I2C, UART, IR, CAN, OLED, SPI, EEP, TWO, TALLY };
static volatile Job job = NONE; static volatile bool quit = false, busy = false; static TaskHandle_t task = nullptr; static SemaphoreHandle_t pr;

static void out(const char *f, ...) {
  static char s[1400]; va_list a; xSemaphoreTake(pr, portMAX_DELAY); va_start(a, f); vsnprintf(s, sizeof s, f, a); va_end(a);
  Serial.println(s); xSemaphoreGive(pr);
}
static void release() { for (int p : PINS) { gpio_reset_pin((gpio_num_t)p); gpio_set_direction((gpio_num_t)p, GPIO_MODE_INPUT); gpio_set_pull_mode((gpio_num_t)p, GPIO_FLOATING); } }
static void run(TaskFunction_t f) { quit = false; busy = true; xTaskCreatePinnedToCore(f, "job", 8192, nullptr, 5, &task, 0); }
static void endTask() { busy = false; task = nullptr; vTaskDelete(nullptr); }
static bool wait_ms(uint32_t ms) { for (uint32_t t = millis(); millis() - t < ms;) { if (quit) return false; delay(1); } return !quit; }

// ---------------------------------------------------------------- I2C
struct { volatile uint32_t ops, writes, reads, bytes, bad_ops, nack, timeout, other, wrong, ready, last_bad_ms, cur, most_us, ended_us, old; uint32_t khz, seed, gap, every; } I;
static uint8_t shadow[256], before[256], atEnd[256]; static bool endRead; static i2c_master_bus_handle_t ibus; static i2c_master_dev_handle_t idev;
static esp_err_t iWrite(uint8_t a, const uint8_t *d, int n) { uint8_t b[9]; b[0] = a; memcpy(b + 1, d, n); return i2c_master_transmit(idev, b, n + 1, 50); }
static esp_err_t iRead(uint8_t a, uint8_t *d, int n) { return i2c_master_transmit_receive(idev, &a, 1, d, n, 50); }
// an error shows on the CAN line, free here: low for 20 us, so that a recording of the bus can be found by it
static void mark() { gpio_set_level((gpio_num_t)CAN_P, 0); esp_rom_delay_us(20); gpio_set_level((gpio_num_t)CAN_P, 1); }
static void iError(const char *what, uint32_t op, uint8_t a, esp_err_t e) {
  if (e == ESP_ERR_INVALID_RESPONSE || e == ESP_ERR_INVALID_STATE) I.nack++; else if (e == ESP_ERR_TIMEOUT) I.timeout++; else I.other++;
  mark(); I.last_bad_ms = millis();
  if (I.nack + I.timeout + I.other <= 12) out("{\"ev\":\"i2c\",\"op\":%u,\"what\":\"%s\",\"addr\":%u,\"err\":\"%s\",\"ms\":%u}", op, what, a, esp_err_to_name(e), millis());
  if (e == ESP_ERR_TIMEOUT) i2c_master_bus_reset(ibus);
}
static void iWrong(const char *what, uint32_t op, uint8_t a, uint8_t got) {
  I.wrong++; mark(); I.last_bad_ms = millis(); if (got == before[a]) I.old++;                    // (a write that never arrived)
  if (I.wrong <= 400) out("{\"ev\":\"i2c\",\"op\":%u,\"what\":\"%s\",\"addr\":%u,\"got\":%u,\"want\":%u,\"old\":%u,\"ms\":%u}", op, what, a, got, shadow[a], before[a], millis());
  shadow[a] = got;
}
// again until it works, so that the memory's contents stay known; false: given up
static uint32_t tries = 400;
static bool iOp(bool write, uint32_t op, uint8_t a, uint8_t *d, int n) {
  bool bad = false;
  for (uint32_t k = 0; k < tries; k++) {
    esp_err_t e = write ? iWrite(a, d, n) : iRead(a, d, n);
    if (e == ESP_OK) { if (bad) I.bad_ops++; return true; }
    bad = true; iError(write ? "write" : "read", op, a, e); if (quit) break; esp_rom_delay_us(200);
  }
  I.bad_ops++; return false;
}
static uint32_t drive = 2;                                         // how hard the pins pull low: 0 to 3, about 5, 10, 20 and 40 mA
static void i2cTask(void *) {
  gpio_set_level((gpio_num_t)CAN_P, 1); gpio_set_direction((gpio_num_t)CAN_P, GPIO_MODE_INPUT_OUTPUT_OD);
  i2c_master_bus_config_t bc = {}; bc.i2c_port = I2C_NUM_0; bc.sda_io_num = (gpio_num_t)SDA_P; bc.scl_io_num = (gpio_num_t)SCL_P; bc.clk_source = I2C_CLK_SRC_DEFAULT;
  bc.glitch_ignore_cnt = 7; bc.flags.enable_internal_pullup = 1;
  i2c_device_config_t dc = {}; dc.dev_addr_length = I2C_ADDR_BIT_LEN_7; dc.device_address = 0x50; dc.scl_speed_hz = I.khz * 1000;
  esp_err_t e = i2c_new_master_bus(&bc, &ibus); if (e == ESP_OK) e = i2c_master_bus_add_device(ibus, &dc, &idev);
  if (e != ESP_OK) { out("{\"ev\":\"i2c\",\"what\":\"setup\",\"err\":\"%s\"}", esp_err_to_name(e)); endTask(); }
  gpio_set_drive_capability((gpio_num_t)SDA_P, (gpio_drive_cap_t)drive); gpio_set_drive_capability((gpio_num_t)SCL_P, (gpio_drive_cap_t)drive);
  for (int i = 0; i < 256; i++) shadow[i] = byteAt(I.seed, i);
  bool ok = true; uint8_t d[16];
  for (int a = 0; a < 256 && ok && !quit; a += 8) ok = iOp(true, 0, a, shadow + a, 8);
  for (int a = 0; a < 256 && ok && !quit; a += 16) { ok = iOp(false, 0, a, d, 16); if (ok && memcmp(d, shadow + a, 16)) { I.wrong++; ok = tries > 400; } }
  ok = ok && !quit; I.ready = ok; out("{\"ev\":\"i2c\",\"what\":\"filled\",\"ok\":%s}", ok ? "true" : "false");
  for (uint32_t op = 1; ok && !quit; op++) {
    uint32_t r = rnd(I.seed ^ 0xA5A5A5A5u, op); uint8_t a = r;
    if (r >> 31) {                                                  // (most_us: the longest from one transfer's end to the next one's, since the last stat)
      int n = 1 + ((r >> 8) & 7); if (n > 8 - (a & 7)) n = 8 - (a & 7);         // inside a page of eight
      uint8_t v[8]; for (int k = 0; k < n; k++) v[k] = byteAt(~I.seed, 8 * op + k);
      ok = iOp(true, op, a, v, n); memcpy(before + a, shadow + a, n); memcpy(shadow + a, v, n); I.writes++; I.bytes += n;
    } else {
      int n = 1 + ((r >> 8) & 15); if (n > 256 - a) n = 256 - a;
      ok = iOp(false, op, a, d, n); I.reads++; I.bytes += n;
      for (int k = 0; ok && k < n; k++) if (d[k] != shadow[a + k]) iWrong("wrong", op, a + k, d[k]);
      if (ok && I.every && I.reads % I.every == 0) {               // on from there: the memory's own address counter
        uint8_t c, at = a + n; esp_err_t x = i2c_master_receive(idev, &c, 1, 50); I.cur++;
        if (x != ESP_OK) { I.bad_ops++; iError("read on", op, at, x); } else if (c != shadow[at]) iWrong("read on, wrong", op, at, c);
      }
    }
    uint32_t now = micros(), since = now - I.ended_us; if (I.ended_us && since > I.most_us) I.most_us = since; I.ended_us = now;
    I.ops = op; esp_rom_delay_us(I.gap);
  }
  endRead = true; for (int a = 0; a < 256 && endRead; a += 16) endRead = iRead(a, atEnd + a, 16) == ESP_OK;
  i2c_master_bus_rm_device(idev); i2c_del_master_bus(ibus); endTask();
}
static void i2cStat(bool end) {
  out("{\"job\":\"i2c\",\"ready\":%u,\"ops\":%u,\"writes\":%u,\"reads\":%u,\"bytes\":%u,\"bad_ops\":%u,\"nack\":%u,\"timeout\":%u,\"other\":%u,\"wrong\":%u,\"cur\":%u,\"old\":%u,\"most_us\":%u,\"running\":%s,\"ms\":%u}",
      I.ready, I.ops, I.writes, I.reads, I.bytes, I.bad_ops, I.nack, I.timeout, I.other, I.wrong, I.cur, I.old, I.most_us, busy ? "true" : "false", millis());
  I.most_us = 0;
  if (!end) return;
  char h[513]; int bad = 0; for (int i = 0; i < 256; i++) { sprintf(h + 2 * i, "%02x", shadow[i]); bad += atEnd[i] != shadow[i]; }
  out("{\"job\":\"i2c\",\"memory\":\"%s\",\"read_at_end\":%s,\"differ_at_end\":%d}", h, endRead ? "true" : "false", endRead ? bad : -1);
}

// ---------------------------------------------------------------- UART
struct { volatile uint32_t sent, got, good, wrong, echoed, framing, parity, overflow, done, first_wrong; uint32_t baud, seed, n, burst; bool open; } U;
static QueueHandle_t uq;
static void uEvents() { uart_event_t v; while (uq && xQueueReceive(uq, &v, 0)) { if (v.type == UART_FRAME_ERR) U.framing++; else if (v.type == UART_PARITY_ERR) U.parity++; else if (v.type == UART_FIFO_OVF || v.type == UART_BUFFER_FULL) U.overflow++; } }
static esp_err_t uOpen(uint32_t baud, bool inside = false) {
  uart_config_t c = {}; c.baud_rate = (int)baud; c.data_bits = UART_DATA_8_BITS; c.parity = UART_PARITY_DISABLE; c.stop_bits = UART_STOP_BITS_1; c.flow_ctrl = UART_HW_FLOWCTRL_DISABLE; c.source_clk = UART_SCLK_DEFAULT;
  esp_err_t e = uart_driver_install(UART_NUM_2, 16384, 4096, 40, &uq, 0); if (e != ESP_OK) return e;
  if ((e = uart_param_config(UART_NUM_2, &c)) != ESP_OK) return e;
  if (inside) e = uart_set_loop_back(UART_NUM_2, true); else e = uart_set_pin(UART_NUM_2, TO_CHIP, FROM_CHIP, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE);
  if (e != ESP_OK) return e;
  uart_set_rx_full_threshold(UART_NUM_2, 32); uart_set_rx_timeout(UART_NUM_2, 2); delay(2); uart_flush_input(UART_NUM_2); xQueueReset(uq); U.open = true; return ESP_OK;
}
static void uClose() { if (U.open) { uart_driver_delete(UART_NUM_2); U.open = false; uq = nullptr; } }
static void echoTask(void *) {
  uint8_t b[64];
  while (!quit) { int n = uart_read_bytes(UART_NUM_2, b, 1, pdMS_TO_TICKS(5)); if (n > 0) { uart_write_bytes(UART_NUM_2, b, n); U.got += n; U.echoed += n; } uEvents(); }
  endTask();
}
static void take(uint32_t &at) {
  uint8_t b[256]; int n;
  while ((n = uart_read_bytes(UART_NUM_2, b, sizeof b, 0)) > 0)
    for (int k = 0; k < n; k++, at++) { U.got++; if (at < U.n && b[k] == byteAt(U.seed, at)) U.good++; else if (!U.wrong++) U.first_wrong = at; }
}
static void streamTask(void *) {                                   // bursts without a pause inside; the next one when the last is back
  uint32_t s = 0, at = 0; uint8_t b[256];
  while (s < U.n && !quit) {
    uint32_t end = s + U.burst < U.n ? s + U.burst : U.n;
    while (s < end && !quit) {
      size_t room = 0; uart_get_tx_buffer_free_size(UART_NUM_2, &room); uint32_t n = end - s; if (n > sizeof b) n = sizeof b;
      if (room > n + 64) { for (uint32_t k = 0; k < n; k++) b[k] = byteAt(U.seed, s + k); uart_write_bytes(UART_NUM_2, b, n); s += n; U.sent = s; } else delay(1);
      take(at); uEvents();
    }
    for (uint32_t t = millis(), was = at; at < s && millis() - t < 200 + 20000 / (U.baud / 1000 + 1) && !quit;) { delay(1); take(at); if (at != was) { was = at; t = millis(); } }
    if (at < s) at = s;                                            // some never came back (U.got tells): in step again for the next burst
  }
  uEvents(); U.done = 1; endTask();
}
static void uartStat() {
  out("{\"job\":\"uart\",\"baud\":%u,\"sent\":%u,\"got\":%u,\"good\":%u,\"wrong\":%u,\"first_wrong\":%d,\"echoed\":%u,\"framing\":%u,\"overflow\":%u,\"done\":%u}",
      U.baud, U.sent, U.got, U.good, U.wrong, U.wrong ? (int)U.first_wrong : -1, U.echoed, U.framing, U.overflow, U.done);
}

// ---------------------------------------------------------------- two UARTs that only listen, each to a stream of its own
struct Ear { uart_port_t port; int pin; QueueHandle_t q; TaskHandle_t t; uint32_t seed, slot; volatile uint32_t got, good, wrong, missed, framing, overflow, first, most, breaks; volatile uint32_t gaps[9]; };
static Ear ear[2]; static bool twoUp = false; static uint32_t twoBaud;
static void earTask(void *p) {                                     // byteAt(seed, 0 to 4095), again and again. After a wrong byte the next 8 are tried
  Ear &e = *(Ear *)p; uint8_t b[128]; uint32_t at = 0; int64_t last = 0; uart_event_t v;
  while (!quit) {
    if (!xQueueReceive(e.q, &v, pdMS_TO_TICKS(20))) continue;
    int64_t now = esp_timer_get_time();
    if (v.type == UART_FRAME_ERR) { e.framing = e.framing + 1; continue; }
    if (v.type == UART_FIFO_OVF || v.type == UART_BUFFER_FULL) { e.overflow = e.overflow + 1; continue; }
    if (v.type != UART_DATA) continue;
    int n = uart_read_bytes(e.port, b, v.size < sizeof b ? v.size : sizeof b, 0);
    for (int k = 0; k < n; k++) {
      e.got = e.got + 1; int d = 0; while (d < 8 && byteAt(e.seed, (at + d) & 4095) != b[k]) d++;
      if (!d) { e.good = e.good + 1; at++; } else { if (!e.wrong && !e.missed) e.first = at; if (d < 8) { e.missed = e.missed + d; at += d + 1; } else { e.wrong = e.wrong + 1; at++; } }
    }
    if (n > 0) { if (last) { uint32_t g = now - last; if (g > 20000) e.breaks = e.breaks + 1; else { if (g > e.most) e.most = g; uint32_t s = (g + e.slot / 2) / e.slot; if (s > 8) s = 8; e.gaps[s] = e.gaps[s] + 1; } } last = now; }
  }
  e.t = nullptr; vTaskDelete(nullptr);
}
static esp_err_t twoOpen(uint32_t baud, uint32_t one, uint32_t other, uint32_t slot) {
  uart_config_t c = {}; c.baud_rate = (int)baud; c.data_bits = UART_DATA_8_BITS; c.parity = UART_PARITY_DISABLE; c.stop_bits = UART_STOP_BITS_1; c.flow_ctrl = UART_HW_FLOWCTRL_DISABLE; c.source_clk = UART_SCLK_DEFAULT;
  twoBaud = baud; quit = false; twoUp = true;
  for (int i = 0; i < 2; i++) {
    Ear &e = ear[i]; memset((void *)&e, 0, sizeof e); e.port = i ? UART_NUM_1 : UART_NUM_2; e.pin = i ? TO_CHIP : FROM_CHIP; e.seed = i ? other : one; e.slot = slot; esp_err_t r;
    if ((r = uart_driver_install(e.port, 1024, 0, 200, &e.q, 0)) != ESP_OK) return r;
    if ((r = uart_param_config(e.port, &c)) != ESP_OK) return r;
    if ((r = uart_set_pin(e.port, UART_PIN_NO_CHANGE, e.pin, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE)) != ESP_OK) return r;
    gpio_set_pull_mode((gpio_num_t)e.pin, GPIO_PULLUP_ONLY); uart_set_rx_full_threshold(e.port, 1); uart_set_rx_timeout(e.port, 1); uart_flush_input(e.port); xQueueReset(e.q);
    xTaskCreatePinnedToCore(earTask, "ear", 4096, &e, 10, &e.t, 0);
  }
  return ESP_OK;
}
static void twoClose() { if (!twoUp) return; quit = true; delay(60); for (int i = 0; i < 2; i++) if (ear[i].q) uart_driver_delete(ear[i].port); twoUp = false; }
static void twoStat() {                                            // most_us and gaps are since the last look: from one byte to the next, in slots, 8 for 8 and more. Over 20 ms the host was at rest: breaks
  Ear &a = ear[0], &b = ear[1]; char g[2][120];
  for (int i = 0; i < 2; i++) { int n = 0; for (int k = 0; k < 9; k++) { n += snprintf(g[i] + n, sizeof g[i] - n, "%s%u", k ? "," : "", ear[i].gaps[k]); ear[i].gaps[k] = 0; } }
  out("{\"job\":\"two\",\"baud\":%u,\"got\":[%u,%u],\"good\":[%u,%u],\"wrong\":[%u,%u],\"missed\":[%u,%u],\"first_bad\":[%u,%u],\"framing\":[%u,%u],\"overflow\":[%u,%u],\"most_us\":[%u,%u],\"breaks\":[%u,%u],\"gaps\":[[%s],[%s]]}",
      twoBaud, a.got, b.got, a.good, b.good, a.wrong, b.wrong, a.missed, b.missed, a.first, b.first, a.framing, b.framing, a.overflow, b.overflow, a.most, b.most, a.breaks, b.breaks, g[0], g[1]);
  a.most = b.most = a.breaks = b.breaks = 0;
}

// ---------------------------------------------------------------- numbered commands for test/pairs/tally.asm, whose head has the rules
struct { volatile uint32_t asked, answers, done, deaf, again, wrong, over; uint32_t seed, n, first[5]; } Y;
static void tallyTask(void *) {                                    // commands 1 to n, one answer in eight not taken and its request sent again; questions and old numbers between
  uint32_t last = 0, i = 0; uint8_t b[16]; wait_ms(80);
  while (last < Y.n && !quit && Y.again < 2000) {
    uint32_t r = rnd(Y.seed, i++); uint8_t c = r % 8 < 5 ? last + 1 : r % 8 == 5 ? 0 : r % 8 == 6 ? last : last > 1 ? last - 1 : 0; bool deaf = (r >> 8) % 8 == 0;
    bool fine = c == 0 || c == last || c == last + 1; uint32_t now = c == last + 1 ? c : last; uint8_t n = now | (fine ? 0 : 0x80), v = 40 + now;
    for (;;) {
      uint8_t q[2] = {c, (uint8_t)~c}; uart_flush_input(UART_NUM_2); uart_write_bytes(UART_NUM_2, q, 2); Y.asked = Y.asked + 1;
      int k = uart_read_bytes(UART_NUM_2, b, 3, pdMS_TO_TICKS(3)); if (quit) break;
      if (k != 3 || (uint8_t)(b[0] ^ b[1] ^ b[2]) != 0xFF) { Y.again = Y.again + 1; if (Y.again >= 2000) break; delay(1); continue; }
      if (deaf) { deaf = false; Y.deaf = Y.deaf + 1; continue; }
      Y.answers = Y.answers + 1; if (b[0] != n || b[1] != v) { if (!Y.wrong) { Y.first[0] = c; Y.first[1] = n; Y.first[2] = v; Y.first[3] = b[0]; Y.first[4] = b[1]; } Y.wrong = Y.wrong + 1; }
      break;
    }
    if (c == last + 1) last = c;
    Y.done = last; esp_rom_delay_us(100 + r % 300);
  }
  Y.over = 1; endTask();
}
static void tallyStat() { out("{\"job\":\"tally\",\"asked\":%u,\"answers\":%u,\"done\":%u,\"not_taken\":%u,\"no_answer\":%u,\"wrong\":%u,\"first_wrong\":[%u,%u,%u,%u,%u],\"over\":%u}", Y.asked, Y.answers, Y.done, Y.deaf, Y.again, Y.wrong, Y.first[0], Y.first[1], Y.first[2], Y.first[3], Y.first[4], Y.over); }

// ---------------------------------------------------------------- infrared
static mcpwm_cap_timer_handle_t ct; static mcpwm_cap_channel_handle_t cc; static rmt_channel_handle_t rt; static rmt_encoder_handle_t re;
static Bursts bs; static Nec nec; static QueueHandle_t bq; static volatile uint32_t lostBursts; static Burst agg; static uint32_t nLead, nFrames, nRepeats, irSent;
// how long after its edge each interrupt ran, against the quickest one, and the edges around the first lost ones
struct Lost { uint32_t t[8], late[8]; uint8_t up[8]; uint16_t n; }; static Lost lost[6]; static DRAM_ATTR Lost ring; static uint32_t nEdge, nLost, ref0; static int32_t lateMin, lateMax; static uint8_t after;
static bool IRAM_ATTR onEdge(mcpwm_cap_channel_handle_t, const mcpwm_capture_event_data_t *e, void *) {
  Burst b; BaseType_t w = pdFALSE; uint32_t x = esp_cpu_get_cycle_count() - 3 * e->cap_value, g = bs.glitches; if (!nEdge) { ref0 = x; lateMin = lateMax = 0; }
  int32_t d = x - ref0; if (d < lateMin) lateMin = d; if (d > lateMax) lateMax = d;
  int k = nEdge++ & 7; ring.t[k] = e->cap_value; ring.late[k] = d; ring.up[k] = e->cap_edge == MCPWM_CAP_EDGE_POS;
  if (after && !--after) { lost[nLost] = ring; lost[nLost++].n = nEdge; }
  if (bs.edge(e->cap_edge == MCPWM_CAP_EDGE_POS, e->cap_value, b) && xQueueSendFromISR(bq, &b, &w) != pdTRUE) lostBursts = lostBursts + 1;
  if (bs.glitches != g && !after && nLost < 6) after = 3;
  return w == pdTRUE;
}
static bool irUp = false; static uint32_t capHz;
static esp_err_t irOpen(bool self = false) {
  esp_err_t e; nEdge = nLost = after = 0; bs = Bursts(); nec = Nec(); nFrames = nRepeats = irSent = nLead = 0; lostBursts = 0; if (!bq) bq = xQueueCreate(256, sizeof(Burst)); xQueueReset(bq);
  rmt_tx_channel_config_t r = {}; r.gpio_num = (gpio_num_t)TO_CHIP; r.clk_src = RMT_CLK_SRC_DEFAULT; r.resolution_hz = self ? 5000000 : 1000000; r.mem_block_symbols = 64; r.trans_queue_depth = 4; r.flags.init_level = !self;
  if ((e = rmt_new_tx_channel(&r, &rt)) != ESP_OK) return e;
  rmt_copy_encoder_config_t k = {}; if ((e = rmt_new_copy_encoder(&k, &re)) != ESP_OK) return e;
  if ((e = rmt_enable(rt)) != ESP_OK) return e;
  mcpwm_capture_timer_config_t t = {}; t.group_id = 0; t.clk_src = MCPWM_CAPTURE_CLK_SRC_DEFAULT; if ((e = mcpwm_new_capture_timer(&t, &ct)) != ESP_OK) return e;
  mcpwm_capture_timer_get_resolution(ct, &capHz); bs.gap = capHz / 1000000 * 40; nec.us = capHz / 1000000;
  mcpwm_capture_channel_config_t c = {}; c.gpio_num = self ? TO_CHIP : FROM_CHIP; c.prescale = 1; c.intr_priority = 3; c.flags.pos_edge = 1; c.flags.neg_edge = 1; if ((e = mcpwm_new_capture_channel(ct, &c, &cc)) != ESP_OK) return e;
  mcpwm_capture_event_callbacks_t cb = {}; cb.on_cap = onEdge; mcpwm_capture_channel_register_event_callbacks(cc, &cb, nullptr);
  mcpwm_capture_channel_enable(cc); mcpwm_capture_timer_enable(ct); mcpwm_capture_timer_start(ct);
  irUp = true; return ESP_OK;
}
static void irClose() {
  if (!irUp) return;
  irUp = false;
  mcpwm_capture_timer_stop(ct); mcpwm_capture_timer_disable(ct); mcpwm_capture_channel_disable(cc); mcpwm_del_capture_channel(cc); mcpwm_del_capture_timer(ct);
  rmt_disable(rt); rmt_del_encoder(re); rmt_del_channel(rt);
}
static void irPoll() {                                             // from loop(): decode what the interrupt gathered
  Burst b; if (!irUp) return;
  for (int k = 0; k < 64; k++) {
    if (xQueueReceive(bq, &b, 0) != pdTRUE) {
      uint32_t now = 0; bool end = false;                          // no burst for 12 ms, longer than a leader: the last one has ended
      static uint32_t quietFrom = 0, seen = 0; if (bs.b.end != seen) { seen = bs.b.end; quietFrom = millis(); }
      if (bs.open && millis() - quietFrom > 12) { mcpwm_capture_channel_disable(cc); now = bs.b.end + capHz / 100; end = bs.flush(now, 1, b); bs.high = false; mcpwm_capture_channel_enable(cc); }
      if (!end) return;
    }
    if (b.n > 100) { agg = b; nLead = b.n; }
    else { if (b.onMin < agg.onMin) agg.onMin = b.onMin; if (b.onMax > agg.onMax) agg.onMax = b.onMax; if (b.perMin < agg.perMin) agg.perMin = b.perMin; if (b.perMax > agg.perMax) agg.perMax = b.perMax; agg.n = b.n; }
    uint32_t was = nec.leaderAt; int r = nec.feed(b); static uint32_t before = 0; if (b.n > 100) before = was;
    if (r) {
      if (r == 1) nFrames++; else nRepeats++;
      out("{\"ev\":\"nec\",\"%s\":\"%08x\",\"since_us\":%u,\"lead\":%u,\"pulses\":%u,\"on_ns\":[%u,%u],\"period_ns\":[%u,%u]}", r == 1 ? "word" : "repeat", r == 1 ? nec.word : 0, (nec.leaderAt - before) / nec.us, nLead, agg.n,
          (uint32_t)(agg.onMin * 1000ull / nec.us), (uint32_t)(agg.onMax * 1000ull / nec.us), (uint32_t)(agg.perMin * 1000ull / nec.us), (uint32_t)(agg.perMax * 1000ull / nec.us));
    }
  }
}
struct { uint32_t word, percent, repeats, start; } T;
// NEC with every carrier pulse written out: 26.4 us, 8.8 us of it high, 342 in the leader and 22 in a bit, as nec_tx sends them
static const uint32_t SELF_FRAMES = 30;                           // and a repeat code
static void irSelfTask(void *) {
  static rmt_symbol_word_t s[1100]; rmt_transmit_config_t c = {};
  for (uint32_t f = 0; f <= SELF_FRAMES; f++) {
    int n = 0; bool rep = f == SELF_FRAMES; auto burst = [&](int pulses, uint32_t us) { for (int k = 0; k < pulses; k++) { s[n].level0 = 1; s[n].duration0 = 44; s[n].level1 = 0; s[n++].duration1 = k < pulses - 1 ? 88 : us * 5 - (pulses - 1) * 132 - 44; } };
    burst(342, rep ? 11250 : 13500); if (!rep) for (int k = 0; k < 32; k++) burst(22, T.word >> k & 1 ? 2250 : 1125); burst(22, 1125);
    uint32_t at = millis(); rmt_transmit(rt, re, s, n * sizeof s[0], &c); rmt_tx_wait_all_done(rt, 200); irSent++; while (millis() - at < 108) delay(1);
  }
  endTask();
}
static void irTask(void *) {
  auto u = [](uint32_t us) { return (uint16_t)((uint64_t)us * T.percent / 100); }; static rmt_symbol_word_t s[36];
  auto put = [&](int k, uint32_t low, uint32_t high) { s[k].level0 = 0; s[k].duration0 = u(low); s[k].level1 = 1; s[k].duration1 = high ? u(high) : 1; };
  rmt_transmit_config_t c = {}; c.flags.eot_level = 1; wait_ms(T.start); uint32_t at = millis();
  put(0, 9000, 4500); for (int k = 0; k < 32; k++) put(k + 1, 562, T.word >> k & 1 ? 1688 : 562); put(33, 562, 0);
  rmt_transmit(rt, re, s, 34 * sizeof s[0], &c); rmt_tx_wait_all_done(rt, 200); irSent++;
  for (uint32_t k = 0; k < T.repeats && !quit; k++) { while (millis() - at < 108 && !quit) delay(1); at = millis(); put(0, 9000, 2250); put(1, 562, 0); rmt_transmit(rt, re, s, 2 * sizeof s[0], &c); rmt_tx_wait_all_done(rt, 200); irSent++; }
  endTask();
}
static void irStat() { out("{\"job\":\"ir\",\"frames\":%u,\"repeats\":%u,\"bad_shape\":%u,\"lost_edges\":%u,\"lost_bursts\":%u,\"sent\":%u,\"busy\":%s,\"timer_hz\":%u,\"edges\":%u,\"late_ns\":%u}", nFrames, nRepeats, nec.badShape, bs.glitches, lostBursts, irSent, busy ? "true" : "false", capHz, nEdge, (uint32_t)((lateMax - lateMin) * 1000ll / ESP.getCpuFreqMHz()));
  for (uint32_t i = 0; i < nLost; i++) { Lost &l = lost[i]; char s[300]; int n = 0; for (int k = 0; k < 8; k++) { int j = (l.n + k) & 7, h = (l.n + k - 1) & 7; n += snprintf(s + n, sizeof s - n, "%s\"%c +%u late %d\"", k ? "," : "", l.up[j] ? 'u' : 'd', k ? (l.t[j] - l.t[h]) * 1000 / nec.us : 0, (int32_t)(l.late[j] - lateMin) * 1000 / (int32_t)ESP.getCpuFreqMHz()); }
    out("{\"ev\":\"lost\",\"edge\":%u,\"ns\":[%s]}", l.n, s); } }

// ---------------------------------------------------------------- CAN
static twai_node_handle_t node; static QueueHandle_t cq; static CanCheck chk; static volatile uint32_t cErr[5], cLost, cTx, cTxBad, cPassive, cOff; static uint32_t cGot, cOther;
static bool IRAM_ATTR cRx(twai_node_handle_t h, const twai_rx_done_event_data_t *, void *) {
  uint8_t d[8]; twai_frame_t f = {}; f.buffer = d; f.buffer_len = 8; BaseType_t w = pdFALSE;
  if (twai_node_receive_from_isr(h, &f) == ESP_OK) {
    Can c; c.id = f.header.id; c.ext = f.header.ide; c.dlc = f.header.rtr ? 0x80 : f.header.dlc; for (int k = 0; k < 8; k++) c.d[k] = d[k];
    if (xQueueSendFromISR(cq, &c, &w) != pdTRUE) cLost = cLost + 1;
  }
  return w == pdTRUE;
}
static bool IRAM_ATTR cE(twai_node_handle_t, const twai_error_event_data_t *e, void *) { uint32_t v = e->err_flags.val; for (int k = 0; k < 5; k++) if (v >> k & 1) cErr[k] = cErr[k] + 1; return false; }
static bool IRAM_ATTR cS(twai_node_handle_t, const twai_state_change_event_data_t *e, void *) { if (e->new_sta == TWAI_ERROR_PASSIVE) cPassive = cPassive + 1; if (e->new_sta == TWAI_ERROR_BUS_OFF) cOff = cOff + 1; return false; }
static bool IRAM_ATTR cT(twai_node_handle_t, const twai_tx_done_event_data_t *e, void *) { if (e->is_tx_success) cTx = cTx + 1; else cTxBad = cTxBad + 1; return false; }
static bool share;                                                 // other senders on the bus: lost frames go again, and frames wait in line
static esp_err_t canOpen(uint32_t kbps, const char *mode, int tx, int rx, uint32_t seed, uint8_t mixed) {
  if (!cq) cq = xQueueCreate(512, sizeof(Can));
  xQueueReset(cq); chk = CanCheck(); chk.seed = seed; chk.mixed = mixed; for (auto &e : cErr) e = 0; cLost = 0; cTx = 0; cTxBad = 0; cPassive = 0; cOff = 0; cGot = 0; cOther = 0;
  twai_onchip_node_config_t c = {}; c.io_cfg.tx = (gpio_num_t)tx; c.io_cfg.rx = (gpio_num_t)rx; c.io_cfg.quanta_clk_out = GPIO_NUM_NC; c.io_cfg.bus_off_indicator = GPIO_NUM_NC;
  c.clk_src = TWAI_CLK_SRC_DEFAULT; c.bit_timing.bitrate = kbps * 1000; c.bit_timing.sp_permill = 800; share = !strcmp(mode, "share"); c.fail_retry_cnt = share ? -1 : 0; c.tx_queue_depth = 4;
  c.flags.enable_listen_only = !strcmp(mode, "listen"); c.flags.enable_self_test = !strcmp(mode, "self");
  esp_err_t e = twai_new_node_onchip(&c, &node); if (e != ESP_OK) { node = nullptr; return e; }
  if (tx == rx) { gpio_od_enable((gpio_num_t)tx); gpio_input_enable((gpio_num_t)tx); }       // one wire: low or released
  twai_event_callbacks_t cb = {}; cb.on_rx_done = cRx; cb.on_error = cE; cb.on_state_change = cS; cb.on_tx_done = cT; twai_node_register_event_callbacks(node, &cb, nullptr);
  return twai_node_enable(node);
}
static void canClose() { if (node) { twai_node_disable(node); twai_node_delete(node); node = nullptr; } }
static void canPoll() {
  Can c; if (!node) return;
  while (xQueueReceive(cq, &c, 0) == pdTRUE) {
    if (chk.mixed > 1 && (c.id & 3) != chk.mixed - 2u) { cOther++; continue; }      // another node's
    cGot++; uint32_t want = chk.next; int r = chk.take(c); static uint32_t said; if (cGot == 1) said = 0;
    if (r && said++ < 12) out("{\"ev\":\"can\",\"what\":\"%s\",\"at\":%u,\"id\":\"%x\",\"ext\":%u,\"dlc\":%u}", r == 1 ? "missed" : r == 2 ? "twice" : "wrong", want, c.id, c.ext, c.dlc);
  }
}
struct { uint32_t seed, n, gap, start; uint8_t mixed; } CT;
static void canTask(void *) {
  static uint8_t D[8][8]; static twai_frame_t F[8]; wait_ms(CT.start);
  if (share) {                                                    // four frames in line, so that the next one is there when the bus falls free
    for (uint32_t i = 0; i < CT.n && !quit; i++) {
      Can c = canFrame(CT.seed, i, CT.mixed); uint8_t *d = D[i & 7]; twai_frame_t &f = F[i & 7]; memcpy(d, c.d, 8); f = {}; f.header.id = c.id; f.header.ide = c.ext; f.header.dlc = c.dlc; f.buffer = d; f.buffer_len = c.dlc;
      if (twai_node_transmit(node, &f, 1000) != ESP_OK) cTxBad = cTxBad + 1;
    }
    if (twai_node_transmit_wait_all_done(node, 1000) != ESP_OK) cTxBad = cTxBad + 1;
    endTask(); return;
  }
  uint8_t *d = D[0]; twai_frame_t &f = F[0];
  for (uint32_t i = 0; i < CT.n && !quit; i++) {
    Can c = canFrame(CT.seed, i, CT.mixed); memcpy(d, c.d, 8); f = {}; f.header.id = c.id; f.header.ide = c.ext; f.header.dlc = c.dlc; f.buffer = d; f.buffer_len = c.dlc;
    if (twai_node_transmit(node, &f, 100) != ESP_OK || twai_node_transmit_wait_all_done(node, 100) != ESP_OK) cTxBad = cTxBad + 1;
    if (CT.gap >= 2000) delay(CT.gap / 1000); else esp_rom_delay_us(CT.gap);
  }
  endTask();
}
static void canStat() {
  twai_node_status_t s = {}; twai_node_record_t r = {}; if (node) twai_node_get_info(node, &s, &r);
  out("{\"job\":\"can\",\"got\":%u,\"good\":%u,\"missed\":%u,\"twice\":%u,\"wrong\":%u,\"lost_here\":%u,\"sent\":%u,\"send_failed\":%u,\"state\":%d,\"tec\":%u,\"rec\":%u,\"bus_errors\":%u,\"arb\":%u,\"bit\":%u,\"form\":%u,\"stuff\":%u,\"ack\":%u,\"passive\":%u,\"off\":%u,\"other\":%u,\"busy\":%s}",
      cGot, chk.good, chk.missed, chk.twice, chk.wrong, cLost, cTx, cTxBad, (int)s.state, s.tx_error_count, s.rx_error_count, r.bus_err_num, cErr[0], cErr[1], cErr[2], cErr[3], cErr[4], cPassive, cOff, cOther, busy ? "true" : "false");
}

// ---------------------------------------------------------------- the display: I2C traffic between two devices that are not the chip
struct { volatile uint32_t ops, clocks, bad, done; uint32_t khz, seed, gap, n, start; } O;
static i2c_master_bus_handle_t obus; static i2c_master_dev_handle_t odev;
static esp_err_t oledOpen(uint8_t to = 0x3C, uint32_t khz = 0) {
  i2c_master_bus_config_t bc = {}; bc.i2c_port = I2C_NUM_0; bc.sda_io_num = (gpio_num_t)SDA_P; bc.scl_io_num = (gpio_num_t)SCL_P; bc.clk_source = I2C_CLK_SRC_DEFAULT;
  bc.glitch_ignore_cnt = 7; bc.flags.enable_internal_pullup = 1;
  i2c_device_config_t dc = {}; dc.dev_addr_length = I2C_ADDR_BIT_LEN_7; dc.device_address = to; dc.scl_speed_hz = (khz ? khz : O.khz) * 1000;
  esp_err_t e = i2c_new_master_bus(&bc, &obus); if (e != ESP_OK) { obus = nullptr; return e; }
  if ((e = i2c_master_bus_add_device(obus, &dc, &odev)) != ESP_OK) return e;
  return i2c_master_probe(obus, to, 50);                         // the display answers, before anything is counted
}
static void oledClose() { if (!obus) return; if (odev) i2c_master_bus_rm_device(odev); i2c_del_master_bus(obus); obus = nullptr; odev = nullptr; }
static void oledTask(void *) {
  wait_ms(O.start); uint8_t b[17]; b[0] = 0x40;
  for (uint32_t i = 0; (!O.n || i < O.n) && !quit; i++) {
    int n = 1 + (rnd(O.seed, i) & 15); for (int k = 0; k < n; k++) b[k + 1] = byteAt(O.seed ^ 0x5A5A5A5Au, 16 * i + k);
    if (i2c_master_transmit(odev, b, n + 1, 50) == ESP_OK) O.clocks += 9 * (n + 2); else O.bad++;     // address, control byte and data, each with its ACK
    O.ops = i + 1; if (O.gap >= 2000) delay(O.gap / 1000); else esp_rom_delay_us(O.gap);
  }
  O.done = 1; endTask();
}
static void oledStat() { out("{\"job\":\"oled\",\"ops\":%u,\"clocks\":%u,\"bad\":%u,\"done\":%u}", O.ops, O.clocks, O.bad, O.done); }

// ---------------------------------------------------------------- an AT24C256: two address bytes, pages of 64
static void eeFind() {
  char s[400]; int n = 0; s[0] = 0; esp_log_level_set("i2c.master", ESP_LOG_NONE); esp_err_t e = oledOpen(0x50, 100);
  if (obus) { i2c_master_bus_reset(obus); for (int a = 8; a < 0x78; a++) if (i2c_master_probe(obus, a, 20) == ESP_OK) n += snprintf(s + n, sizeof s - n, "%s%d", n ? "," : "", a); }
  oledClose(); out("{\"found\":[%s],\"err\":\"%s\"}", s, e == ESP_OK || e == ESP_ERR_NOT_FOUND ? "ESP_OK" : esp_err_to_name(e));
}
static void eeRun(bool write, uint32_t seed, uint32_t addr, uint32_t size) {      // (it answers nothing while it writes, 5 ms at most: its address is asked for until it does)
  uint32_t wrong = 0, pages = 0, err = 0, busyFor = 0; uint8_t b[66];
  for (uint32_t k = 0; k < size; k += 64) {
    int n = size - k < 64 ? size - k : 64; b[0] = (addr + k) >> 8; b[1] = addr + k;
    if (write) {
      for (int j = 0; j < n; j++) b[2 + j] = byteAt(seed, addr + k + j);
      if (i2c_master_transmit(odev, b, n + 2, 50) != ESP_OK) err++;
      uint32_t t = micros(); while (i2c_master_probe(obus, 0x50, 20) != ESP_OK) if (micros() - t > 50000) { err++; break; }
      t = micros() - t; if (t > busyFor) busyFor = t;
    } else {
      if (i2c_master_transmit_receive(odev, b, 2, b + 2, n, 50) != ESP_OK) { err++; memset(b + 2, 0, n); }
      uint32_t w = 0; for (int j = 0; j < n; j++) w += b[2 + j] != byteAt(seed, addr + k + j); wrong += w; pages += w > 0;
    }
  }
  if (write) out("{\"prog\":\"eeprom\",\"addr\":%u,\"bytes\":%u,\"err\":%u,\"longest_write_us\":%u}", addr, size, err, busyFor);
  else out("{\"check\":\"eeprom\",\"addr\":%u,\"bytes\":%u,\"wrong\":%u,\"wrong_pages\":%u,\"err\":%u}", addr, size, wrong, pages, err);
}

// ---------------------------------------------------------------- SPI: a W25Q flash
struct { volatile uint32_t frames, hidden, id_bad, polls, done, err; uint32_t hz, seed, n, gap, addr, start, id; int flip; } W;
static spi_device_handle_t sdev; static uint8_t *sTx, *sRx;
static esp_err_t spiOpen() {
  if (!sTx) { sTx = (uint8_t *)heap_caps_malloc(260, MALLOC_CAP_DMA); sRx = (uint8_t *)heap_caps_malloc(260, MALLOC_CAP_DMA); }
  gpio_set_level((gpio_num_t)CS_P, 1); gpio_set_direction((gpio_num_t)CS_P, GPIO_MODE_OUTPUT);
  spi_bus_config_t b = {}; b.sclk_io_num = SCK_P; b.mosi_io_num = MOSI_P; b.miso_io_num = MISO_P; b.quadwp_io_num = -1; b.quadhd_io_num = -1; b.max_transfer_sz = 260;
  esp_err_t e = spi_bus_initialize(SPI3_HOST, &b, SPI_DMA_CH_AUTO); if (e != ESP_OK) return e;
  spi_device_interface_config_t d = {}; d.mode = 0; d.clock_speed_hz = (int)W.hz; d.spics_io_num = -1; d.queue_size = 1;
  if ((e = spi_bus_add_device(SPI3_HOST, &d, &sdev)) != ESP_OK) { sdev = nullptr; spi_bus_free(SPI3_HOST); }
  return e;
}
static void spiClose() { if (sdev) { spi_bus_remove_device(sdev); spi_bus_free(SPI3_HOST); sdev = nullptr; } }
// n bytes of sTx, the flash's into sRx. The listener needs 16 of its ticks from /CS to the first clock
static void xfer(int n, bool hide = false) {
  spi_transaction_t t = {}; t.length = 8 * n; t.tx_buffer = sTx; t.rx_buffer = sRx;
  if (!hide) gpio_set_level((gpio_num_t)CS_P, 0);
  esp_rom_delay_us(2); if (spi_device_polling_transmit(sdev, &t) != ESP_OK) W.err++;
  esp_rom_delay_us(1); gpio_set_level((gpio_num_t)CS_P, 1);
}
static void between() { if (W.gap >= 2000) delay(W.gap / 1000); else esp_rom_delay_us(W.gap); }
static uint32_t flashId() { memset(sTx, 0, 4); sTx[0] = 0x9F; xfer(4); return sRx[1] << 16 | sRx[2] << 8 | sRx[3]; }
static void spiTask(void *) {
  W.id = 0; wait_ms(W.start);
  for (uint32_t i = 0; i < W.n && !quit; i++) {
    bool hide; int n = spiFrame(W.seed, i, sTx, hide); if ((int)i == W.flip) sTx[n - 1] ^= 1;
    xfer(n, hide); if (hide) W.hidden++;
    else if (sTx[0] == 0x9F) { uint32_t id = sRx[1] << 16 | sRx[2] << 8 | sRx[3]; if (!W.id) W.id = id; if (id != W.id || id >> 16 == 0 || id >> 16 == 255) W.id_bad++; }
    W.frames = i + 1; between();
  }
  W.done = 1; endTask();
}
static void one(uint8_t c) { sTx[0] = c; xfer(1); between(); }
static bool ready() { for (uint32_t t = millis(); millis() - t < 1000 && !quit;) { sTx[0] = 0x05; sTx[1] = 0; xfer(2); W.polls++; between(); if (!(sRx[1] & 1)) return true; } W.err++; return false; }
static void at(uint8_t c, uint32_t a) { sTx[0] = c; sTx[1] = a >> 16; sTx[2] = a >> 8; sTx[3] = a; }
static void progTask(void *) {
  wait_ms(W.start); one(0x06); at(0x20, W.addr); xfer(4); between(); bool ok = ready();
  for (uint32_t k = 0; k < 4096 && ok && !quit; k += 64) { one(0x06); at(0x02, W.addr + k); for (int j = 0; j < 64; j++) sTx[4 + j] = byteAt(W.seed, k + j); xfer(68); W.frames++; between(); ok = ready(); }
  W.done = 1; endTask();
}
static void spiCheck(uint32_t seed, uint32_t addr, uint32_t size) {
  uint32_t id = flashId(), wrong = 0, pages = 0;
  for (uint32_t k = 0, inPage = 0; k < size; k += 64) {
    memset(sTx, 0, 68); at(0x03, addr + k); xfer(68); for (int j = 0; j < 64; j++) if (sRx[4 + j] != byteAt(seed, k + j)) { wrong++; inPage++; }
    if (k % 256 == 192) { pages += inPage > 0; inPage = 0; }
  }
  out("{\"check\":\"flash\",\"id\":\"%06x\",\"addr\":%u,\"bytes\":%u,\"wrong\":%u,\"wrong_pages\":%u,\"err\":%u}", id, addr, size, wrong, pages, W.err);
}
static void spiStat() { out("{\"job\":\"spi\",\"hz\":%u,\"frames\":%u,\"hidden\":%u,\"id\":\"%06x\",\"id_bad\":%u,\"polls\":%u,\"err\":%u,\"done\":%u}", W.hz, W.frames, W.hidden, W.id, W.id_bad, W.polls, W.err, W.done); }

// ---------------------------------------------------------------- commands
static void stat(bool end = false) { switch (job) { case I2C: i2cStat(end); break; case UART: uartStat(); break; case TWO: twoStat(); break; case TALLY: tallyStat(); break; case IR: irPoll(); irStat(); break; case CAN: canPoll(); canStat(); break; case OLED: oledStat(); break; case SPI: spiStat(); break; case EEP: out("{\"job\":\"eeprom\"}"); break; default: out("{\"job\":\"none\"}"); } }
static void off() {
  quit = true; for (uint32_t t = millis(); busy && millis() - t < 3000;) delay(1);
  if (job != NONE) stat(true);
  uClose(); twoClose(); irClose(); canClose(); oledClose(); spiClose(); release(); job = NONE;
}
static void lines() {
  char s[400]; int n = 0;
  for (int p : PINS) {                                            // pulled low for a moment, then let go against this board's own 45 kohm pull-down
    gpio_num_t g = (gpio_num_t)p; int now = gpio_get_level(g); gpio_set_pull_mode(g, GPIO_PULLDOWN_ONLY); esp_rom_delay_us(200); int held = gpio_get_level(g); gpio_set_pull_mode(g, GPIO_FLOATING);
    n += snprintf(s + n, sizeof s - n, "%s\"%d\":[%d,%d]", n ? "," : "", p, now, held);
  }
  out("{\"lines\":{%s}}", s);
}
static void selftest() {
  { Can c = canFrame(1, 5, true); out("{\"self\":\"data\",\"rnd\":\"%08x\",\"byte\":%u,\"id\":\"%x\",\"dlc\":%u}", rnd(1, 0), byteAt(9, 7), c.id, c.dlc); }
  esp_err_t e = canOpen(250, "self", CAN_P, CAN_P, 7, true);       // nothing outside: its own frames, on its own pin and pull-up
  if (e == ESP_OK) { static uint8_t d[8]; static twai_frame_t f;
    for (int i = 0; i < 50; i++) { Can c = canFrame(7, i, true); memcpy(d, c.d, 8); f = {}; f.header.id = c.id; f.header.ide = c.ext; f.header.dlc = c.dlc; f.buffer = d; f.buffer_len = c.dlc; twai_node_transmit(node, &f, 100); twai_node_transmit_wait_all_done(node, 100); } }
  out("{\"self\":\"can\",\"err\":\"%s\"}", esp_err_to_name(e)); job = CAN; stat(); canClose(); release();
  U = {}; U.baud = 921600; U.seed = 3; U.n = 20000; U.burst = 4096; e = uOpen(U.baud, true); job = UART;
  if (e == ESP_OK) { run(streamTask); for (uint32_t t = millis(); busy && millis() - t < 5000;) delay(1); }
  out("{\"self\":\"uart\",\"err\":\"%s\"}", esp_err_to_name(e)); stat(); uClose(); release();
  e = irOpen(true); job = IR;                                      // its own frames with their carrier: out, captured, decoded
  if (e == ESP_OK) { T = {0xCB34ED12, 100, 1, 5}; run(irSelfTask); for (uint32_t t = millis(), q = t; millis() - t < 6000 && millis() - q < 100;) { if (busy) q = millis(); irPoll(); delay(1); } }
  out("{\"self\":\"ir\",\"err\":\"%s\"}", esp_err_to_name(e)); stat(); irClose(); release(); job = NONE; out("{\"self\":\"done\"}");
}
static void command(char *l) {
  char *a[8]; int n = 0; for (char *p = strtok(l, " \r\n"); p && n < 8; p = strtok(nullptr, " \r\n")) a[n++] = p;
  if (!n) return;
  auto N = [&](int k) { return k < n ? (uint32_t)strtoul(a[k], nullptr, 0) : 0u; }; auto is = [&](const char *s) { return !strcmp(a[0], s); };
  auto done = [&](esp_err_t e) { out("{\"ok\":%s,\"cmd\":\"%s\",\"err\":\"%s\"}", e == ESP_OK ? "true" : "false", a[0], esp_err_to_name(e)); };
  if (is("id")) { out("{\"id\":\"" BUILD "\",\"idf\":\"%s\",\"chip\":\"%s rev %u\",\"reset\":%d,\"heap\":%u}", esp_get_idf_version(), ESP.getChipModel(), ESP.getChipRevision(), (int)esp_reset_reason(), ESP.getFreeHeap()); return; }
  if (is("stat")) { stat(); return; }
  if (is("uecho")) { if (!U.open || busy) { done(ESP_ERR_INVALID_STATE); return; } run(echoTask); done(ESP_OK); return; }
  if (is("urun")) { if (!U.open || busy || n < 4 || !N(3)) { done(ESP_ERR_INVALID_STATE); return; } uint32_t b = U.baud; U = {}; U.open = true; U.baud = b; U.seed = N(1); U.n = N(2); U.burst = N(3); uart_flush_input(UART_NUM_2); xQueueReset(uq); run(streamTask); done(ESP_OK); return; }
  if (is("irtx")) { if (!irUp || busy || n < 5 || !N(2) || N(2) > 250) { done(ESP_ERR_INVALID_STATE); return; } T = {(uint32_t)strtoul(a[1], nullptr, 16), N(2), N(3), N(4)}; run(irTask); done(ESP_OK); return; }
  if (is("cantx")) { if (!node || busy || n < 6) { done(ESP_ERR_INVALID_STATE); return; } CT = {N(1), N(2), N(3), N(5), (uint8_t)N(4)}; run(canTask); done(ESP_OK); return; }
  if (is("oledgo")) { if (!obus || busy) { done(ESP_ERR_INVALID_STATE); return; } O.n = N(1); O.start = N(2); run(oledTask); done(ESP_OK); return; }
  if (is("spirun") || is("spiprog")) { if (!sdev || busy || n < 5) { done(ESP_ERR_INVALID_STATE); return; } bool p = is("spiprog"); uint32_t hz = W.hz; W = {}; W.hz = hz; W.seed = N(1);
    if (p) { W.addr = N(2); W.gap = N(3); W.start = N(4); run(progTask); } else { W.n = N(2); W.gap = N(3); W.flip = atoi(a[4]); W.start = N(5); run(spiTask); } done(ESP_OK); return; }
  if (is("spicheck")) { if (!sdev || busy) { done(ESP_ERR_INVALID_STATE); return; } spiCheck(N(1), N(2), n > 3 ? N(3) : 4096); return; }
  if (is("eeprog") || is("eecheck")) { if (job != EEP || n < 4 || N(2) + N(3) > 32768 || N(2) % 64) { done(ESP_ERR_INVALID_STATE); return; } eeRun(is("eeprog"), N(1), N(2), N(3)); return; }
  if (is("drive")) { if (n != 2 || N(1) > 3) { done(ESP_ERR_INVALID_ARG); return; } drive = N(1); done(ESP_OK); return; }
  if (is("tries")) { tries = N(1) ? N(1) : 400; esp_log_level_set("i2c.master", tries > 400 ? ESP_LOG_NONE : ESP_LOG_ERROR); done(ESP_OK); return; }
  if (is("off")) { off(); done(ESP_OK); return; }
  off();                                                          // every other command begins from rest
  if (is("lines")) lines();
  else if (is("low")) { bool mine = false; for (int p : PINS) mine |= p == (int)N(1); if (!mine) { done(ESP_ERR_INVALID_ARG); return; } gpio_num_t g = (gpio_num_t)N(1); gpio_set_level(g, 0); gpio_set_direction(g, GPIO_MODE_INPUT_OUTPUT_OD); done(ESP_OK); }
  else if (is("selftest")) selftest();
  else if (is("i2c") && (n == 4 || n == 5) && N(1) >= 10 && N(1) <= 400) { memset((void *)&I, 0, sizeof I); I.khz = N(1); I.seed = N(2); I.gap = N(3); I.every = n == 5 ? N(4) : 0; endRead = false; job = I2C; run(i2cTask); done(ESP_OK); }
  else if (is("uopen") && n == 2 && N(1) >= 1200 && N(1) <= 2000000) { U = {}; U.baud = N(1); esp_err_t e = uOpen(U.baud); job = UART; done(e); }
  else if (is("tally") && n == 3 && N(2) && N(2) < 128) { U = {}; U.baud = 500000; esp_err_t e = uOpen(U.baud); gpio_set_pull_mode((gpio_num_t)FROM_CHIP, GPIO_PULLUP_ONLY); uart_set_rx_full_threshold(UART_NUM_2, 3); memset((void *)&Y, 0, sizeof Y); Y.seed = N(1); Y.n = N(2); job = TALLY; if (e == ESP_OK) run(tallyTask); done(e); }
  else if (is("two") && n == 5 && N(1) >= 1200 && N(1) <= 1000000 && N(4)) { esp_err_t e = twoOpen(N(1), N(2), N(3), N(4)); job = TWO; done(e); }
  else if (is("oled") && n == 4 && N(1) >= 10 && N(1) <= 400) { O = {}; O.khz = N(1); O.seed = N(2); O.gap = N(3); esp_err_t e = oledOpen(); job = OLED; done(e); }
  else if (is("eefind")) eeFind();
  else if (is("eeopen") && n == 2 && N(1) >= 10 && N(1) <= 400) { esp_log_level_set("i2c.master", ESP_LOG_NONE); esp_err_t e = oledOpen(0x50, N(1)); if (obus) { i2c_master_bus_reset(obus); e = i2c_master_probe(obus, 0x50, 50); } job = EEP; done(e); }
  else if (is("spiopen") && n == 2 && N(1) >= 100 && N(1) <= 20000) { W = {}; W.hz = N(1) * 1000; esp_err_t e = spiOpen(); job = SPI; done(e); }
  else if (is("iropen")) { esp_err_t e = irOpen(); job = IR; done(e); }
  else if (is("canopen") && n == 7) { esp_err_t e = canOpen(N(1), a[2], N(3), N(4), N(5), N(6)); job = CAN; done(e); }
  else done(ESP_ERR_NOT_SUPPORTED);
}
void setup() { pr = xSemaphoreCreateMutex(); release(); Serial.begin(115200); delay(20); char s[] = "id"; command(s); }
void loop() {
  static char l[160]; static int n = 0;
  while (Serial.available()) { char c = Serial.read(); if (c == '\n') { l[n] = 0; n = 0; command(l); } else if (n < (int)sizeof l - 1) l[n++] = c; }
  irPoll(); canPoll(); delay(1);
}
