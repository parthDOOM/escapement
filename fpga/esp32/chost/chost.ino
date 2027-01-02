// The C host of sw/chost on an ESP32, for the chip on the FPGA (fpga/esp32/README.md, "The C host"). chostrun.py copies the library and
// three images of `esc header` beside this file, compiles it, writes it to the ESP32 and sends it these lines. Each gets one that begins with "=".
//   free                     every pin an input, as after power-up
//   take HZ BYTES HOW        the pins, SCK at HZ, and a buffer of so many bytes for the library. HOW: 0 to 3 the ESP32's SPI unit, with this
//                            SPI_MISO_DELAY_MODE, left out: one pin after the other, as in sw/chost/example.c
//   status | fault | start | stop | clear
//   load NAME HZ FAIL FLIP   esc_load. The FAILth exchange reports a failure, a bit is turned over in what the FLIPth brings; 0 for none
//   push CTX HEX             each byte as a word, asking again while there is no room
//   pop CTX MS               the words that come in so many ms
//   tape ADDRESS N           read during a run
//   poke                     writes a word of the tape, which a running chip refuses
#include <SPI.h>
#include <soc/spi_reg.h>
#include "escapement.h"
#include "uart.h"
#include "memory.h"
#include "receive.h"

static const int CS_P = 5, SCK_P = 18, MISO_P = 19, MOSI_P = 23;
static uint8_t room[ESC_BUFFER(256)];
static esc_host chip;
static uint32_t sck_hz, frames, fail_at, flip_at;
static int delayed = -1;                                 // SPI_MISO_DELAY_MODE, or -1 for the pins one by one
static char line[700];

static void half() {
  uint32_t began = ESP.getCycleCount(), n = ESP.getCpuFreqMHz() * 1000000 / 2 / sck_hz;
  while (ESP.getCycleCount() - began < n) {}
}

static void by_pins(uint8_t *buf, size_t n) {
  for (size_t i = 0; i < n; i++) {
    uint8_t out = buf[i], in = 0;
    for (int bit = 7; bit >= 0; bit--) {
      digitalWrite(MOSI_P, out >> bit & 1);
      half();
      in = in << 1 | digitalRead(MISO_P);
      digitalWrite(SCK_P, HIGH);
      half();
      digitalWrite(SCK_P, LOW);
    }
    buf[i] = in;
  }
}

static int exchange(void *, uint8_t *buf, size_t n) {
  if (++frames == fail_at) return 1;
  if (delayed >= 0) {
    SPI.beginTransaction(SPISettings(sck_hz, MSBFIRST, SPI_MODE0));
    REG_SET_FIELD(SPI_CTRL2_REG(3), SPI_MISO_DELAY_MODE, delayed);
  }
  digitalWrite(CS_P, LOW);
  delayMicroseconds(1);
  if (delayed >= 0) SPI.transfer(buf, n);
  else by_pins(buf, n);
  delayMicroseconds(1);
  digitalWrite(CS_P, HIGH);
  if (delayed >= 0) SPI.endTransaction();
  delayMicroseconds(1);
  if (frames == flip_at) buf[n - 1] ^= 1;
  return 0;
}

static void release() {
  SPI.end();
  for (int p : {CS_P, SCK_P, MOSI_P, MISO_P}) pinMode(p, INPUT);
}

static void load(char *name, uint32_t hz) {
  static uint32_t words[1024];
  static esc_image changed;
  const esc_image *m = !strcmp(name, "uart") ? &uart : !strcmp(name, "memory") ? &memory : !strcmp(name, "receive") ? &receive : &changed;
  if (m == &changed) {                                   // the UART's image with one bit changed
    memcpy(words, uart.words, 4 * uart.count[0]);
    words[3] ^= 1;
    changed = uart;
    changed.words = words;
  }
  uint32_t before = frames, t = micros();
  esc_result r = esc_load(&chip, m, hz);
  t = micros() - t;
  Serial.printf("= %d %u %u %s\n", r, (unsigned)(frames - before), (unsigned)t, esc_says(r));
}

static void push(unsigned k, const char *hex) {
  unsigned sent = 0, full = 0;
  esc_result r = ESC_OK;
  for (unsigned v; sscanf(hex, "%2x", &v) == 1; hex += 2, sent++) {
    uint32_t began = millis();
    while ((r = esc_push(&chip, k, v)) == ESC_FULL && millis() - began < 100) full++;
    if (r) break;
  }
  Serial.printf("= %d %u %u\n", r, sent, full);
}

static void pop(unsigned k, uint32_t ms) {
  static uint32_t got[256];
  unsigned n = 0;
  esc_result r = ESC_OK;
  for (uint32_t began = millis(); millis() - began < ms && n < 256;) {
    r = esc_pop(&chip, k, &got[n]);
    if (r == ESC_OK) n++;
    else if (r != ESC_EMPTY) break;
  }
  Serial.printf("= %d", r == ESC_EMPTY ? ESC_OK : r);
  for (unsigned i = 0; i < n; i++) Serial.printf(" %x", (unsigned)got[i]);
  Serial.println();
}

static void answer(char *s) {
  char a[16] = "", b[600] = "";
  unsigned x = 0, y = 0, z = 0;
  int n = sscanf(s, "%15s %599s %u %u %u", a, b, &x, &y, &z);
  auto is = [&](const char *w) { return !strcmp(a, w); };
  auto plain = [](esc_result r) { Serial.printf("= %d\n", r); };
  if (is("free")) { release(); Serial.println("= 0 chost, " __DATE__ " " __TIME__ ", compiler " __VERSION__); }
  else if (is("take") && n >= 3) {
    release();
    sck_hz = atoi(b);
    delayed = n == 4 ? (int)y & 3 : -1;
    digitalWrite(CS_P, HIGH);
    pinMode(CS_P, OUTPUT);
    if (delayed >= 0) SPI.begin(SCK_P, MISO_P, MOSI_P, -1);
    else {
      digitalWrite(SCK_P, LOW);
      pinMode(SCK_P, OUTPUT);
      pinMode(MOSI_P, OUTPUT);
    }
    plain(x > sizeof room ? ESC_ARGUMENT : esc_open(&chip, exchange, nullptr, room, x));
  }
  else if (!chip.exchange) Serial.println("= -1 take the pins first");
  else if (is("load") && n == 5) { fail_at = y ? frames + y : 0, flip_at = z ? frames + z : 0; load(b, x); fail_at = flip_at = 0; }
  else if (is("push") && n >= 2) { char hex[520]; sscanf(s, "%*s %*s %519s", hex); push(atoi(b), hex); }
  else if (is("pop") && n == 3) pop(atoi(b), x);
  else if (is("start")) plain(esc_start(&chip));
  else if (is("stop")) plain(esc_stop(&chip));
  else if (is("clear")) plain(esc_clear_error(&chip));
  else if (is("poke")) { uint32_t w = 0; plain(esc_write_tape(&chip, 250, &w, 1)); }
  else if (is("status")) {
    esc_status t;
    esc_result r = esc_read_status(&chip, &t);
    Serial.printf("= %d %u %u %u %u %u%u%u%u\n", r, t.version, t.running, t.fault, t.host_error, t.context[0], t.context[1], t.context[2], t.context[3]);
  }
  else if (is("fault")) {
    esc_fault f;
    esc_result r = esc_read_fault(&chip, &f);
    Serial.printf("= %d %u %u %u %u %u\n", r, f.valid, f.cause, f.context, f.address, (unsigned)f.tick);
  }
  else if (is("tape") && n == 3 && x <= 32) {
    uint32_t w[32] = {0};
    esc_result r = esc_read_tape(&chip, atoi(b), w, x);
    Serial.printf("= %d", r);
    for (unsigned i = 0; i < x; i++) Serial.printf(" %x", (unsigned)w[i]);
    Serial.println();
  }
  else Serial.println("= -1 what?");
}

void setup() {
  release();
  Serial.setRxBufferSize(1024);
  Serial.begin(115200);
}

void loop() {
  static size_t n;
  while (Serial.available()) {
    char c = Serial.read();
    if (c != '\n' && n < sizeof line - 1) { line[n++] = c; continue; }
    line[n] = 0;
    n = 0;
    answer(line);
  }
}
