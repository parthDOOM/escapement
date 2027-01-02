import { useEffect, useState } from "react";
import Header from "../components/Header";
import Pagination from "../components/Pagination";
import Footer from "../components/Footer";
import Sources from "../components/Sources";
import Ruler from "../components/Ruler";
import EthCircuit from "./EthCircuit";
import SwdCircuit from "./SwdCircuit";
import HeldoutCircuit from "./HeldoutCircuit";
import UsbCircuit from "./UsbCircuit";
import UsbFsCircuit from "./UsbFsCircuit";
import DoomCircuit from "./DoomCircuit";
import CanBusCircuit from "./CanBusCircuit";
import EepromCircuit from "./EepromCircuit";
import EspCircuit from "./EspCircuit";
import FlashCircuit from "./FlashCircuit";
import Pinout from "../components/Pinout";
import { scrollToSection, useJson } from "../lib/util";
import PinSchematic from "./PinSchematic";
import MeasuredI2c from "./MeasuredI2c";
import { BlockDiagram, FpgaVsAsic } from "./Blocks";
import type { Firmware, Fpga, Takeovers } from "./types";
import { REPO } from "./types";
import TableBox from "../components/TableBox";

const SECTIONS = [
  ["bench", "Bench"],
  ["path", "Wiring"],
  ["pins", "Pins"],
  ["results", "Library"],
  ["takeovers", "Takeovers"],
  ["esp32", "ESP32"],
  ["usb", "USB"],
  ["ethernet", "Ethernet"],
  ["swd", "SWD"],
  ["doom", "DOOM"],
  ["refuse", "Refusal"],
  ["learn", "Learning"],
  ["measured-i2c", "Measured I²C"],
  ["heldout", "Held-out"],
  ["puzzle", "Puzzle chip"], ["chips", "Translated chips"], ["pallet", "Pallet"],
  ["design", "On the FPGA"],
  ["trace", "What ran"],
] as const;

// What each bring-up stage proves (docs/16-BRING-UP.md); the result and its detail come from the log.
const PROVES: Record<number, string> = {
  0: "The host runs the repository's bring-up script and finds the chip it expects.",
  1: "The clock reaches the chip, reset works, and the outputs sit at their reset values in and after reset.",
  2: "The four-wire SPI link reads STATUS and writes registers, at a fast and a slow SCK.",
  3: "Both memories store and return every pattern at every address, and the tape can be read while the core uses it.",
  4: "Every pin of every bank drives and reads as it should, and the chip's own tick counter measures its clock.",
  5: "Runs the firmware bundles and checks execution digests where available, plus faults and timing lead.",
};
const KIND: Record<Firmware["kind"], string> = {
  steady: "digest at a predicted tick",
  halt: "digest when the program halts",
  replay: "digest by replay",
  none: "fault and lead checks",
};
const BENCH_PAGE_SIZE = 10;
const RECORD = `${REPO}/blob/master/fpga/results/2026-12-28-bench/RUNLOG.md`;
const n = (v: number) => v.toLocaleString("en");

export default function FpgaApp() {
  const [d, err] = useJson<Fpga>("data/fpga.json");
  return (
    <>
      <Header sections={SECTIONS} page="fpga" />
      <main id="top">
        {err && <div className="wrap"><p className="loading">The bench data could not be loaded ({err}).</p></div>}
        {!d && !err && <div className="wrap"><p className="loading" style={{ minHeight: 400 }}>loading…</p></div>}
        {d && <Page d={d} />}
      </main>
      <Footer><a href={`${REPO}/tree/master/fpga/tangprimer25k`}>Bench sources and results</a></Footer>
    </>
  );
}

function Page({ d }: { d: Fpga }) {
  useEffect(() => {
    const anchor = location.hash.slice(1);
    if (anchor) scrollToSection(anchor);
  }, []);
  const digestMatches = d.firmware.filter((f) => f.ok && f.digest).length;
  const lib = d.firmware.filter((f) => f.ok && f.digest && f.name.endsWith(".asm")).length;
  const recorded = d.takeovers.recorded.reduce((s, x) => s + x.stop[0] + x.crash[0] + x.swap[0], 0);
  const lut = d.pnr.util.LUT4, ff = d.pnr.util.DFF, bram = d.pnr.util.BSRAM;
  // a bitstream whose build checks failed and was packed by hand for the run (v3: chip.MANIFEST)
  const packed = !!d.chip.checks_failed;
  return (
    <>
      <section className="hero fpga-hero">
        <div className="wrap hero-grid">
          <div>
            <h1>On the bench</h1>
            <p className="claim">The chip's RTL in an FPGA, with real devices on its pins.</p>
            <p className="lede">A Sipeed Tang Primer 25K plays the chip, and a Raspberry Pi Pico W plays the Tiny Tapeout
              demo board. Around them stand a laptop's USB and Ethernet ports, an OLED, another Pico's debug port, a
              flash chip, an EEPROM and an ESP32.
              <span className="run-dates">Version 4, 27 December 2026 to 2 January 2027.</span></p>
            <p className="hero-hw">
                <Sources><a href="#takeovers">Takeovers, tick by tick</a>
              <a href="#esp32">An ESP32's own controllers</a>
              <a href="#trace">Exactly what ran</a></Sources></p>
          </div>
          <figure className="panel photo">
            <img src="../img/bench-setup.jpg" width={1600} height={1101}
              alt="The FPGA bench" />
          </figure>
        </div>
        <div className="wrap">
            <div className="facts">
              <div><b>{lib} of {lib}</b><span>library programs match the simulator, and no measured lead is below its certificate</span></div>
              <div><b>{n(recorded)}</b><span>takeovers recorded on consecutive ticks, all equal to an undisturbed run</span></div>
              <div><b>146,196</b><span>I²C transfers with an ESP32 through 1,300 takeovers and 500 live updates, none in error</span></div>
              <div><b>22 of 22</b><span>lines typed exactly on a laptop as a USB keyboard, 12 at low and 10 at full speed</span></div>
              <div><b>100 of 100</b><span>Ethernet frames reached a laptop whole although the copy that sent each was stopped on the way</span></div>
              <div><b>{d.clock_mhz?.toFixed(2)} MHz</b><span>the clock, as the chip's own tick counter measured it</span></div>
            </div>
        </div>
      </section>

      <Ruler n={11} />

      <section id="bench">
        <div className="wrap">
          <div className="sec-head">
            <h2>Two boards, 32 wires</h2>
          </div>
          <div className="prose bench-facts">
            <p><strong>The chip.</strong> The Tang Primer 25K runs Escapement’s RTL with flip-flops in place of
              the clock gates and latch banks, and block RAM with the same SRAM port contract.</p>
            <p><strong>The host.</strong> The Pico W makes the clock and the reset, holds the host port, and runs the
              bring-up script of a Tiny Tapeout demo board. A small module, <code>barepico.py</code>, stands in for the
              board's firmware.</p>
          </div>
          <figure id="path" className="panel wiring-fig" aria-label="Pico W to Tang Primer 25K pin schematic">
            <PinSchematic d={d} />
          </figure>
          <div className="sub-head" id="pins" style={{ marginTop: "3.5rem" }}>
            <h3>Host, status and protocol pins</h3>
          </div>
          <Pinout />
        </div>
      </section>

      <Ruler n={12} />

      <section id="results" className="band">
        <div className="wrap">
          <div className="sec-head">
            <h2>Every library program on the chip</h2>
          </div>
          <TableBox label="The bring-up stages and their results" stack>
            <table>
              <thead><tr><th>Stage</th><th>Shows</th><th>Result on the board</th></tr></thead>
              <tbody>
                {d.stages.map((s) => (
                  <tr key={s.n}>
                    <td className="nobr"><b>{s.n}</b> {s.name}</td>
                    <td>{PROVES[s.n]}</td>
                    <td><span className={"pill " + (s.pass ? "ok" : "bad")}>{s.pass ? "pass" : "fail"}</span>{" "}
                      <span className="mono" style={{ color: "var(--fg-2)" }}>{s.detail}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableBox>
          <div className="sub-head">
            <h3 id="bench-cases">Bench cases and their checks</h3>
          </div>
          <div className="cols" style={{ marginBottom: "1.6rem" }}>
            <div className="prose">
              <p>All {lib} library programs gave the model's 32-bit digest, on the board where the Pico can hold the
                prediction and otherwise by replaying the recorded run on the simulator. The
                other {d.firmware.length - lib} cases are fixtures of the benches. {d.firmware.length - digestMatches === 1 ? "One of them" : "Some of them"}, <code>eth_trx</code>,
                has no prediction and ran without a fault. The table has the run at 25 MHz. On 28 December all {lib} library programs
                matched again at 50 MHz.</p>
              <p>On 2 January the command <code>esc deploy</code> took a UART and a MIDI transmitter and an EEPROM to this bench, and
                the Pico's own UART and I²C controller got every answer that the simulator gives.{" "}
                <Sources><a href={`${REPO}/blob/master/docs/36-PROJECTS.md#on-a-board`}>How to do it</a>
                <a href={`${REPO}/blob/master/fpga/results/2027-01-02-deploy/RUNLOG.md`}>Record</a></Sources></p>
            </div>
            <div className="prose">
              <p>Nothing is connected to the pins here, so most receivers wait. The benches below give them something to
                receive.</p>
              <p>A certificate is a lower bound on the ticks between queueing an event and its deadline. A dash means that no
                event was queued.</p>
            </div>
          </div>
          <FirmwareTable fw={d.firmware} />
        </div>
      </section>

      <Ruler n={13} />

      <TakeoverSection t={d.takeovers} />

      <Ruler n={14} />

      <section id="esp32" className="band">
        <div className="wrap">
          <div className="sec-head">
            <h2>An ESP32 at the other end of the wire</h2>
            <p className="lede">Its I²C, CAN and UART controllers and its pulse units are Espressif's hardware, so what they
              accept has been accepted by a design that is not ours. The bench runs library programs against them, and stops,
              swaps and rewrites those programs while the traffic goes on.
              <span className="run-dates">Version 4, 27 December 2026 to 2 January 2027.</span></p>
          </div>
          <div className="facts">
            <div><b>91.8 million</b><span>I²C transfers in one night with 1,155,236 takeovers, no store missing; one byte was read wrong, while nothing was stopped</span></div>
            <div><b>50,800</b><span>numbered commands, each done once, through 8,097 stops of the driving copy</span></div>
            <div><b>2,273</b><span>of 2,946 stops fell inside a CAN frame; 3,000 of 3,000 frames right</span></div>
            <div><b>921,600</b><span>baud, the fastest of eight UART rates, every byte right in both directions</span></div>
          </div>
          <TableBox label="The ESP32's tests" stack>
            <table>
              <thead><tr><th>Bus</th><th>What ran</th><th>Result</th><th>To compare</th></tr></thead>
              <tbody>{ESP.map(([a, b, c, e]) => <tr key={b}><td><b>{a}</b></td><td>{b}</td><td>{c}</td><td>{e}</td></tr>)}</tbody>
            </table>
          </TableBox>
          <figure className="panel" style={{ marginTop: "2rem" }}>
            <div className="scroll-x"><EspCircuit /></div>
          </figure>
          <div className="cols" style={{ marginTop: "2rem" }}>
            <figure className="panel photo">
              <img src="../img/esp32-bench.jpg" width={1400} height={1082} loading="lazy" alt="The ESP32 bench" />
            </figure>
            <div className="prose">
              <h3>A fault it found</h3>
              <p>While <code>i2c_eeprom</code> waited for SCL to fall it compared all eight pins with their last value and
                looked again when they differed. Two unused pins were floating, and a change on either could cost it a
                clock: 205 of 8,250 transfers failed. Every earlier check had passed. The program now tests SCL and SDA
                alone, and the transfers above are the corrected program's.</p>
              <p>In the update test two builds alternate, one of which answers a tick later. In 376 of the 500 updates the two
                copies ran different builds side by side, and the chip's difference flag marked all 376.
                <Sources><a href={`${REPO}/blob/master/fpga/esp32/README.md`}>The bench, its scripts and its limits</a>
                <a href={`${REPO}/blob/master/fpga/results/2026-12-28-bench/RUNLOG.md`}>Record</a></Sources></p>
              <p>On 31 December the faulty program went back onto the bench on purpose, and was found and replaced while the
                ESP32 went on. In the night after, 10.8 hours of stops and swaps lost no store that the ESP32 could find.
                <Sources><a href={`${REPO}/blob/master/fpga/results/2026-12-31-repair/RUNLOG.md`}>The repair</a>
                <a href={`${REPO}/blob/master/fpga/results/2026-12-31-endurance/RUNLOG.md`}>The night</a></Sources></p>
            </div>
          </div>
          <div className="sub-head" id="can-bus">
            <h3>One CAN bus, three senders</h3>
            <p>The ESP32 always has its next frame waiting. A third node, a Raspberry Pi Pico with can2040, a CAN controller
              in software by Kevin O'Connor, listens in all seven runs and in two of them sends without a pause as well.
              Each node acknowledges the others.
              <span className="run-dates">Version 4, 28 December 2026.</span></p>
          </div>
          <div className="cols">
            <figure className="panel photo">
              <img src="../img/can-bus-bench.jpg" width={1100} height={1244} loading="lazy" alt="The shared CAN bus" />
            </figure>
            <div className="prose">
              <TableBox label="Seven runs on the shared CAN bus" stack>
                <table>
                  <thead><tr><th>Run</th><th>The chip's frames, right at both</th><th>Beside them</th></tr></thead>
                  <tbody>{CANBUS.map(([a, b, c]) => <tr key={a}><td>{a}</td><td><b>{b}</b></td><td>{c}</td></tr>)}</tbody>
                </table>
              </TableBox>
              <p>All 663,374 frames of the ESP32 arrived right at the third node. What that node sent was not compared. 24 frames failed on the wire, because two nodes had
                started out of step, and the chip sent them again.</p>
              <p>The first runs had lost such frames, up to 5 in 2,000 with two senders and 168 with three on a slowly rising
                wire, and the chip had reported them as delivered. <code>can_tx_lu</code> had taken another node's error flag
                for an acknowledgement. It now watches the bus to the last bit of the end of frame and repeats what a node
                rejects.
                <Sources><a href={`${REPO}/blob/master/fpga/esp32/README.md#a-bus-with-three-senders-28-december-2026`}>The bench</a>
                <a href={`${REPO}/tree/master/fpga/results/2026-12-28-can`}>Record, failed runs included</a></Sources></p>
            </div>
          </div>
          <figure className="panel" style={{ marginTop: "2rem" }}>
            <div className="scroll-x"><CanBusCircuit /></div>
          </figure>
          <div className="sub-head" id="flash-display">
            <h3>A flash chip, a display and a keyboard</h3>
            <p>A W25Q32 flash chip and an SSD1306 display join the ESP32 on the chip's pins, and two more pins go to a
              laptop's USB port. In one run a keyboard types a line on the laptop while an I²C controller draws it on the
              display, each with an understudy, so all four contexts are at work.
              <span className="run-dates">Version 4, 28 December 2026.</span></p>
          </div>
          <div className="facts">
            <div><b>67 of 67</b><span>characters typed on the laptop and drawn on the display, both driving copies stopped at each</span></div>
            <div><b>264</b><span>takeovers while 32 KB of flash were erased, written and read, no byte wrong</span></div>
            <div><b>10 MHz</b><span>the fastest SPI clock the chip listened in on, every frame right</span></div>
          </div>
          <TableBox label="The flash, display and keyboard tests" stack>
            <table>
              <thead><tr><th>Bus</th><th>What ran</th><th>Result</th><th>To compare</th></tr></thead>
              <tbody>{FLASH.map(([a, b, c, e]) => <tr key={b}><td><b>{a}</b></td><td>{b}</td><td>{c}</td><td>{e}</td></tr>)}</tbody>
            </table>
          </TableBox>
          <figure className="panel" style={{ marginTop: "2rem" }}>
            <div className="scroll-x"><FlashCircuit /></div>
          </figure>
          <div style={{ marginTop: "2rem", display: "grid", gap: "1.25rem", alignItems: "start",
            gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 16rem), 1fr))" }}>
            <figure className="panel photo">
              <video src="../img/flash-display.mp4" poster="../img/flash-display-poster.jpg" width={640} height={640}
                controls muted loop playsInline preload="none" aria-label="The chip drawing a line on the display"
                style={{ display: "block", width: "100%", height: "auto", aspectRatio: "1", objectFit: "cover", borderRadius: 6 }} />
            </figure>
            <figure className="panel photo">
              <img src="../img/flash-display-bench.jpg" width={1400} height={1050} loading="lazy" alt="The flash and display bench"
                style={{ aspectRatio: "1", objectFit: "cover", objectPosition: "85% 50%" }} />
            </figure>
            <figure className="panel photo">
              <img src="../img/flash-display-oled.jpg" width={880} height={1080} loading="lazy" alt="The display after the run"
                style={{ aspectRatio: "1", objectFit: "cover", objectPosition: "50% 88%" }} />
            </figure>
          </div>
          <p style={{ marginTop: "1.5rem" }}><Sources><a href={`${REPO}/blob/master/fpga/esp32/README.md#a-flash-chip-a-display-and-a-keyboard-28-december-2026`}>The bench</a>
            <a href={`${REPO}/tree/master/fpga/results/2026-12-28-flash-display`}>Record, failed runs included</a></Sources></p>
          <div className="sub-head" id="eeprom">
            <h3>An EEPROM</h3>
            <p>A 24C256, an I²C memory of 32 KB, shares SCL and SDA with the ESP32. Both the chip and the ESP32 write it
              and read it, so each checks what the other stored.
              <span className="run-dates">Version 4, 1 January 2027.</span></p>
          </div>
          <div className="cols">
            <figure className="panel photo">
              <img src="../img/eeprom-bench.jpg" width={1400} height={1022} loading="lazy" alt="The EEPROM bench" />
            </figure>
            <TableBox label="The EEPROM tests" stack>
              <table>
                <thead><tr><th>What ran</th><th>Result</th><th>To compare</th></tr></thead>
                <tbody>{EEPROM.map(([a, b, c]) => <tr key={a}><td>{a}</td><td><b>{b}</b></td><td>{c}</td></tr>)}</tbody>
              </table>
            </TableBox>
          </div>
          <figure className="panel" style={{ marginTop: "2rem" }}>
            <div className="scroll-x"><EepromCircuit /></div>
          </figure>
          <p style={{ marginTop: "1.5rem" }}><Sources><a href={`${REPO}/blob/master/fpga/esp32/README.md#an-eeprom-1-january-2027`}>The bench</a>
            <a href={`${REPO}/blob/master/docs/20-LEARN.md#asking-a-device`}>How a device is probed</a>
            <a href={`${REPO}/tree/master/fpga/results/2027-01-01-eeprom`}>Record</a></Sources></p>
        </div>
      </section>

      <Ruler n={15} />

      <section id="usb" className="band">
        <div className="wrap">
          <div className="sec-head">
            <h2>A keyboard on a laptop's USB port</h2>
            <p className="lede">The firmware <code>usb_hid</code> makes the chip a low-speed USB keyboard. It uses
              the shared line unit, with two general-purpose pins wired to the laptop through resistors. Windows enumerates
              it, and it types a line into a window: at low speed, 1.5 Mbit/s, with the library's <code>usb_hid</code>, and
              at full speed, 12 Mbit/s, with a program written for the bench.
              <span className="run-dates">Version 4, 28 December 2026.</span></p>
          </div>
          <div className="facts">
            <div><b>12 of 12</b><span>runs typed exactly the line the chip was given</span></div>
            <div><b>948</b><span>takeovers between two copies of the keyboard in seven of them, two before every key report</span></div>
            <div><b>6.19</b><span>bit times from the host's packet to the reply, where USB allows 2 to 6.5; 6.25 with an understudy</span></div>
            <div><b>24 MHz</b><span>the chip's clock: 16 ticks a bit, the Pico's 144 MHz divided by 6</span></div>
          </div>
          <figure className="panel" style={{ marginBottom: "2rem" }}>
            <div className="scroll-x"><UsbCircuit /></div>
            <figcaption>27 Ω is the series resistance a low-speed driver normally has. The Pico W's own wires to those two Dock holes are unplugged for this
              run.</figcaption>
          </figure>
          <div className="cols">
            <figure className="panel photo">
              <img src="../img/usb-bench.jpg" width={1400} height={914} loading="lazy"
                alt="The USB bench" />
            </figure>
            <figure className="panel photo">
              <img src="../img/usb-board.jpg" width={1400} height={1050} loading="lazy"
                alt="The USB breadboard" />
            </figure>
          </div>
          <div className="cols" style={{ marginTop: "2rem" }}>
            <div className="prose">
              <p><strong>The bit work in hardware, the rest in firmware.</strong> The line unit does NRZI coding, bit
                stuffing, the CRCs, SYNC and the end of packet. <code>usb_hid</code> does everything above it: the
                enumeration requests, the descriptors, the address change and the key reports. The bench Pico W only
                pushes key reports into the chip's mailbox. Windows read the chip's descriptors and its product
                string, <code>Escapement</code>, and listed a USB input device.</p>
              <p><strong>Judged from the laptop.</strong> Each run types a line carrying a number drawn on the laptop
                for that run, and passes only if a window receives exactly that line: a dropped, doubled or wrong key
                fails it, and so does a keyboard that never enumerates. Windows' device events are the same with and
                without takeovers.</p>
            </div>
            <div className="prose">
              <p><strong>Plugged in on cue.</strong> A low-speed device announces itself with 1.5 kΩ from D− to
                3.3 V. Here the resistor hangs from a Pico pin, driven high once <code>usb_hid</code> is running and
                low at the end, so Windows never sees a keyboard that cannot yet answer.</p>
              <p><strong>In simulation too.</strong> The same bench path runs on the simulated chip against a USB
                host model that enumerates the keyboard as Linux does and checks every packet's timing and CRC; the
                firmware also enumerates on a real Linux kernel over USB/IP.</p>
            </div>
          </div>
          <p className="note" style={{ marginTop: "1.5rem" }}>The runs use the pid.codes test ID 1209:0001.{" "}
            <a href={`${REPO}/tree/master/fpga/tangprimer25k#usb-keyboard`}>Circuit, log and commands</a></p>

          <div className="sub-head" id="usb-full-speed">
            <h3>Full speed: a line typed at 12 Mbit/s</h3>
            <p>At 48 MHz the line unit has four ticks a bit, and the chip enumerates as a full-speed HID keyboard and
              types whole lines, judged as the low-speed bench judges them.</p>
          </div>
          <div className="facts">
            <div><b>10 of 10</b><span>runs typed exactly the line the chip was given</span></div>
            <div><b>1,036</b><span>takeovers in seven of them, two for every key report, one of the two with the report still to be sent</span></div>
            <div><b>218</b><span>key reports in the longest line, 108 characters, every one acknowledged</span></div>
            <div><b>48 MHz</b><span>the chip's clock: the Pico's 144 MHz divided by 3</span></div>
          </div>
          <figure className="panel" style={{ marginBottom: "2rem" }}>
            <div className="scroll-x"><UsbFsCircuit /></div>
          </figure>
          <div className="cols">
            <figure className="panel photo">
              <img src="../img/usb-fs-bench.jpg" width={1400} height={635} loading="lazy"
                alt="The full-speed USB bench" />
            </figure>
            <div className="prose">
              <p><strong>A bench program.</strong> It is not in the library. <code>escert</code> certifies its pins but marks
                its replies MAY DROP: it cannot show that each one starts in time, and a late one would be left out. Their
                timing is tested instead, with a model of a USB host and on the wire, where they start 5.7 to 6.3 bit times after
                the host's packet. USB 2.0 allows 6.5.</p>
              <p><strong>Written again for its understudy.</strong> The program before it answered at the limit, which left no
                tick for a second copy. This one compares a token as one word and answers three ticks sooner.
                To compare, both copies were stopped on purpose after ten key reports, and the window got five letters and nothing more.
                <Sources><a href={RECORD}>Record</a>
                <a href={`${REPO}/tree/master/fpga/tangprimer25k#full-speed`}>Circuit and program</a></Sources></p>
            </div>
          </div>
        </div>
      </section>

      <Ruler n={16} />

      <section id="ethernet" className="band">
        <div className="wrap">
          <div className="sec-head">
            <h2>10BASE-T with a laptop</h2>
            <p className="lede">At 40 MHz the chip sends and receives Ethernet through resistors, capacitors and a patch
              cable cut open at one end. Each direction was checked on its own, and then <code>eth_trx</code>, which switches
              the line unit between them, answered the laptop's pings and echoed its UDP datagrams.
              <span className="run-dates">Version 4, 28 and 29 December 2026.</span></p>
          </div>
          <div className="facts">
            <div><b>200 of 200</b><span>frames sent, as the laptop's port counted them</span></div>
            <div><b>69 of 69</b><span>frames received in a minute with a good FCS</span></div>
            <div><b>29 of 30</b><span>pings answered</span></div>
            <div><b>20 of 20</b><span>UDP datagrams returned intact</span></div>
          </div>
          <figure className="panel">
            <div className="scroll-x"><EthCircuit /></div>
            <figcaption>The pull-down on each transmit line holds it while the chip has released it. The transmit circuit stays wired during receive, because the chip's link pulses keep the laptop's link up.</figcaption>
          </figure>
          <div className="photo-pair">
          <figure className="panel photo">
            <img src="../img/eth-bench-2026-12-22.jpg" width={1400} height={703} loading="lazy"
              alt="The Ethernet bench" />
          </figure>
          <figure className="panel photo">
            <img src="../img/eth-board-2026-12-22.jpg" width={1400} height={860} loading="lazy"
              alt="The Ethernet breadboard" />
          </figure>
          </div>
          <div className="cols" style={{ marginTop: "2rem" }}>
            <div className="prose">
              <p><strong>What was missed.</strong> The Pico is the network stack. It reads each frame out of the chip over a
                bit-banged link, which takes 0.7 s for one of 342 bytes, and a frame that comes meanwhile is missed. The
                ping without an answer is of that kind: every request that the chip took in was answered, and the laptop
                counted all 52 replies. A ping's reply took 146 to 276 ms, almost all of it on that link.</p>
              <p>In the first runs RXP rested at 1.13 V by calculation, and 9 of 75 frames came in damaged. At 1.2 V none of
                317 did.</p>
            </div>
            <div className="prose">
              <p><strong>What the circuit lacks.</strong> The transmitter gives the laptop about 1.3 to 1.5 V peak where the
                standard asks for 2.2. The receiver has no comparator, and the FPGA pin's own threshold decides. The
                capacitors block the DC level and the laptop's transformer isolates, which is enough for a short cable to one
                laptop and never for a port that supplies power.</p>
              <p>10BASE-T allows each station 100 ppm. Tiny Tapeout measured its demo board's clock at +92, so there Ethernet
                needs a 40 MHz oscillator of its own.</p>
            </div>
          </div>
          <div className="sub-head" id="ethernet-takeovers">
            <h3>Stopped inside a frame</h3>
            <p>The Pico pushes a frame, waits a random time and stops the copy of the program that is sending it. The
              understudy sees the frame out. Before about half of the frames a swap had made the understudy the sender, and
              then the first copy took over.</p>
          </div>
          <TableBox label="Ethernet frames with a stop inside" stack>
            <table>
              <thead><tr><th>Sent</th><th>The stop</th><th>At the laptop</th></tr></thead>
              <tbody>{ETHSTOP.map(([a, b, c]) => <tr key={a}><td>{a}</td><td>{b}</td><td><b>{c}</b></td></tr>)}</tbody>
            </table>
          </TableBox>
          <p className="note" style={{ marginTop: "1.5rem" }}>40 of the 100 long frames were captured on the laptop, every byte as sent.

                <Sources><a href={`${REPO}/tree/master/fpga/tangprimer25k#ethernet`}>Circuits, captures and commands</a>
            <a href={RECORD}>Record</a></Sources></p>
          <div className="sub-head" id="web-page">
            <h3>A web page through the stops</h3>
            <p>Chrome loads a page from the chip in 12 frames. The Pico is the web server and speaks TCP, and the chip
              puts each frame on the wire. Inside every frame the Pico stops the copy that is sending, and the
              understudy sends the rest.</p>
          </div>
          <figure className="panel photo">
            <video src="../img/eth-page.mp4" poster="../img/eth-page-poster.jpg" width={1456} height={644}
              controls muted loop playsInline preload="none" aria-label="The page with the understudy, and with it switched off"
              style={{ display: "block", width: "100%", height: "auto", borderRadius: 6 }} />
          </figure>
          <div className="cols" style={{ marginTop: "2rem" }}>
            <div className="prose">
              <p>On the left the page comes with the understudy and is complete after 6 s. The bars show where in its frame
                one copy was stopped and the other went on. On the right the understudy is switched off, and each frame of
                the page is stopped the first time it is sent. It is lost and sent again, and the page takes 22 s.</p>
            </div>
            <div className="prose">
              <p>TCP repeats what is lost, so a loaded page does not show that every frame arrived. The laptop's own capture
                does. It has all 80 frames of four pages as the chip was given them, and no part of a page was sent twice. Of
                the 24 stopped with the understudy switched off it has none.
                <Sources><a href={`${REPO}/blob/master/fpga/results/2026-12-29-webpage/RUNLOG.md`}>Record</a></Sources></p>
            </div>
          </div>
        </div>
      </section>

      <Ruler n={17} />

      <section id="swd">
        <div className="wrap">
          <div className="sec-head">
            <h2>The chip as an RP2040's debug probe</h2>
            <p className="lede">The firmware <code>swd_idcode</code> is an Arm Serial Wire Debug host. Through the 3-pin debug
              header of a second Raspberry Pi Pico it halts both cores, reads their registers, writes programs into the RAM,
              steps them and stops them at a breakpoint. In another session a logic analyser that is not ours recorded the two
              wires, and sigrok's decoder read them.
              <span className="run-dates">Version 4, 28 and 31 December 2026 and 1 January 2027.</span></p>
          </div>
          <div className="facts">
            <div><b>0x0BC12477</b><span>the RP2040's debug port ID, read by the chip</span></div>
            <div><b>15 of 15</b><span>accesses after the wake-up read off the wire by sigrok as the chip reported them</span></div>
            <div><b>640 ns</b><span>every SWCLK phase, 16 ticks at 25 MHz, to within one 40 ns sample</span></div>
            <div><b>2 of 2</b><span>cores selected by TARGETSEL; none answers a TARGETSEL that names no port</span></div>
          </div>
          <figure className="panel">
            <div className="scroll-x"><SwdCircuit /></div>
            <figcaption>The RP2040's debug
              port is separate hardware from the cores, so one Pico can be the target and run the analyser firmware
              at once. The Pico W's own wires to those two Dock holes are unplugged for this run.</figcaption>
          </figure>
          <figure className="panel photo" style={{ marginTop: "2rem", maxWidth: "760px", marginInline: "auto" }}>
            <img src="../img/swd-bench.jpg" width={1400} height={1404} loading="lazy"
              alt="The SWD bench" />
          </figure>
          <div className="cols" style={{ marginTop: "2rem" }}>
            <div className="prose">
              <p><strong>The host only asks.</strong> The bench Pico W pushes one command at a time into the
                chip's mailbox and reads the reply. Every SWCLK edge, and every SWDIO edge of the host's side, comes from the chip, with SWCLK at 781 kHz.</p>
              <p><strong>Debugging both cores.</strong> Each core was halted in whatever it was running, its registers were
                read, and it was let go. Then a small counting program was written into its RAM and stepped, with the
                address, the register and the counter checked after each step, and run to a breakpoint after a number of rounds
                drawn at random. At the end both cores counted, and each was halted in turn: its counter stood still while the
                other core's went on. All 12 runs passed. In the last seven both cores were also reset and seen to start again, and with the
                reset left out on purpose the run failed.</p>
              <p><strong>A multi-drop port.</strong> The RP2040 puts core 0, core 1 and a rescue port on the same two
                wires (SWD protocol version 2). They start dormant, and a probe must wake them and select one before
                any of them answers. In <code>swd_idcode</code> one command bit sends the
                wake-up sequence and a line reset, and a debug-port write to address 0xC goes out as TARGETSEL, which
                no target acknowledges.</p>
            </div>
            <div className="prose">
              <p><strong>Judged from outside.</strong> For the session in the table below the second Pico also runs gusmanb's LogicAnalyzer firmware (v6.0)
                and samples both lines at 25 MS/s during each step. sigrok's <code>swd</code> decoder reads each
                recording. In every access after the wake-up, it took off the wire exactly the data the chip reported
                to its host, or the data the host asked it to write, each with ACK OK.</p>
              <p><strong>One pulse changed on purpose.</strong> With one SWDIO pulse inverted, the DPIDR recording no longer
                decodes to the chip's value. The wake-up step is judged on its clock only: sigrok's decoder (0.7.2)
                has no dormant state or TARGETSEL, so it reads the selection alert as packets. The next step shows
                that the wake-up worked, because the RP2040 answers only once it is woken and selected.</p>
            </div>
          </div>
          <div className="sub-head">
            <h3>The session, step by step</h3>
            <p>Each command was recorded on its own.</p>
          </div>
          <TableBox label="The SWD session, step by step">
            <table>
              <thead><tr><th>Step</th><th>Access</th><th>The chip reported</th><th>sigrok read off the wire</th></tr></thead>
              <tbody>
                {SWD_STEPS.map(([what, chip, dec], i) => (
                  <tr key={i}>
                    <td className="num mono">{i}</td>
                    <td>{what}</td>
                    <td className="mono">{chip}</td>
                    <td className="mono">{dec}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableBox>
          <p className="note" style={{ marginTop: "1.5rem" }}>The boot ROM word, 0x0301754D, is the ROM's
            magic <code>Mu</code>, 0x01 and its version, 3: an RP2040-B2. Selecting core 1 instead reads the same values
            with instance 1 in DLPIDR. sigrok names debug-port address 0x4 by its bank-0 register, CTRL/STAT, also
            when bank 3 makes it DLPIDR (step 3). The log, the recordings and the commands are
            in <a href={`${REPO}/tree/master/fpga/tangprimer25k#swd`}>fpga/tangprimer25k</a>.</p>
                  </div>
      </section>

      <Ruler n={18} />

      <section id="doom">
        <div className="wrap">
          <div className="sec-head">
            <h2>DOOM, with the chip making its picture and sound</h2>
            <p className="lede">A Pico W runs the game and hands the chip words over the host link. One context sends each
              picture to an OLED over I²C, a second plays the sound as pulse widths, a third checks the display's bus against
              Fast mode's limits, and a fourth records the sound pin.
              <span className="run-dates">Version 4, 31 December 2026.</span></p>
            <p className="lede"><em>A couple of our team members have been lifelong DOOM fans. The game has run on nearly anything
              that computes since MS-DOS, and lab-grown neurons have played it. Once the bench worked, the chip had to have its
              turn.</em></p>
          </div>
          <div className="facts">
            <div><b>17.4</b><span>pictures a second, 3,386 in three games of 65 seconds, every byte acknowledged by the display</span></div>
            <div><b>535,537</b><span>sound words, four samples to a word, none lost and none late after the first four seconds</span></div>
            <div><b>11,023</b><span>samples a second played by <code>pwm_audio</code>, 8 bits on an 88 kHz carrier</span></div>
            <div><b>6 and 12</b><span>ticks, the smallest leads on the bus and the sound pin, as in the simulator; 2 and 7 are certified</span></div>
          </div>
          <div className="cols">
            <figure className="panel photo">
              <img src="../img/doom-bench.jpg" width={1050} height={1400} loading="lazy"
                alt="DOOM on the bench" />
            </figure>
            <div className="prose">
              <p><strong>A picture from 320 × 200.</strong> Each frame is averaged to 128 × 64, stretched from its 2nd to its
                98th percentile of brightness, and dithered to black and white with Atkinson's method, which keeps dark areas
                black. The 1,024 bytes go straight through the mailbox to the display. A word that is late holds SCL low, which
                I²C allows.</p>
              <p><strong>Sound that cannot be late.</strong> <code>pwm_audio</code> plays each sample as eight pulses with every
                edge at an absolute deadline, and certifies. A ring of 127 words on the tape absorbs the host's timing: a full
                ring leaves the word in the mailbox, which holds the host back, and an empty one plays silence and counts
                it.</p>
              <p><strong>The Pico is the slow part.</strong> It takes 15 to 20 ms to prepare a picture and 39 to send it. On 28
                December it served the mailboxes once a millisecond, though the two words in one last 0.18 ms. That gave 12
                pictures a second, and in the worst two seconds 5% of the sound was silence. It now serves them twice as
                often. The only silence left is 3.5 ms while the game starts, and the bus monitor has nothing to report.</p>
            </div>
          </div>
          <figure className="panel" style={{ marginTop: "2rem" }}>
            <div className="scroll-x"><DoomCircuit /></div>
            <figcaption>The pole is at 5.2 kHz, calculated without the laptop. The 1.5 kΩ is what it recognises as a headset
              microphone.</figcaption>
          </figure>
          <p className="note" style={{ marginTop: "1.5rem" }}>The game side, rp2040-doom with the console's backend, is
            GPL-licensed and uses id Software's game data, so it is kept outside this repository. The chip's programs, the
            models and the tests are in it: <a href={`${REPO}/blob/master/docs/25-DOOM-CONSOLE.md`}>the DOOM console</a>.</p>
          <div className="cols" style={{ marginTop: "3rem" }}>
            <figure className="panel photo">
              <img src="../img/oled-pong-poster.jpg" width={960} height={720} loading="lazy" alt="OLED Pong" />
            </figure>
            <div className="prose">
              <h3>Pong, without a host</h3>
              <p>On the same display four programs play Pong on the chip: one is the I²C controller, one the game, one its text
                and one the menus. They hand each other work through the tape. On the bench the game went from its title
                through 381 steps of play and back, with a paddle moved by its button, and the display refused no byte.</p>
              <p>A second Pong draws on a VGA monitor's timing, where the chip has to make every pixel at its own time.
                No monitor was attached here: its picture is read from the simulator's pins.{" "}
                <a href={`${REPO}/blob/master/docs/21-PONG.md`}>Both games</a></p>
            </div>
          </div>
        </div>
      </section>

      <Ruler n={19} />

      <section id="refuse" className="band">
        <div className="wrap">
          <div className="sec-head">
            <h2>Asked for the impossible, it refuses where foretold</h2>
            <p className="lede">Two programs exercise the chip's refusal checks. A UART with a five-tick bit period
              misses the deadline for queueing its second edge. Another program tries to drive an unowned pin.
              The certificate checker refutes both, and the FPGA records each fault where the model predicts it.
              <span className="run-dates">Version 4, 27 December 2026.</span></p>
          </div>
          <div className="facts">
            <div><b>2 of 2</b><span>refused at the instruction and tick the model predicts, with its digest</span></div>
            <div><b>tick 35</b><span><code>uart_tx_late</code>: ADMIT, PAST at pc 8; <code>escert</code> put its lead at -14 ticks</span></div>
            <div><b>tick 15</b><span><code>refuse_owner</code>: ADMIT, OWNER at pc 3, a drive on uio[1]</span></div>
            <div><b>0</b><span>proof tripwires: no late FIFO head, no unowned pin driven, no faulted context driving</span></div>
          </div>
          <div className="cols">
            <div className="prose">
              <p><strong>Foretold, then run.</strong> Each bundle carries <code>escert</code>'s verdict and finding,
                REFUTED with the pc, and the model's prediction of the run: the first-fault record, the fault tick,
                the digest and every context's registers. The chip's own first-fault record and fault tick, read back
                through the debug port after the run, are the model's, field for field.</p>
            </div>
            <div className="prose">
              <p><strong>Pins released after the fault.</strong> Before issuing STOP, the Pico switched to pull-downs
                and read the affected pins low. The chip's monitors for late events, unowned drives and drives after
                a context fault all read zero. Log and sources:
                <a href={`${REPO}/tree/master/fpga/tangprimer25k#the-chip-refuses`}> fpga/tangprimer25k</a>.</p>
            </div>
          </div>
        </div>
      </section>

      <Ruler n={20} />

      <section id="learn">
        <div className="wrap">
          <div className="sec-head">
            <h2>A remote it was never programmed for, learned from its own capture</h2>
            <p className="lede">The Pico plays the frames of a PT2262 433 MHz socket remote, from a sigrok recording,
              onto one of the chip's pins. The chip never sees the file, only the pin: its capture unit records the
              frames, <code>esclearn</code> learns the code from that capture, and <code>escgen</code> generates a
              receiver and a transmitter, both certified, which then run on the same chip.
              <span className="run-dates">Version 4, 27 December 2026.</span></p>
          </div>
          <div className="facts">
            <div><b>200</b><span>edges of four frames recorded by the chip, with the line's level at START</span></div>
            <div><b>290 / 920 µs</b><span>the learned marks of a 0 and a 1, 25 bits a frame</span></div>
            <div><b>8 of 8</b><span>frames read by the learned receiver as the remote's own words</span></div>
            <div><b>0x0A8888</b><span>an address the remote never sent, sent by the learned transmitter and read back</span></div>
          </div>
          <div className="cols">
            <div className="prose">
              <p><strong>Recorded in one go.</strong> The four frames play back to back from a PIO program at one
                microsecond a cycle, into the whole tape, which is read once after STOP: reading between frames would
                stretch the gaps, and the chip would learn the stretched ones. The capture decodes to all four of the
                recording's words.</p>
            </div>
            <div className="prose">
              <p><strong>Sent and judged.</strong> The transmitter sends the new address twice, as a remote repeats its
                frames, and the Pico times every mark on the pin. The chip starts a frame 2.6 µs after it takes the word,
                before MicroPython can start timing, so the judge reads the second frame, which the learned model
                decodes as the address sent, and so does rc-switch, a decoder written by other people. Log, capture and generated programs:
                <a href={`${REPO}/tree/master/fpga/tangprimer25k#learned-on-the-bench`}> fpga/tangprimer25k</a>.</p>
            </div>
          </div>
        </div>
      </section>

      <MeasuredI2c result={d.measured_i2c} />

      <Ruler n={21} />

      <section id="heldout" className="band">
        <div className="wrap">
          <div className="sec-head">
            <h2>Eight protocols drawn at random, on the same chip</h2>
            <p className="lede">The held-out round wrote eight protocols drawn at random from a public pool by a sealed draw, on
              version 3.1 as tagged. A second Pico recorded the FPGA's digital pins. The host Pico W also
              acted as the M-Bus master at logic level.
              <span className="run-dates">Version 4, 28 December 2026.</span></p>
          </div>
          <div className="facts">
            <div><b>8 of 8</b><span>programs match the model on the board, three of them by replay</span></div>
            <div><b>7 of 7</b><span>captured programs passed their judges: the simulator, the protocol's limits, and sigrok where it can</span></div>
            <div><b>All</b><span>captures with one pulse inverted on purpose were refused by their judges</span></div>
            <div><b>22.0</b><span>bit times from each M-Bus telegram to the slave's reply, live with the Pico W as master</span></div>
          </div>
          <figure className="panel" style={{ marginTop: "2rem" }}>
            <div className="scroll-x"><HeldoutCircuit /></div>
          </figure>
          <figure className="panel photo" style={{ marginTop: "2rem" }}>
            <img src="../img/heldout-bench-2026-12-23.jpg" width={1400} height={897} loading="lazy"
              alt="The held-out bench" />
          </figure>
          <div className="cols" style={{ marginTop: "2rem" }}>
            <div className="prose">
              <p><strong>Judged three ways.</strong> The simulator runs the same image with the same host words, and every
                edge the analyser saw must be one it made, at the same time within two samples plus 100 ppm. Each
                capture is also held to its specification's limits, such as the CD4021B's pulse widths for the SNES pad,
                and sigrok decodes the S/PDIF stream and the Microwire commands.</p>
            </div>
            <div className="prose">
              <p><strong>What it cannot show.</strong> The 1553B terminal makes no edge without a bus controller, so
                bring-up alone judges it, and with no sensor, keyboard, pad or encoder attached, those programs show their
                side of the bus and their timeouts. No physical layer is tested. Logs and every capture:
                <a href={`${REPO}/tree/master/fpga/tangprimer25k#held-out-round`}> fpga/tangprimer25k</a>.</p>
              <p><strong>The recorder loads the bus.</strong> Its inputs pull their nets down against the Pico W's
                equally weak pull-up, so a recorded line idles near the threshold and picks up its neighbour's edges.
                Each recorded line therefore has a pull-up of its own.{" "}
                <Sources><a href={RECORD}>Record</a></Sources></p>
            </div>
          </div>
          <div className="sub-head" id="round3">
            <h3>Six more, with the other end played live</h3>
            <p>The third round drew six protocols from a pool published after the hardware was final. The Pico W clocks the
              chip, plays the other end from the checker's own model, tick by tick, and records the pins. Each recording is
              held against the simulator, edge by edge, and judged by the round's checker.
              <span className="run-dates">Version 4, 1 January 2027.</span></p>
          </div>
          <TableBox label="The third round on the FPGA" stack>
            <table>
              <thead><tr><th>Protocol</th><th>The exchange</th><th>Driving copy stopped inside it</th><th>The same stop, understudy switched off</th></tr></thead>
              <tbody>{ROUND3.map(([a, b]) => <tr key={a}><td>{a}</td><td><b>{b}</b></td><td>20 of 20 stops, every run right</td><td>each of 4 stops broke the exchange</td></tr>)}</tbody>
            </table>
          </TableBox>
          <p style={{ marginTop: "1.5rem" }}>A program of each broken on purpose was refused. The Spectrum's tape also played a whole
            header block at a tape's speed, 8,370 edges in 5.09 s, each within 0.7 tick of its place.{" "}
            <Sources><a href={`${REPO}/blob/master/heldout/round3/RESULTS.md#on-the-fpga`}>The results</a>
              <a href={`${REPO}/tree/master/fpga/results/2027-01-01-round3`}>Record, with every recording</a></Sources></p>
        </div>
      </section>

      <Ruler n={22} />

      <section id="puzzle">
        <div className="wrap">
          <div className="sec-head">
            <h2>The chip of Jane Street's 2026 puzzle, played as its tester would</h2>
            <p className="lede">Jane Street's 2026 reverse-engineering puzzle published the layout of a small chip and
              one waveform. Recovered from that layout, it judges 11 × 11 Star Battle boards sent one cell per clock and
              answers with a 16-byte message. <code>puzzle_chip</code> makes the chip behave as that one,
              pin for pin. Here the Pico plays the puzzle's tester: it drives the clock, reset, enable and data bit on
              bank B, and reads the byte on <code>uio[7:0]</code> and the success flag just before every rising edge.
              <span className="run-dates">Version 4, 27 December 2026.</span></p>
          </div>
          <div className="facts">
            <div><b>113 of 113</b><span>sequences matched on each image. The outputs are read before every rising edge but the first.</span></div>
            <div><b>42 of 42</b><span>sequences whose reply the undriven net changes show each image's own value, not the other's</span></div>
            <div><b>226 of 226</b><span>runs equal to the model when the laptop judges the readings again, running the model itself</span></div>
            <div><b>1 and 1</b><span>each context's smallest lead, its certificate's bound; no fault, proof tripwires clear</span></div>
          </div>
          <div className="cols">
            <div className="prose">
              <p><strong>Two images, one undriven net.</strong> One net in the puzzle's layout is driven by nothing, and
                its value changes only the reply to a board whose stars touch. The published files leave it open, so
                both builds run: <code>net_589</code> at 0 and at 1. The 113 sequences are the 17 the simulator's tests
                use (the solution, every reply, gaps, short and long frames, resets mid-frame and mid-reply) and 96 more
                from the puzzle's stimuli: near misses, boards whose counts are right but whose stars touch, random
                boards and raw activity.</p>
            </div>
            <div className="prose">
              <p><strong>Behaviour here, speed in simulation.</strong> MicroPython plays the clock at about 2.3 kHz
                (a shortest period of 412 µs), so the bench shows what the chip answers, not how fast. The rating, a
                period down to 5.68 µs, about 176 kHz, is checked on the simulator at every alignment with the
                firmware's two loops, the checker's poll and the mirror's copy. The same program, at that rated clock, is in
                the <a href="../#play">playground</a>.
                Log, sequences and judge: <a href={`${REPO}/tree/master/fpga/tangprimer25k#the-puzzle-chip`}>fpga/tangprimer25k</a>;
                the program and its proofs: <a href={`${REPO}/blob/master/docs/26-PUZZLE-CHIP.md`}>the puzzle chip</a>.</p>
              <p><strong>From Verilog as well.</strong> The bench ran our own program, 148 instructions long.{" "}
                <a href="#chips"><code>escrtl</code></a> can make one too, of 364 instructions, once the puzzle is written down
                as Verilog that suits it. That Verilog is proved equal to the netlist recovered from the layout, its
                undriven net at 0. With the chip at 50 MHz the program follows a clock of up to 52 kHz in simulation, and ours
                352 kHz.{" "}
                <a href={`${REPO}/blob/master/docs/26-PUZZLE-CHIP.md#from-verilog`}>What it took</a></p>
            </div>
          </div>
        </div>
      </section>

      <Ruler n={23} />

      <section id="chips" className="band">
        <div className="wrap">
          <div className="sec-head">
            <h2>Four chips from their Verilog, beside the originals</h2>
            <p className="lede"><a href={`${REPO}/blob/master/docs/34-CHIPS-FROM-VERILOG.md`}><code>escrtl</code></a> made
              programs from the Verilog of four Tiny Tapeout designs: an I²C register chip, an SPI PWM driver, an infrared
              receiver and a 74HC595. A second image for the FPGA has their authors' own Verilog on the same pins. The Pico
              plays the same inputs to both, at 50 MHz, and takes the pins once in every step.
              <span className="run-dates">Version 4, 29 December 2026.</span></p>
          </div>
          <div className="facts">
            <div><b>12 million</b><span>steps for each chip, the program's pins equal to the original's in all of them</span></div>
            <div><b>2,000 of 2,000</b><span>reads and writes by the Pico's own I²C controller right, at 20 kHz, with the I²C chip as two programs</span></div>
            <div><b>332 of 345</b><span>originals with one cell changed on purpose show it on the pins. In the other 13 it does not show in the netlist either</span></div>
          </div>
          <div className="cols">
            <div className="prose">
              <p><strong>How fast is too fast.</strong> To compare, the clock was raised beyond what each program allows. The
                74HC595 stayed right down to 78 ticks a step where 88 are allowed, the receiver to 114 of 146 and the PWM
                driver to 190 of 202. The I²C chip still worked at 22 kHz and failed at 24.
                <Sources><a href={`${REPO}/blob/master/fpga/results/2026-12-29-chips/RUNLOG.md`}>Record</a></Sources></p>
            </div>
          </div>
        </div>
      </section>

      <Ruler n={26} />

      <section id="pallet">
        <div className="wrap">
          <div className="sec-head">
            <h2>Pallet, a control link of our own</h2>
            <p className="lede">The chip sends a motor a command over one wire every 15 µs and has its speed back within the
              same beat, at 12.5 Mbit/s. A second Pico is the far end and simulates the motor. It works out every command
              the regulator has to send and compares.
              <span className="run-dates">Version 4, 31 December 2026.</span></p>
          </div>
          <div className="facts">
            <div><b>104 million</b><span>beats through 252,150 stops of the link or its regulator, 125,716 of them of a copy that drove; every command as worked out</span></div>
            <div><b>14,995 to 15,005 ns</b><span>from one beat to the next in the runs that passed, measured in steps of 10 ns</span></div>
            <div><b>40 of 40</b><span>stops ended the control when the second copies were switched off to compare</span></div>
          </div>
          <div className="cols">
            <figure className="panel photo">
              <img src="../img/pallet-bench.jpg" width={1080} height={1457} loading="lazy" alt="The Pallet bench" />
            </figure>
            <div className="prose">
              <p><strong>The wires.</strong> The second Pico's GP2 and the chip share one row of the breadboard, and a 1 kΩ
                resistor holds it at 3.3 V while nobody sends. The two boards also share a ground.</p>
              <p><strong>One run failed.</strong> The first with stops was right for 7.6 million beats. Then 17 frames
                arrived with a damaged start and the rest whole. In simulation the far end reads such frames when the idle
                wire goes low for a moment, as a loose contact makes it.
                <Sources><a href={`${REPO}/blob/master/fpga/results/2026-12-31-pallet/RUNLOG.md`}>Record</a>
                  <a href={`${REPO}/blob/master/docs/35-PALLET.md`}>How it works</a></Sources></p>
            </div>
          </div>
        </div>
      </section>

      <Ruler n={25} />

      <section id="design">
        <div className="wrap">
          <div className="sec-head">
            <h2>The design on the FPGA</h2>
            <p className="lede">The same blocks as the silicon floorplan, synthesised for the GW5A with their boundaries
              kept. Each label gives the bit count in the direction of its arrow.</p>
          </div>
          <figure className="panel scroll-x"><BlockDiagram d={d} /></figure>
          <div className="facts" aria-label="FPGA build">
            <div><b>{n(lut[0])}</b><span>LUT4 of {n(lut[1])} ({Math.round((100 * lut[0]) / lut[1])}%)</span></div>
            <div><b>{n(ff[0])}</b><span>flip-flops of {n(ff[1])} ({Math.round((100 * ff[0]) / ff[1])}%)</span></div>
            <div><b>{bram[0]}</b><span>block RAMs of {bram[1]}</span></div>
            <div><b>{d.pnr.fmax_mhz?.toFixed(1)} MHz</b><span>nextpnr's routed estimate (the benches ran at 24 to 50 MHz)</span></div>
            <div><b>{d.chip.skew_ns?.toFixed(3)} ns</b><span>clock skew{packed ? ", the falling-edge sink" : ""}</span></div>
          </div>
          <div className="cols" style={{ marginTop: "3rem" }}>
            <div className="prose">
              <h3>One design, two forms</h3>
              <p>The version 4 RTL as a GW5A bitstream and as the IHP SG13CMOS5L layout. The FPGA column counts each block
                with its boundaries kept ({n(d.hierarchy.total.lut4)} LUT4 in all); the bitstream itself, flattened
                and optimised across blocks, uses {n(lut[0])}. The silicon column is the signed-off layout.</p>
              <p className="note">{d.pnr.hold_flags === 0 ? "nextpnr reported no hold flags for this build." :
                `nextpnr reported ${d.pnr.hold_flags} hold flags for this build.`} The build script requires
                a global clock, at most 0.05 ns of skew and an estimate of at least 50 MHz
                {packed ? " (this bitstream failed the first two checks)" : ""}, and bring-up stage 3 exercises the memories
                on the board.</p>
            </div>
            <FpgaVsAsic d={d} />
          </div>
        </div>
      </section>

      <Ruler n={24} />

      <section id="trace">
        <div className="wrap">
          <div className="sec-head">
            <h2>Exactly what ran</h2>
          </div>
          <div className="cols">
            <dl className="trace">
              <dt>RTL</dt><dd>version 4, each file by its SHA-256 in the <a href={`${REPO}/blob/master/${d.files}/chip.MANIFEST`}>manifest</a></dd>
              <dt>Bitstream</dt><dd>sha256 {d.chip.bitstream_sha256}</dd>
              {d.chip.built && <><dt>Built</dt><dd>{d.chip.built}</dd></>}
              <dt>Tools</dt><dd>{d.chip.tools}</dd>
              <dt>Programs</dt><dd>{d.firmware.length} bundles, each copied to the Pico and checked there by its SHA-256</dd>
              <dt>Evidence</dt><dd><a href={`${REPO}/tree/master/${d.files}`}>{d.files}</a></dd>
            </dl>
            <div className="prose">
              <p>The netlist that went into place and route is <a href={`${REPO}/blob/master/docs/04-VERIFICATION.md#the-tang-primer-fpga-synthesis-netlist`}>proved
                equivalent to the RTL</a>. The FPGA has flip-flops where the chip has gated clocks and latches, and block RAM
                where it has SRAM macros. Those rest on the gate-level tests and the equivalence proofs of the layout.</p>
              <p><strong>Two placements.</strong> I²C at its timing limits, SPI, live reload, SWD, the held-out programs, the flash,
                display and keyboard, the library at 50 MHz and everything from 29 December on ran on another placement of the same
                netlist, because at 50 MHz this one was too slow for one path of the compiled I²C controller. <Sources><a href={`${REPO}/blob/master/fpga/tangprimer25k/README.md#the-image`}>The image</a></Sources></p>
              <p>To repeat the run, follow <a href={`${REPO}/tree/master/fpga/tangprimer25k`}>fpga/tangprimer25k</a>: two boards, 32
                jumper wires and the OSS CAD Suite. Earlier runs are in{" "}
                <a href={`${REPO}/blob/master/docs/history/BENCH.md`}>the history</a>.</p>
            </div>
          </div>
        </div>
      </section>

    </>
  );
}

/** The judged SWD session (fpga/results/2026-12-28-bench/swd/judge.log):
 *  access, what the chip reported, what sigrok's swd decoder read from the recording. */
const SWD_STEPS: [string, string, string][] = [
  ["Wake from dormant, TARGETSEL core 0 (0x01002927)", "no ACK, as none comes", "not judged: no dormant state or TARGETSEL in the decoder"],
  ["DP read: DPIDR", "OK 0x0BC12477", "IDCODE OK 0x0bc12477"],
  ["DP write: SELECT, DP bank 3", "OK", "W SELECT OK 0x00000003"],
  ["DP read: DLPIDR (version 2, instance 0)", "OK 0x00000001", "R CTRL/STAT OK 0x00000001"],
  ["DP write: SELECT 0", "OK", "W SELECT OK 0x00000000"],
  ["DP write: ABORT, clear the sticky flags", "OK", "W ABORT OK 0x0000001e"],
  ["DP write: CTRL/STAT, power-up request", "OK", "W CTRL/STAT OK 0x50000000"],
  ["DP read: CTRL/STAT, both power-up ACKs", "OK 0xF0000040", "R CTRL/STAT OK 0xf0000040"],
  ["DP write: SELECT AP 0, bank 0xF", "OK", "W SELECT OK 0x000000f0"],
  ["AP read: IDR (posted)", "OK", "R APc OK"],
  ["DP read: RDBUFF, the AP's IDR", "OK 0x04770031", "RDBUFF OK 0x04770031"],
  ["DP write: SELECT AP 0, bank 0", "OK", "W SELECT OK 0x00000000"],
  ["AP write: CSW, 32-bit transfers", "OK", "W AP0 OK 0xa2000002"],
  ["AP write: TAR, address 0x10", "OK", "W AP4 OK 0x00000010"],
  ["AP read: DRW (posted)", "OK", "R APc OK"],
  ["DP read: RDBUFF, the ROM word at 0x10", "OK 0x0301754D", "RDBUFF OK 0x0301754d"],
];

const ESP: [string, string, string, string][] = [
  ["I²C", "i2c_eeprom at 400 kHz, the driving copy stopped or swapped", "1,000 takeovers, 432 of the 643 stops inside a byte; 43,064 transfers, no error", "The understudy switched off: 38 of 40 stops broke a transfer"],
  ["I²C", "The same at 100 kHz", "300 takeovers; 8,020 transfers, no error", "The same"],
  ["I²C", "A build written into the idle copy and swapped in", "500 updates; 95,112 transfers, no error", "The same"],
  ["I²C", "The i2c_eeprom of version 3.4.2, faulty when an unused pin moves, run in silence, trapped, replaced and swapped in", "6 repairs; 128,258 transfers, no error", "The faulty program alone under the same traffic: 329 of 15,269 transfers broken"],
  ["UART", "Two pairs send a stream each while all four program pages are replaced, a thousand times", "4,004 pages; 307,596 bytes, every one right", "One bit changed and one byte left out on purpose: both reported"],
  ["UART", "A counter takes numbered commands, one in eight of them sent twice, the driving copy stopped", "8,097 stops; 50,800 commands, each done once, and every request answered", "One copy alone: 815 of 10,060 requests unanswered. A program that counts a repeated command again: caught"],
  ["I²C", "i2c_eeprom for 10.8 hours, the driving copy stopped or swapped for three quarters of them", "809,562 stops, 345,674 swaps; 91,818,944 transfers, no store missing, one byte read wrong in the quarter without stops", "The program of version 4.0, which stores each byte once: 11 bytes lost in 133,690 stops"],
  ["CAN", "can_tx at 250 kbit/s and can_tx_lu at 500 and 1,000, stopped once in each frame", "2,946 stops, 2,273 inside a frame; 3,000 of 3,000 frames right", "The understudy switched off: each of 52 stops cut its frame off"],
  ["CAN", "can_tx at 250 kbit/s", "10,000 of 10,000 frames acknowledged and right", "No acknowledgement, a wrong CRC and a rate 5% fast, each made on purpose and reported"],
  ["CAN", "can_rx at 250, 500 and 1,000 kbit/s, standard and extended", "9,000 of 9,000 frames right", ""],
  ["SPI", "The ESP32 as the chip's host: the C library loads, starts and feeds a UART transmitter, a receiver and an EEPROM", "33 of 33 checks, twice; 4,328 bytes through the mailboxes, none wrong", "A load cut off at each of its 63 frames, and a bit turned over in each of 28 read-backs: found every time, the chip stopped"],
  ["UART", "uart_tx_gen and uart_rx at eight rates from 9,600 to 921,600 baud", "Every byte, singly and in bursts", "The ESP32 set 8% too fast, so that bytes must garble: 31 of 10,000 bytes right"],
  ["Infrared", "nec_tx timed pulse by pulse; frames to nec_rx at 93, 100 and 107% of their length", "40 of 40 frames each way", "Frames at 125% refused"],
];

const FLASH: [string, string, string, string][] = [
  ["USB and I²C", "usb_hid types while i2c_burst draws, a pair each, both stopped at every character", "Two lines exact; 67 of 67 pictures right on the wire", "The understudies switched off: typing ends at the stop and the picture is cut off"],
  ["SPI", "spi_flash erases, writes and reads the W25Q32", "The ESP32 reads the chip's 8 KB and the chip the ESP32's 4 KB, none wrong", ""],
  ["SPI", "The same over 32 KB, the driving copy stopped once in each command", "264 stops, 254 inside a transfer; no byte wrong", "The understudy switched off: each of 16 stops broke its page"],
  ["SPI", "spi_sniff listens while the ESP32 reads the flash at 1, 5 and 10 MHz", "746 of 746 frames right at each clock", "One bit changed on purpose: that frame alone differs"],
  ["I²C", "i2c_timing listens while the ESP32 writes to the display at 400 kHz", "Held to Standard-mode, 99.9% of the clocks reported as too short", "Held to Fast-mode, no report in 282,897 clocks"],
];

const ROUND3: [string, string][] = [
  ["Apple Desktop Bus device", "72 edges, all in place"],
  ["DS1302 clock and RAM chip", "99 edges, all in place"],
  ["Silicon Labs C2 programmer", "453 edges, all in place"],
  ["UNI/O EEPROM master", "449 edges, all in place"],
  ["ZX Spectrum tape", "124 edges, all in place"],
  ["NFC reader's transmitter", "168 edges, all in place"],
];
const EEPROM: [string, string, string][] = [
  ["i2c_burst writes all 32 KB at 400 kHz, and the ESP32 reads them", "No byte wrong", ""],
  ["The ESP32 writes 8 KB, and i2c_ctrl reads all 32, each byte by a random read", "No byte wrong", ""],
  ["4 KB written and 256 bytes read, the driving copy stopped once for each transfer", "384 stops, 292 inside a transfer; no byte wrong", "The understudy switched off: each of 16 stops broke its page"],
  ["The memory read after all power had been off", "None of 23,552 bytes wrong, for the ESP32 and for the chip", ""],
  ["The clock's high phase shortened, at 50 MHz, until the memory stops answering", "180 ns accepted, 160 refused", "An address nobody has is never acknowledged"],
];

const ETHSTOP: [string, string, string][] = [
  ["100 frames of 900 bytes, 730 µs each", "0.2 to 0.7 ms after the Pico's last word", "100 of 100"],
  ["149 replies to ARP, ping and UDP, 58 to 69 µs each", "12 to 56 µs after the first bit", "149 of 149"],
  ["80 frames of four web pages, 58 to 368 µs each", "12 to 292 µs after the first bit", "80 of 80"],
  ["To compare, 30 long frames with the understudy switched off", "as in the first row", "each cut off by its stop"],
  ["To compare, 24 frames of two web pages with the understudy switched off", "99 to 290 µs after the first bit", "each cut off by its stop"],
];
const CANBUS: [string, string, string][] = [
  ["250 kbit/s", "2,000 of 2,000", "31,164 frames of the ESP32"],
  ["500 kbit/s", "2,000 of 2,000", "60,422"],
  ["1 Mbit/s", "2,000 of 2,000", "114,340"],
  ["500 kbit/s, the driving copy stopped 2,000 times", "2,000 of 2,000", "138,645"],
  ["1 Mbit/s, the driving copy stopped 2,000 times", "2,000 of 2,000", "260,158"],
  ["500 kbit/s, three senders", "2,000 of 2,000", "10,148, and 66,725 of the third node"],
  ["1 Mbit/s, three senders", "2,000 of 2,000", "48,497, and 93,730 of the third node"],
];

const TWO: [string, string, string][] = [
  ["The pin recorded on 524,288 consecutive ticks", "600 runs undisturbed, 600 with a stop, 600 with a swap", "every edge on its tick"],
  ["Bytes at random moments", "100,000", "all received, the flag clear"],
  ["Either program stopped at a random tick, then started again alone", "3,490 stops in 40,002 bytes", "all received, the flag clear"],
  ["A bug that makes the first program crash on some bytes", "5,731 crashes in 40,000 bytes", "all received"],
  ["To compare, the same bug with the second program switched off on purpose", "707 crashes in 5,000 bytes", "707 bytes lost"],
  ["One bit changed in the program that drives", "3,520 changes in turn", "the flag up at all 778 wrong pins, and the pin right wherever it was clear"],
];
const PAIR: Record<string, string> = { pair_edges: "Edges of its own", pair_line: "Packets from the line unit" };

function TakeoverSection({ t }: { t: Takeovers }) {
  const of = ([a, b]: [number, number]) => (a === b ? `${n(a)} equal` : `${n(a)} of ${n(b)} equal`);
  const u = t.uart;
  return (
    <section id="takeovers">
      <div className="wrap">
        <div className="sec-head">
          <h2>Takeovers, tick by tick</h2>
          <p className="lede">The Pico makes the chip's clock, so it can sample two pins once in every tick. It records{" "}
            {n(t.recorded[0].ticks)} consecutive ticks of a program with an{" "}
            <a href={`${REPO}/blob/master/docs/32-UNDERSTUDY.md`}>understudy</a>, and in the middle of the recording it stops the
            copy that drives, makes it fault, or swaps the two. The recording has to equal that of an undisturbed run in every
            sample.
            <span className="run-dates">Version 4, 27 December 2026.</span></p>
        </div>
        <TableBox label="The recorded takeovers">
          <table>
            <thead><tr><th>Program</th><th>Stopped</th><th>Crashed</th><th>Swapped</th><th>To compare: stopped with the understudy switched off</th></tr></thead>
            <tbody>{t.recorded.map((r) => (
              <tr key={r.program}><td>{PAIR[r.program]}</td><td>{of(r.stop)}</td><td>{of(r.crash)}</td><td>{of(r.swap)}</td>
                <td>{r.control[0]} of {r.control[1]} differ</td></tr>
            ))}</tbody>
          </table>
        </TableBox>
        <div className="cols" style={{ marginTop: "2rem" }}>
          <div className="prose">
            <p><strong>Ten minutes of stops.</strong> A third program sends a UART byte every 4,096 ticks at 115,200
              baud. Each byte is computed from the tick, so the two copies need no state from each other. The bench stopped the driving copy {n(u.stops)} times
              and swapped the two {n(u.swaps)} times, starting the other copy again each time. The Pico received {n(u.bytes)} bytes,
              {u.bad === 0 ? " none" : ` ${u.bad}`} wrong, missing or repeated.</p>
          </div>
          <div className="prose">
            <p>One sample a tick cannot show a glitch shorter than a tick, or a pin that is let go for one tick while its own
              capacitance holds the level.</p>
            <p>The same can be tried in the simulator on <a href="../#stop">the chip's page</a>.
              <Sources><a href={RECORD}>Record, items 10 and 11</a></Sources></p>
          </div>
        </div>
        <div className="sub-head" id="two-programs">
          <h3>Two programs in one pair</h3>
          <p>Two copies of a program share its mistakes. Here the pair runs two UART transmitters instead. One came from a timing
            table; the other was drafted by an independent AI session, under the authors' supervision and review, that had seen
            neither the first nor any other UART program of ours. One page of rules fixes the tick of every edge.
            <span className="run-dates">Version 4, 29 December 2026.</span></p>
        </div>
        <TableBox label="Two independently written programs in one pair" stack>
          <table>
            <thead><tr><th>Test</th><th>Done</th><th>Result</th></tr></thead>
            <tbody>{TWO.map(([a, b, c]) => <tr key={a}><td>{a}</td><td>{b}</td><td><b>{c}</b></td></tr>)}</tbody>
          </table>
        </TableBox>
        <p className="note" style={{ marginTop: "1.5rem" }}>The flag is the chip's own: it goes up when the two ask for different
          pins. <Sources><a href={`${REPO}/blob/master/docs/32-UNDERSTUDY.md#two-programs`}>How they stay in step</a>
          <a href={`${REPO}/blob/master/fpga/results/2026-12-29-two-programs/RUNLOG.md`}>Record</a></Sources></p>
      </div>
    </section>
  );
}

function FirmwareTable({ fw }: { fw: Firmware[] }) {
  const [kind, setKind] = useState<"all" | Firmware["kind"]>("all");
  const [page, setPage] = useState(0);
  const shown = fw.filter((f) => kind === "all" || f.kind === kind);
  const pages = Math.ceil(shown.length / BENCH_PAGE_SIZE);
  const current = Math.min(page, Math.max(0, pages - 1));
  const first = current * BENCH_PAGE_SIZE;
  const kinds: ("all" | Firmware["kind"])[] = ["all", "steady", "halt", "replay", "none"];
  const count = (k: typeof kind) => (k === "all" ? fw.length : fw.filter((f) => f.kind === k).length);
  return (
    <>
      <div className="fw-filter" role="group" aria-label="Filter firmware by check">
        {kinds.map((k) => (
          <button key={k} type="button" className="tab" aria-pressed={kind === k} onClick={() => {
            setKind(k);
            setPage(0);
          }}>
            {k === "all" ? "all" : KIND[k]} ({count(k)})
          </button>
        ))}
      </div>
      <Pagination page={current} pageSize={BENCH_PAGE_SIZE} total={shown.length}
        label="Bench case" items={["case", "cases"]} controls="bench-case-table" onPageChange={setPage} />
      <TableBox label="Every bench case and its checks">
        <table id="bench-case-table" aria-labelledby="bench-cases">
          <thead>
            <tr><th>Firmware</th><th>Check</th><th>On the chip</th><th>Model</th><th className="num">Tick</th>
              <th>Minimum lead (ticks) against certificate</th><th>Result</th></tr>
          </thead>
          <tbody>
            {shown.slice(first, first + BENCH_PAGE_SIZE).map((f) => (
              <tr key={f.name}>
                <td className="mono">{f.name.replace(/\.(asm|json)$/, "")}</td>
                <td><span className="kind">{f.kind}</span></td>
                <td className="mono">{f.digest ?? (f.kind === "none" && f.ok ? "no fault" : "—")}</td>
                <td className="mono">{f.model ?? "—"}</td>
                <td className="num mono">{f.tick === undefined ? "" : n(f.tick)}</td>
                <td className="mono">{f.leads.map(([c, l, k]) => (l === null ? `ctx ${c}: — (cert ${k})` : `ctx ${c}: ${l} ${l >= k ? "≥" : "<"} ${k}`)).join(", ")}</td>
                <td><span className={"pill " + (f.ok ? "ok" : f.uncertified ? "warn" : "bad")} title={f.note}>
                  {f.ok ? "match" : f.uncertified ? "no certificate" : "differs"}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
      </TableBox>
    </>
  );
}
