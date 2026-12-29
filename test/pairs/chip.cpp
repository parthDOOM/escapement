// The two UART programs of firmware/pairs on the complete chip (tt_um_escapement, RTL), as a Pico has them: loaded, fed and asked
// over the host port only, with the pin read on every clock and held to firmware/pairs/uart-slots.md. run.py writes the jobs to
// stdin; each prints one line.
#include "Vtt_um_escapement.h"
#include "verilated.h"
#include <cstdio>
#include <deque>
#include <iostream>
#include <map>
#include <memory>
#include <random>
#include <sstream>
#include <string>
#include <vector>
using namespace std;
typedef vector<uint8_t> Bytes;
typedef vector<pair<uint64_t, int>> Trace;                 // (tick, 2 * driven + level) at each change of the pin
struct Fail { string why; };

struct Chip {
  unique_ptr<VerilatedContext> cx; unique_ptr<Vtt_um_escapement> d;
  uint64_t t = 0; int cs = 1, sck = 0, mosi = 0, pin = 0; Trace tr; bool rec = false;
  // the receiver: every tick of a frame against the page (uart-slots.md)
  bool judge = false; uint64_t slot = 4096, bit = 217, base = 0, t0 = 0; long late = 0, worst = 0; int tardy = 0, loose = 0, st = 0, byte = 0, lvl = 1, seen = 0; deque<int> want; uint64_t got = 0;
  Chip() : cx(new VerilatedContext), d(new Vtt_um_escapement(cx.get())) {
    d->ena = 1; d->rst_n = 0; d->uio_in = 0xFF; drive(); for (int i = 0; i < 10; i++) tick(); d->rst_n = 1; for (int i = 0; i < 10; i++) tick();
  }
  void drive() { d->ui_in = cs | sck << 1 | mosi << 2 | 0xF8; }
  void tick() {
    d->clk = 0; d->eval(); d->clk = 1; d->eval(); t++;
    int p = (d->uio_oe & 1) << 1 | (d->uio_oe & d->uio_out & 1);
    if (rec && p != pin) tr.push_back({t, p});
    pin = p; int l = p == 2 ? 0 : 1; d->uio_in = 0xFE | l;
    if (judge) listen(p, l);
  }
  void listen(int p, int l) {
    if (seen && !(p & 2) && !loose) throw Fail{"pin released"};
    if (!seen && p >> 1 && !base) base = t;                // the first drive is at a slot's first tick
    seen |= p >> 1;
    if (!st) {
      if (!l) { t0 = t; st = 1; byte = 0; lvl = 0; long off = (long)((t0 - base) % slot) - 128;
        // a program that was late before it was stopped: its start bit falls at the takeover; every later edge is judged to the tick
        if (tardy && off > 0 && off < (long)bit / 2) { late++; if (off > worst) worst = off; t0 -= off; off = 0; }
        if (off) throw Fail{"start bit off the grid by " + to_string(off)}; }
    } else {
      uint64_t n = (t - t0) / bit, r = (t - t0) % bit;
      if (r == 0) { lvl = l; if (n >= 1 && n <= 8) byte |= l << (n - 1); }
      else if (l != lvl) throw Fail{"edge inside a bit"};
      if (n == 9 && !l) throw Fail{"no stop bit"};
      if (n == 9 && r == bit - 1) { st = 0; if (want.empty()) throw Fail{"a byte nobody sent"}; if (want.front() != byte) throw Fail{"wrong byte"}; want.pop_front(); got++; }
    }
  }
  void idle(uint64_t n) { while (n--) tick(); }
  void until(uint64_t at) { while (t < at) tick(); }
  Bytes xfer(const Bytes &f) {                             // 8 ticks a bit, the fastest the page allows
    Bytes r; cs = 0; drive(); idle(4);
    for (uint8_t b : f) { int v = 0;
      for (int i = 7; i >= 0; i--) { mosi = b >> i & 1; drive(); idle(4); v = v << 1 | (d->uo_out & 1); sck = 1; drive(); idle(4); sck = 0; drive(); }
      r.push_back(v); }
    idle(4); cs = 1; drive(); idle(4); return r;
  }
  uint32_t dbg(int c, int s) { Bytes r = xfer({0x30, (uint8_t)((s & 16) << 2 | c << 4 | (s & 15)), 0, 0, 0, 0, 0}); return r[6] | r[5] << 8 | r[4] << 16 | (uint32_t)r[3] << 24; }
  Bytes status() { Bytes r = xfer({0, 0, 0, 0}); return r; }
  void push(uint32_t w) { xfer({0x40, 0, (uint8_t)(w >> 24), (uint8_t)(w >> 16), (uint8_t)(w >> 8), (uint8_t)w}); }
};
static const int PUSH = 8 + 48 * 8;                        // from the start of a push frame to about its strobe

struct Job { string name, mode; map<string, long> k; vector<Bytes> load; };
long opt(const Job &j, const string &n, long d) { auto i = j.k.find(n); return i == j.k.end() ? d : i->second; }
static map<string, Trace> golden;

// random words, their frames often ending around a slot's decision; `kill` > 0 stops a random copy about every
// `kill` words at a random tick and starts it again alone; `lone`: the second copy is stopped for good before the first word
string traffic(Job &j) {
  Chip c; mt19937_64 g(opt(j, "seed", 1)); auto R = [&](uint64_t a, uint64_t b) { return a + g() % (b - a + 1); };
  c.slot = opt(j, "slot", 4096); c.bit = opt(j, "bit", 217); long words = opt(j, "words", 100), kill = opt(j, "kill", 0), lone = opt(j, "lone", 0), mask = opt(j, "mask", 0);
  bool duo = opt(j, "pair", 1); long stops = 0, asks = 0, faults = 0, took = 0, lead = 0; ostringstream o; string why = "ok"; long sent = 0, lost = 0, back = 0; long crash = opt(j, "crash", 0);
  try {
    for (auto &f : j.load) c.xfer(f);
    c.base = opt(j, "base", 0); c.judge = true; c.tardy = crash; 
    auto flag = [&]() { asks++; uint32_t v = c.dbg(0, 28); if (v & 8) throw Fail{"FLAG"}; return v; };
    auto alive = [&](const Bytes &r) { if (r[0] & 0x10) throw Fail{"host error"}; if ((r[0] & 0x20) && !crash) throw Fail{"a context faulted"}; };
    auto settle = [&]() { c.idle(2 * c.slot + 64); c.xfer({0x50, 2}); };
    settle(); if (lone) { c.xfer({0x22, 2}); c.loose = 1; }
    while (sent < words) {
      Bytes s = c.status(); alive(s);
      if (crash && duo && ((s[1] & 3) == 3 || (s[1] >> 2 & 3) == 3)) {          // a copy faulted by itself: the host starts it again
        faults++; int who = (s[1] & 3) == 3 ? 1 : 2; if ((s[1] & 3) == 3 && (s[1] >> 2 & 3) == 3) throw Fail{"both faulted"};
        if (lone) { c.idle(3 * c.slot); lost += c.want.size(); c.want.clear(); }
        while (c.want.size()) c.tick(); c.xfer({0x23, (uint8_t)who}); settle(); alive(c.status());
        if (!lone && (long)(c.dbg(0, 28) & 1) != opt(j, "bug", 0)) {              // give the pin back to the program with the bug
          c.xfer({0x25, 5}); c.idle(1200); if ((long)(c.dbg(0, 28) & 1) != opt(j, "bug", 0)) throw Fail{"no swap"}; back++; }
        continue; }
      if (kill && duo && !lone && sent && R(1, kill) == 1) {
        flag(); int who = R(1, 2); uint32_t v = c.dbg(0, 28); c.idle(R(0, c.slot)); c.xfer({0x22, (uint8_t)who}); stops++;
        took += (int)((v & 1) + 1) == who; lead += who == 1;
        for (int i = R(0, 3); i-- && sent < words;) { while (c.status()[2] & 0x10) ; uint32_t w = g(); c.want.push_back(w & 255); c.push(w); sent++; c.idle(R(0, 3000)); }
        while (c.want.size()) c.tick();
        c.xfer({0x23, (uint8_t)who}); settle(); alive(c.status()); continue; }
      if (s[2] & 0x10) { c.idle(R(1, 400)); continue; }                          // the mailbox is full
      uint64_t k = g() % 4;
      if (k < 2) { uint64_t at = c.base + ((c.t + PUSH - c.base) / c.slot + 1) * c.slot + R(0, 40) - 20 - PUSH; if (at > c.t) c.until(at); }
      else if (k == 2) c.idle(R(0, 2 * c.slot));
      uint32_t w = g() & ~(uint32_t)mask; c.want.push_back(w & 255); c.push(w); sent++;
      if (duo && !lone && !crash && sent % 32 == 0) flag();
    }
    if (lone) { c.idle(3 * c.slot); lost += c.want.size(); c.want.clear(); }
    while (c.want.size() ) { c.tick(); if (!(c.t % (1 << 22))) throw Fail{"words missing"}; }
    c.idle(c.slot); if (duo && !lone && !crash) flag(); alive(c.status());
    if (uint32_t w = c.dbg(0, 27)) throw Fail{"tripwire " + to_string(w)};
  } catch (Fail &f) { why = f.why; }
  o << j.name << " | " << why << " | sent " << sent << " got " << c.got << " stops " << stops << " (driver " << took << ", lead " << lead << ") crashes " << faults << " lost " << lost << " late starts " << c.late << " worst " << c.worst << " swaps " << back << " flag reads " << asks << " ticks " << c.t;
  return o.str();
}

// a planted bug: words at fixed ticks, so that a changed program changes nothing but itself. Twice: from the start, and after the changed
// context was stopped and started again. The two slots after a start do not count, as in the page.
string fixed(Job &j) {
  Chip c; mt19937_64 g(opt(j, "seed", 1)); c.slot = opt(j, "slot", 4096); bool duo = opt(j, "pair", 1); int who = opt(j, "who", 1), n = opt(j, "words", 10);
  uint32_t flag = 0; Bytes s;
  Trace cmp; uint64_t from = 0; c.rec = true; string st;
  auto part = [&]() {
    c.idle(2 * c.slot + 64); c.xfer({0x50, 2});
    from = c.t; int p0 = c.pin; c.tr.clear(); cmp.push_back({from, p0});
    uint64_t at = c.t;
    for (int i = 0; i < n; i++) { at += c.slot + (g() % 3 ? g() % 600 : g() % (2 * c.slot)); c.until(at); c.push(g()); at = c.t; }
    c.idle(3 * c.slot); for (auto &x : c.tr) cmp.push_back(x);
    uint32_t v = c.dbg(0, 28); if (duo) flag |= v & 8; s = c.status(); st += "IRHF"[s[1] >> (who == 2 ? 2 : 0) & 3]; };
  for (auto &f : j.load) c.xfer(f);
  c.t = 0;                                                 // from START on, as the chip counts: a longer program loads longer
  part(); c.idle(g() % c.slot); c.xfer({0x22, (uint8_t)who}); c.idle(1000); c.xfer({0x23, (uint8_t)who}); part();
  string key = "g" + to_string(opt(j, "ref", 0)); ostringstream o; uint32_t v = duo ? c.dbg(0, 28) : 0;
  if (opt(j, "golden", 0)) { golden[key] = cmp; o << j.name << " | golden | " << cmp.size() << " changes, flag " << (flag ? 1 : 0) << " state " << st; return o.str(); }
  const Trace &w = golden[key]; bool same = w == cmp;
  o << j.name << " | pins " << (same ? "same" : "differ") << " | flag " << (flag ? 1 : 0) << " | state " << st << " | driver " << (v & 1) << " | err " << (s[0] >> 4 & 1);
  return o.str();
}

int main() {
  string line; Job j; ios::sync_with_stdio(false);
  while (getline(cin, line)) {
    istringstream in(line); string w; in >> w;
    if (w == "job") { j = Job(); in >> j.name >> j.mode; string kv; while (in >> kv) { auto e = kv.find('='); j.k[kv.substr(0, e)] = stol(kv.substr(e + 1)); } }
    else if (w == "f") { string h; in >> h; Bytes b; for (size_t i = 0; i < h.size(); i += 2) b.push_back(stoi(h.substr(i, 2), 0, 16)); j.load.push_back(b); }
    else if (w == "go") {
      cout << (j.mode == "traffic" ? traffic(j) : fixed(j)) << endl;
    }
  }
}
