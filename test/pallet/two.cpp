// Two complete chips (tt_um_escapement, RTL) on one wire, each with a clock of its own: the controller's end of Pallet and the far end.
// Loaded, stopped and started over their host ports only. A receiver written from firmware/pallet/pallet.md reads both sides of the
// wire tick by tick. run.py writes the jobs to stdin; each prints its words and one line of what was measured.
#include "Vtt_um_escapement.h"
#include "verilated.h"
#include <algorithm>
#include <cmath>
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
struct Fail { string why; };

struct World;
struct Chip {
  unique_ptr<VerilatedContext> cx; unique_ptr<Vtt_um_escapement> d; World *w; int me;
  double T = 20000, at = 0; int phase = 0; uint64_t t = 0;            // ps; the next edge, and which one it is; ticks so far
  int cs = 1, sck = 0, mosi = 0, out = 0xFF, oe = 0;
  deque<pair<double, int>> line;                                       // when this end changed the wire: 0, 1, or 2 for let go
  vector<int> run; uint64_t from = 0; double start = 0;                // the frame that is being sent, a level a tick
  Chip(World *w, int me) : cx(new VerilatedContext), d(new Vtt_um_escapement(cx.get())), w(w), me(me) { d->ena = 1; d->rst_n = 0; line.push_back({-1e18, 2}); }
  void edge();
  void idle(uint64_t n);
  Bytes xfer(const Bytes &f) {
    Bytes r; cs = 0; idle(4);
    for (uint8_t b : f) { int v = 0;
      for (int i = 7; i >= 0; i--) { mosi = b >> i & 1; idle(4); v = v << 1 | (d->uo_out & 1); sck = 1; idle(4); sck = 0; }
      r.push_back(v); }
    idle(4); cs = 1; idle(4); return r;
  }
  void push(int c, uint32_t v) { xfer({0x40, (uint8_t)c, (uint8_t)(v >> 24), (uint8_t)(v >> 16), (uint8_t)(v >> 8), (uint8_t)v}); }
};
struct Sent { int who; uint64_t tick; double start, end; uint32_t word; };
struct World {
  Chip a{this, 0}, b{this, 1}; double now = 0, delay = 5000, n0 = 0, n1 = 0; mt19937_64 g{1}; vector<Sent> log; long clash = 0;
  vector<pair<double, int>> pins; int last = -1;                       // the far end's pins 1 to 7: when, and levels << 8 | driven
  int side(Chip &c, double t) { for (auto i = c.line.rbegin(); i != c.line.rend(); ++i) if (i->first <= t) return i->second; return 2; }
  int level(int me, double t) {
    int own = side(me ? b : a, t), far = side(me ? a : b, t - delay);
    if (own < 2 && far < 2 && own != far) clash++;
    int l = own < 2 ? own : far < 2 ? far : 1;
    if (t >= n0 && t < n1) { uint64_t h = (uint64_t)(t / 50000) * 0x9E3779B97F4A7C15ull; l ^= h >> 61 & 1; }
    return l;
  }
  void step() { Chip &c = a.at <= b.at ? a : b; now = c.at; c.edge(); }
  void until(double t) { while (min(a.at, b.at) < t) step(); }
  // a frame as pallet.md has it, from the levels its sender drove, 2 ticks a half bit
  void frame(Chip &c) {
    auto &r = c.run; if (r.size() != 256) throw Fail{"a frame of " + to_string(r.size()) + " ticks from end " + to_string(c.me)};
    int bit[64]; for (int i = 0; i < 64; i++) { int l = r[4 * i], h = r[4 * i + 2];
      if (r[4 * i + 1] != l || r[4 * i + 3] != h || l == h) throw Fail{"not a Manchester bit"}; bit[i] = h; }
    uint32_t head = 0, word = 0, crc = 0xFFFF, sum = 0;
    for (int i = 0; i < 16; i++) head |= bit[i] << i;
    for (int i = 0; i < 32; i++) { word |= (uint32_t)bit[16 + i] << i; int x = crc >> 15 ^ bit[16 + i]; crc = crc << 1 & 0xFFFF; if (x) crc ^= 0x1021; }
    for (int i = 0; i < 16; i++) sum = sum << 1 | bit[48 + i];
    if (head != 0xD555) throw Fail{"header"}; if (sum != crc) throw Fail{"CRC"};
    log.push_back({c.me, c.from, c.start, now, word});
  }
};
void Chip::edge() {
  d->uio_in = 0xFE | w->level(me, w->now); d->ui_in = cs | sck << 1 | mosi << 2 | 0xF8;
  if (!phase) { d->clk = 0; d->eval(); phase = 1; at += T / 2; return; }
  d->clk = 1; d->eval(); phase = 0; at += T / 2; t++;
  if (t == 10) d->rst_n = 1;
  int o = d->uio_out, e = d->uio_oe, l = e & 1 ? o & 1 : 2;
  if (l != line.back().second) { line.push_back({w->now, l}); if (line.size() > 64) line.pop_front(); }
  if (l < 2) { if (run.empty()) { from = t; start = w->now; } run.push_back(l); if (run.size() > 256) throw Fail{"the wire held too long"}; }
  else if (!run.empty()) { w->frame(*this); run.clear(); }
  if (me) { int p = (o & e & 0xFE) << 8 | (e & 0xFE); if (p != w->last) w->pins.push_back({w->now, p}); w->last = p; }
}
void Chip::idle(uint64_t n) { uint64_t e = t + n; while (t < e) w->step(); }

struct Job { string name; map<string, double> k; vector<Bytes> load[2]; };

string play(Job &j) {
  auto opt = [&](const string &n, double d) { auto i = j.k.find(n); return i == j.k.end() ? d : i->second; };
  World w; w.g.seed((uint64_t)opt("seed", 1)); auto R = [&](double a, double b) { return a + (b - a) * (w.g() % 1000001) / 1e6; };
  w.a.T = 20000 * (1 + opt("ppm_a", 0) * 1e-6); w.b.T = 20000 * (1 + opt("ppm_b", 0) * 1e-6); w.b.at = opt("phase", 7000); w.delay = opt("delay", 5000);
  double beat = 750 * w.a.T, len = opt("beats", 100) * beat; long stops = 0; string why = "ok", stopped; ostringstream o;
  try {
    w.until(20 * 20000);
    for (auto &f : j.load[1]) w.b.xfer(f);                              // the far end first: it waits
    for (auto &f : j.load[0]) w.a.xfer(f);
    double t0 = w.now; w.a.push(2, (uint32_t)opt("ref", 30000));
    int mode = opt("mode", 0); double load_at = opt("load_at", 0); bool loaded = !load_at;
    if (mode == 3) { w.n0 = t0 + len / 3; w.n1 = w.n0 + opt("noise", 40e6); }
    double next = mode ? t0 + R(20, 30) * beat : 1e30;
    static const int WHO[6][2] = {{0, 0}, {0, 1}, {0, 2}, {0, 3}, {1, 0}, {1, 1}};
    while (w.now < t0 + len) {
      if (!loaded && w.now > t0 + load_at * beat) { w.b.push(2, (uint32_t)opt("load", 9000)); loaded = true; }
      if ((mode == 1 || mode == 2) && w.now > next) {
        int only = opt("who", -1); const int *x = WHO[only >= 0 ? only : (int)(w.g() % 6)]; Chip &c = x[0] ? w.b : w.a; w.until(w.now + R(0, 1) * beat);
        c.xfer({0x22, (uint8_t)(1 << x[1])}); stops++; char at[40]; snprintf(at, 40, "%d%d@%.3f", x[0], x[1], (w.now - w.log.front().start) / beat); stopped += at;
        if (mode == 1) { next = 1e30; stopped += " "; }
        else { w.until(w.now + R(0, 3) * beat); c.xfer({0x23, (uint8_t)(1 << x[1])}); snprintf(at, 40, "-%.3f ", (w.now - w.log.front().start) / beat); stopped += at; next = w.now + R(2, 6) * beat; }
      }
      w.step();
    }
    for (Chip *c : {&w.a, &w.b}) { Bytes s = c->xfer({0, 0, 0, 0}); if (s[0] & 0x30) why = "a fault or a host error at end " + to_string(c->me); }
  } catch (Fail &f) { why = f.why; }
  // the beat, and what follows from it
  uint64_t first = 0; double lo = 1e30, hi = -1e30, plo = 1e30, phi = -1e30; long beats = 0, off = 0, answers = 0, lost = 0; double cmd = 0, cend = 0; bool open = false; size_t p = 0;
  for (auto &s : w.log) {
    if (!s.who) { if (!first) first = s.tick; if ((s.tick - first) % 750) off++; beats = (s.tick - first) / 750 + 1; if (open) lost++; open = true; cmd = s.start; cend = s.end; }
    else { double x = s.start - cend - w.delay; lo = min(lo, x); hi = max(hi, x); answers++; open = false; }
  }
  for (auto &q : w.pins) if ((q.second & 0xFE) == 0xFE) {                // each change of the far pins, from the end of the command as it got there
    double s = -1; for (auto &x : w.log) if (!x.who && x.end < q.first) s = x.end; if (s < 0) continue; double x = q.first - s - w.delay; if (p++) { plo = min(plo, x); phi = max(phi, x); } }
  o << j.name << " | " << why << " | beats " << beats << " sent " << count_if(w.log.begin(), w.log.end(), [](const Sent &s) { return !s.who; }) << " off " << off << " answers " << answers << " unanswered " << lost << " wanted " << lround(opt("beats", 100))
    << " clashes " << w.clash << " stops " << stops << " | answer " << lround(lo) << " " << lround(hi) << " | pins " << lround(plo) << " " << lround(phi) << " changes " << p << " released "
    << count_if(w.pins.begin() + (w.pins.empty() ? 0 : 1), w.pins.end(), [](const pair<double, int> &q) { return !(q.second & 0xFE); }) << " | " << stopped << "| ";
  for (auto &s : w.log) o << (s.who ? "a" : "c") << hex << s.word << dec << " ";
  return o.str();
}

int main() {
  string line; Job j; ios::sync_with_stdio(false);
  while (getline(cin, line)) {
    istringstream in(line); string w; in >> w;
    if (w == "job") { j = Job(); in >> j.name; string kv; while (in >> kv) { auto e = kv.find('='); j.k[kv.substr(0, e)] = stod(kv.substr(e + 1)); } }
    else if (w == "f0" || w == "f1") { string h; in >> h; Bytes b; for (size_t i = 0; i < h.size(); i += 2) b.push_back(stoi(h.substr(i, 2), 0, 16)); j.load[w[1] - '0'].push_back(b); }
    else if (w == "go") cout << play(j) << endl;
  }
}
