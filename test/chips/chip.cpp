// A translated chip's program on the complete Escapement (tt_um_escapement, RTL): loaded over the host port as a Pico does it, then
// fed a list of input words, with its outputs written down after every step. run.py writes the jobs to stdin and compares.
#include "Vtt_um_escapement.h"
#include "verilated.h"
#include <cstdio>
#include <iostream>
#include <map>
#include <memory>
#include <sstream>
#include <string>
#include <vector>
using namespace std;
typedef vector<uint8_t> Bytes;

// what the Pico's pins do on the bench (escmodels/pio.py): the levels it drives (kind 0) or which pins it drives (1), and when it looks (2)
struct Event { uint64_t tick; int kind; uint32_t mask, value; };

struct Chip {
  unique_ptr<VerilatedContext> cx; unique_ptr<Vtt_um_escapement> d;
  uint64_t t = 0, ran = 0; int cs = 1, sck = 0, mosi = 0, a = 0xFF, b = 0, od = 0;   // a, b: what the world drives on each bank
  uint64_t rise = 0, was_low[8] = {}; int held = 0;                          // the bench: a pin that nobody drives is high `rise` ticks later; `held` ones the world drives
  Chip() : cx(new VerilatedContext), d(new Vtt_um_escapement(cx.get())) {
    d->ena = 1; d->rst_n = 0; d->uio_in = 0xFF; drive(); for (int i = 0; i < 10; i++) tick(); d->rst_n = 1; for (int i = 0; i < 10; i++) tick();
  }
  void drive() { d->ui_in = cs | sck << 1 | mosi << 2 | b << 3; }
  void tick() {
    d->clk = 0; d->eval(); d->clk = 1; d->eval(); t++;
    if (!(d->uo_out & 4)) ran = t + 1;                                       // the tick at which RUN rises, or last rose
    int out = d->uio_out, oe = d->uio_oe, low = oe & ~out & od, full = oe & ~od;
    d->uio_in = ((a & ~full) | (out & full)) & ~low;                         // an open-drain pin: anybody can pull it low
    for (int i = 0; rise && i < 8; i++) {
      if (!(d->uio_in >> i & 1)) was_low[i] = t;
      else if (!((full | held) >> i & 1) && t - was_low[i] < rise) d->uio_in &= ~(1 << i); }
  }
  Bytes xfer(const Bytes &f) {
    Bytes r; cs = 0; drive(); idle(4);
    for (uint8_t x : f) { int v = 0;
      for (int i = 7; i >= 0; i--) { mosi = x >> i & 1; drive(); idle(4); v = v << 1 | (d->uo_out & 1); sck = 1; drive(); idle(4); sck = 0; drive(); }
      r.push_back(v); }
    idle(4); cs = 1; drive(); idle(4); return r;
  }
  void idle(uint64_t n) { while (n--) tick(); }
};

int main() {
  string line; map<string, long> k; string name; vector<Bytes> load; vector<int> words; vector<Event> events;
  ios::sync_with_stdio(false);
  while (getline(cin, line)) {
    istringstream in(line); string w; in >> w;
    if (w == "job") { k.clear(); load.clear(); words.clear(); events.clear(); in >> name; string kv; while (in >> kv) { auto e = kv.find('='); k[kv.substr(0, e)] = stol(kv.substr(e + 1)); } }
    else if (w == "f") { string h; in >> h; Bytes b; for (size_t i = 0; i < h.size(); i += 2) b.push_back(stoi(h.substr(i, 2), 0, 16)); load.push_back(b); }
    else if (w == "w") { string h; in >> h; for (size_t i = 0; i < h.size(); i += 4) words.push_back(stoi(h.substr(i, 4), 0, 16)); }   // bank B, bank A
    else if (w == "e") { Event e; in >> e.tick >> e.kind >> hex >> e.mask >> e.value; events.push_back(e); }
    else if (w == "go") {
      // kind 0: a clock pin; 1: any change; 2: the program's own time; 3: how long after loading, and after RUN, a pin is first driven;
      // 4: the bench, its events counted from the rise of RUN
      Chip c; int kind = k["kind"], clk = k["clk"], idle = k["idle"], mine = k["mine"]; uint64_t P = k["period"], high = k["high"], wait = k["wait"];
      c.od = k["od"];
      auto set = [&](int v) { c.b = v >> 8; c.drive(); c.a = (v & mine) | (0xFF & ~mine); };
      if (kind == 4) c.b = 0, c.drive(); else set((words[0] & ~clk) | idle);
      for (auto &f : load) c.xfer(f);
      string seen; char s[12];
      auto note = [&]() { snprintf(s, 12, "%02x%02x%02x", (unsigned)c.d->uio_out, (unsigned)c.d->uio_oe, (unsigned)c.d->uo_out >> 3); seen += s; };
      if (kind == 3) { uint64_t t0 = c.t; while (!c.d->uio_oe) c.tick(); cout << name << " 0 " << c.t - t0 << " " << c.t - c.ran << endl; continue; }
      if (kind == 4) {
        uint32_t level = 0, dir = 0; c.rise = k["rise"]; auto bank = [](uint32_t g) { return int((g >> 9 & 1) | (g >> 18 & 31) << 1 | (g >> 26 & 3) << 6); };
        for (auto &e : events) {
          while (c.t < c.ran + e.tick) c.tick();
          if (e.kind == 0) level = (level & ~e.mask) | e.value; else if (e.kind == 1) dir = (dir & ~e.mask) | e.value;
          else { uint32_t p = c.d->uio_in, o = c.d->uo_out, r = (p & 1) | o << 1 | (p >> 1 & 31) << 9 | (p >> 6) << 17; snprintf(s, 12, "%05x", r); seen += s; }
          uint32_t g = level | ~(dir | 0x1F0u | k["drives"]); c.b = level >> 4 & 31; c.drive(); c.a = bank(g); c.held = bank((dir | k["drives"]) & level); }
        Bytes st = c.xfer({0, 0, 0, 0}); cout << name << " " << (st[0] & 0x30) << " " << c.t << " " << seen << endl; continue; }
      if (kind == 2) {
        uint64_t first = c.t + k["first"];                 // the tick of the program's first sample
        uint64_t at = first + wait * P, lead = k["lead"];  // a word is there `lead` ticks before its sample; its outputs are read
        for (size_t i = 0; i <= words.size(); i++, at += P) {     // `lead` ticks after the next one
          while (c.t < at - lead) c.tick();
          if (i < words.size()) set(words[i]);
          while (c.t < at + lead) c.tick();
          if (i) note(); }
      } else {
        c.idle(200 + wait);
        for (size_t i = 0; i <= words.size(); i++) {
          int v = words[min(i, words.size() - 1)];
          if (kind == 0) { set((v & ~clk) | idle); c.idle(P - high); if (i) note(); set((v & ~clk) | (clk ^ idle)); c.idle(high); }
          else { if (i) note(); set(v); c.idle(P); }
        }
      }
      Bytes st = c.xfer({0, 0, 0, 0});
      cout << name << " " << (st[0] & 0x30) << " " << c.t << " " << seen << endl;
    }
  }
}
