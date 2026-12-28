// What needs no hardware: the test data (the same as in espside.py and run.py) and the NEC decoder. test_logic.cpp runs it on the laptop.
#pragma once
#include <stdint.h>
#include <string.h>

static inline uint32_t mix(uint32_t x) {
  x = (x ^ (x >> 16)) * 0x45D9F3Bu; x = (x ^ (x >> 16)) * 0x45D9F3Bu;
  return x ^ (x >> 16);
}
static inline uint32_t rnd(uint32_t seed, uint32_t i) { return mix(seed * 0x9E3779B9u + i); }
static inline uint8_t byteAt(uint32_t seed, uint32_t i) { return rnd(seed, i >> 2) >> (8 * (i & 3)); }

// CAN frame i of a sequence: 0 to 8 bytes; `mixed` 1: half of them with a 29-bit identifier; 2 to 5: 11 bits, the last two bits are `mixed` - 2, so that
// the nodes that send on one bus never share an identifier
struct Can { uint32_t id; uint8_t ext, dlc, d[8]; };
static inline Can canFrame(uint32_t seed, uint32_t i, uint8_t mixed) {
  uint32_t a = rnd(seed, 4 * i), b = rnd(seed, 4 * i + 1), c = rnd(seed, 4 * i + 2), e = rnd(seed, 4 * i + 3);
  Can f; memset(&f, 0, sizeof f);
  f.ext = mixed == 1 && (a >> 31); f.id = f.ext ? e & 0x1FFFFFFFu : a & 0x7FFu; if (mixed > 1) f.id = (f.id & ~3u) | (mixed - 2); f.dlc = ((a >> 11) & 0xFFFF) % 9;
  for (int k = 0; k < f.dlc; k++) f.d[k] = (k < 4 ? b : c) >> (8 * (3 - (k & 3)));
  return f;
}
// SPI frame i of a sequence that a W25Q flash only reads for: its identification, its status, Write Disable, or Read Data with 1 to 64 bytes. The bytes
// after the instruction and address are random, since the flash ignores them. true: `hide`, /CS stays high and nobody may take the frame
static inline int spiFrame(uint32_t seed, uint32_t i, uint8_t *d, bool &hide) {
  uint32_t a = rnd(seed, 2 * i), b = rnd(seed, 2 * i + 1); int k = a & 7, n = k == 0 ? 4 : k == 1 ? 2 : k == 2 ? 1 : 5 + (int)(a >> 8 & 63);
  hide = a >> 28 == 0; for (int j = 1; j < n; j++) d[j] = byteAt(b, j);
  d[0] = k == 0 ? 0x9F : k == 1 ? 0x05 : k == 2 ? 0x04 : 0x03; if (k > 2) d[1] &= 0x3F;
  return n;
}
static inline bool sameCan(const Can &x, const Can &y) { return x.id == y.id && x.ext == y.ext && x.dlc == y.dlc && !memcmp(x.d, y.d, x.dlc); }

// The frames that arrive are frames next, next + 1, ... of a sequence: count what is missing, doubled or changed
struct CanCheck {
  uint32_t seed = 0, next = 0, good = 0, missed = 0, twice = 0, wrong = 0; uint8_t mixed = 0;
  int take(const Can &f) {                                       // 0 good, 1 after a gap, 2 the last one again, 3 no frame of the sequence
    if (sameCan(f, canFrame(seed, next, mixed))) { next++; good++; return 0; }
    if (next && sameCan(f, canFrame(seed, next - 1, mixed))) { twice++; return 2; }
    for (uint32_t k = 1; k <= 16; k++)
      if (sameCan(f, canFrame(seed, next + k, mixed))) { missed += k; next += k + 1; good++; return 1; }
    wrong++; return 3;
  }
};

// Pulses of a carrier on the pin, gathered into bursts: edge() for each edge with its time in timer ticks
struct Burst { uint32_t start, end, onMin, onMax, perMin, perMax; uint16_t n; };
struct Bursts {
  uint32_t gap = 40 * 80, up = 0, glitches = 0; bool high = false, open = false; Burst b;
  // true: `out` is a burst that has ended
  inline __attribute__((always_inline)) bool edge(bool rising, uint32_t t, Burst &out) {
    bool done = false;
    if (rising == high) glitches++;                              // an edge was lost
    high = rising;
    if (rising) {
      if (open && t - up <= gap) { uint32_t p = t - up; if (p < b.perMin) b.perMin = p; if (p > b.perMax) b.perMax = p; b.n++; }
      else {
        if (open) { out = b; done = true; }
        b.start = t; b.end = t; b.onMin = b.perMin = 0xFFFFFFFFu; b.onMax = b.perMax = 0; b.n = 1; open = true;
      }
      up = t;
    } else if (open) { uint32_t w = t - up; b.end = t; if (w < b.onMin) b.onMin = w; if (w > b.onMax) b.onMax = w; }
    return done;
  }
  bool flush(uint32_t now, uint32_t quiet, Burst &out) {         // the last burst of a frame has none after it
    if (!open || high || now - b.end < quiet) return false;
    out = b; open = false; return true;
  }
};

// NEC frames from bursts (Vishay 80071; windows of a quarter of a unit of 562.5 us, so tighter than a remote's receiver needs)
struct Nec {
  uint32_t us = 80, word = 0, last = 0, leaderAt = 0, badShape = 0; int state = 0;   // 0 wait for a leader, 1.. bits, 100 the repeat's stop
  static bool near(uint32_t x, uint32_t want, uint32_t tol) { return x + tol >= want && x <= want + tol; }
  // 0 nothing yet, 1 a frame in `word`, 2 a repeat code
  int feed(const Burst &b) {
    uint32_t len = (b.end - b.start) / us, space = (b.start - last) / us; last = b.end;
    if (near(len, 9000, 300)) { if (state > 0) badShape++; state = 1; word = 0; leaderAt = b.start; return 0; }
    if (state == 0) { badShape++; return 0; }
    if (!near(len, 562, 60)) { badShape++; state = 0; return 0; }
    if (state == 1) {                                            // the first burst after the leader
      if (near(space, 4500, 150)) { state = 2; return 0; }
      if (near(space, 2250, 100)) { state = 0; return 2; }
      badShape++; state = 0; return 0;
    }
    // the space before burst k + 2 is bit k: 562.5 us for a 0, 1687.5 for a 1
    if (near(space, 562, 60)) word >>= 1; else if (near(space, 1687, 80)) word = word >> 1 | 0x80000000u; else { badShape++; state = 0; return 0; }
    if (++state == 34) { state = 0; return 1; }
    return 0;
  }
};
