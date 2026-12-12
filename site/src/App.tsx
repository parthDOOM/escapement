import { Component, lazy, Suspense, useEffect, useState } from "react";
import Header from "./components/Header";
import Ruler from "./components/Ruler";
import Deadline from "./components/Deadline";
import Arch from "./components/Arch";
import Datapath from "./components/Datapath";
import Barrel from "./components/Barrel";
import Proof, { ProofTable } from "./components/Proof";
import CiResults from "./components/CiResults";
import { Power } from "./components/Power";
import Film, { type FilmInfo, filmTime } from "./components/Film";
import { asset, scrollToSection, useJson, useVisible } from "./lib/util";

const REPO = "https://github.com/parthDOOM/escapement";
const AUDIT = `${REPO}/blob/9edd93d2bbbd13b9e66a1d9e55b7cbd57ced8057/docs/04-VERIFICATION.md`;
const PAPER = `${REPO}/blob/master/paper/escapement.pdf`;

// the heavy parts load when they come near the screen
const Die3D = lazy(() => import("./components/Die3D"));
const DieZoom = lazy(() => import("./components/DieZoom"));
const Playground = lazy(() => import("./playground/Playground"));
const Learn = lazy(() => import("./playground/Learn"));
const Late = lazy(() => import("./playground/Late"));
const Microscope = lazy(() => import("./components/Microscope"));

// one figure failing must not take the page down with it
class Guard extends Component<{ children: React.ReactNode }, { err: string | null }> {
  state = { err: null as string | null };
  static getDerivedStateFromError(e: Error) { return { err: e.message }; }
  render() {
    return this.state.err
      ? <div className="loading" style={{ minHeight: 200 }}>This figure could not be drawn ({this.state.err}).</div>
      : this.props.children;
  }
}

// Mounted when near the screen, or anyway once the page has settled, so that sections
// below keep their real heights and links into the page land where they should.
let idle = false;
const idleSubs = new Set<() => void>();
if (typeof window !== "undefined") {
  const go = () => { idle = true; idleSubs.forEach((f) => f()); };
  addEventListener("load", () => setTimeout(go, 1500), { once: true });
}

function Later({ children, h = 360 }: { children: React.ReactNode; h?: number }) {
  const [ref, near] = useVisible<HTMLDivElement>(false, "600px");
  const [settled, setSettled] = useState(idle);
  useEffect(() => {
    if (idle) return;
    const f = () => setSettled(true);
    idleSubs.add(f);
    return () => { idleSubs.delete(f); };
  }, []);
  const vis = near || settled;
  return (
    <div ref={ref} style={vis ? undefined : { minHeight: h }}>
      {vis && <Guard><Suspense fallback={<div className="loading" style={{ minHeight: h }}>loading…</div>}>{children}</Suspense></Guard>}
    </div>
  );
}

export function tryInPlayground(sid: string, edit?: [string, string]) {
  // the playground may not be mounted yet: it picks the request up when it is
  (window as any).__escPlay = { sid, edit };
  window.dispatchEvent(new CustomEvent("esc:play"));
  scrollToSection("play");
}

export default function App() {
  const [film] = useJson<FilmInfo>("data/film.json");
  useEffect(() => {
    const anchor = location.hash.slice(1);
    if (anchor) scrollToSection(anchor);
  }, []);
  return (
    <>
      <Header />
      <main id="top">
        <section className="hero">
          <div className="wrap hero-grid">
            <div>
              <p className="eyebrow">
                <span className="nobr">Protocol emulator ASIC ·</span> <span className="nobr">IHP SG13CMOS5L 130 nm ·</span>{" "}
                <span className="nobr">Tiny Tapeout 8×4</span>
              </p>
              <h1>Escape<em>ment</em></h1>
              <p className="claim">No scheduled pin edge is ever emitted late.
                <a href="#proof">Proved for every program, through the signed-off netlist.</a></p>
              <p className="lede">A programmable chip for UART, SPI, I²C, CAN, JTAG, SWD, low-speed USB and
                10BASE-T Ethernet. Firmware schedules pin changes on exact ticks. The hardware refuses an event
                if its deadline cannot be met.</p>
              <div className="hero-cta">
                <a className="run-btn" href="#play">Run the firmware</a>
                <a className="icon-btn" href={asset("fpga/")}>See the FPGA bench</a>
                <a className="icon-btn" href={PAPER}>Read the paper</a>
                {film && <a className="icon-btn" href="#film">Watch the film ({filmTime(film.duration)})</a>}
              </div>
              <div className="facts">
                <div><b>40 ns</b><span>one tick at 25 MHz, rated to 50</span></div>
                <div><b>4</b><span>programs running at once</span></div>
                <div><b>13</b><span>protocol pins, two banks</span></div>
                <div><b>91</b><span>firmware programs</span></div>
                <div><b>2.15 mW</b><span>sending UART</span></div>
                <div><b>0</b><span>late edges, for any program, for all time</span></div>
              </div>
            </div>
            <Later h={420}><Die3D /></Later>
          </div>
        </section>

        <Film />

        <Ruler n={1} />

        <section id="time">
          <div className="wrap">
            <div className="sec-head">
              <p className="eyebrow">The one promise</p>
              <h2>Early or refused, never late</h2>
            </div>
            <div className="cols">
              <div className="prose">
                <p>A microcontroller that bit-bangs a protocol is always a little late: an interrupt, a cache miss or
                  a busy loop pushes an edge out, and nobody is told. Escapement separates <strong>deciding</strong> an
                  edge from <strong>making</strong> it.</p>
                <p>An instruction such as <code>EMIT</code> does not touch the pin. It puts an event into its
                  context's four-entry queue with an absolute deadline taken from the context's timer. A timing unit
                  applies the event on the clock edge whose tick equals that deadline, to the tick.</p>
                <p>The check happens when the event is queued. The deadline must be strictly after the commit tick and
                  strictly after the last event already queued. If it is not, the event is refused, the context stops
                  with a fault that names the reason, its pins are released, and the other contexts carry on. A whole
                  packet for the line unit that cannot start on time is dropped instead, and the program is told. A late
                  edge cannot happen, and that is proved formally.</p>
                <p>The check is on each edge, at run time, not on the program before it starts: it holds whatever the
                  data, the host's timing or the other contexts do, for a program no tool has ever looked at.</p>
                <p>Drag the deadline in the figure to try it, or{" "}
                  <button type="button" className="link" onClick={() => tryInPlayground("blank", [".equ DELAY, 10", ".equ DELAY, 9"])}>
                    make a real program fall behind</button>.</p>
              </div>
              <Deadline />
            </div>
            <div className="cols" style={{ marginTop: "2.5rem" }}>
              <div className="prose">
                <h3>Time is the only thing in hardware</h3>
                <p>Nothing on the chip knows what UART or I2C is. The hardware offers three kinds of timed event:
                  <strong> DRIVE</strong> sets pins, <strong>EXPECT</strong> checks that an input holds a level or
                  arrives at it within a window of up to 127 ticks, and <strong>SAMPLE</strong> captures one input bit.
                  Everything else is a program, in a 1,024-word program memory of four 256-word pages. Version 1.4
                  added one more timed event, a packet, for protocols whose bits come too fast for a program to
                  code by hand.</p>
              </div>
              <div className="prose">
                <h3>Proved before it runs</h3>
                <p>Because the deadline is absolute, a program can compute it, reuse it and check it. A static
                  analyser, <code>escert</code>, walks every path of a firmware and proves a lower bound on how early
                  each event is queued. The chip measures the same quantity while it runs, so the certificate and the
                  chip check each other. The playground below shows both, side by side.</p>
              </div>
            </div>
          </div>
        </section>

        <Ruler n={2} />

        <section id="inside" className="band">
          <div className="wrap">
            <div className="sec-head">
              <p className="eyebrow">Architecture</p>
              <h2>One timebase, four programs</h2>
              <p className="lede">Select a block to see what it does.</p>
            </div>
            <Arch />
            <div className="sec-head" style={{ marginTop: "4rem" }}>
              <h3>The barrel</h3>
              <p className="dim">Four contexts share one pipeline in fixed slots. Context <i>k</i> fetches in every
                cycle where <i>t</i> mod 4 = <i>k</i> and commits three cycles later. There are no stalls between
                contexts, so a slow protocol in one context never moves another context's edges. Below are the first
                160 ticks of a real run with four protocols at once.</p>
            </div>
            <Barrel />
            <Datapath />
            <div className="cols" style={{ marginTop: "3.5rem" }}>
              <div className="prose">
                <h3>The line unit: packets as events</h3>
                <p>Low-speed USB at 24 MHz leaves a program four instructions per bit, too few for NRZI coding, bit
                  stuffing and a running CRC-16. Version 1.4 gives one context a line unit that does that bit
                  work. <code>SEND</code> queues a packet like any other event, checked when it is queued and sent on its
                  exact tick; a receive records the tick the packet ended, so a reply can leave a fixed number of
                  ticks after the host's packet, whatever ran in between.</p>
                <p>The unit knows no protocol. Three words in the tape, or five with symbol coding or a CRC wider than 16 bits, set the pins,
                  the coding, the stuffing rule, the bit period and any CRC up to 32 bits, so USB, CAN and 10BASE-T
                  Ethernet frames are configurations of it. While it is idle its clocks are gated off.</p>
              </div>
              <div className="prose">
                <h3>A USB keyboard in 187 instructions</h3>
                <p>The keyboard firmware enumerates on a real Linux kernel, through USB/IP, with the simulated chip
                  on the other end. The timing checker proves that every reply is scheduled exactly 72 ticks after the
                  end of the host's packet; at the pins that is 75 ticks, 4.69 bit times, inside USB's 2 to 6.5.</p>
                <p><button type="button" className="link" onClick={() => tryInPlayground("usb")}>
                  Type through it in the playground</button>.</p>
              </div>
            </div>
          </div>
        </section>

        <Ruler n={3} />

        <section id="play">
          <div className="wrap">
            <div className="sec-head">
              <p className="eyebrow">Firmware, not hardware</p>
              <h2>Protocols are programs</h2>
              <p className="lede">Each protocol below is real firmware on the chip's instruction-set simulator, wired to
                an independent model of the device on the other end. Edit the source, change what the device sends, and
                run it: the assembler, the timing certificate and the simulator are the project's own, running in your
                browser.</p>
            </div>
            <Later h={900}><Playground /></Later>

            <div className="sub-head learn-intro" id="learn">
              <p className="eyebrow">Record it, speak it</p>
              <h3>A protocol from a recording</h3>
              <p>Point the chip at a transmitter it has never seen. It records the waveform, the
                host works out the protocol's timing table, and generates firmware that escert certifies. The chip
                then sends new messages in that protocol, such as a command the remote never sent, and the same table
                gives a receiver that reads them back. The recordings below
                are real remotes, from sigrok-dumps; the same loop runs on the chip's RTL in CI.</p>
            </div>
            <Later h={700}><Learn /></Later>

            <div className="sub-head learn-intro" id="late">
              <p className="eyebrow">Make it late</p>
              <h3>A dare: make one edge late</h3>
              <p>Write any program that makes a pin change later than the tick it asked for. Each run is assembled,
                certified and simulated here, then audited: from the events the program queued and the faults it took,
                the page works out what every pin must show on every tick, and compares that with the pins. A program
                that cannot keep its schedule is refused when it queues the edge, never served late. The tricks below
                are the obvious ones; there are 55 instructions and four contexts to try others.</p>
            </div>
            <Later h={700}><Late /></Later>

            <div className="sub-head learn-intro" id="heldout">
              <p className="eyebrow">Held-out round</p>
              <h3>Protocols it was not designed for</h3>
              <p>Every other program is for a protocol someone chose knowing what the chip could do. Here that choice is
                taken away: on 4 November a pool of 24 protocols with public specifications was fixed, eight were drawn from it at
                random, and the hash of the drawn list was committed before any was written. All eight were written on
                the chip, assembler and simulator of version 3.1 as tagged, each tested against a bus model written by a separate session from the specification and an interface, barred from the firmware, then
                certified, run in lockstep on the RTL, read by sigrok where it has a decoder, and run on the FPGA
                bench.</p>
              <p>All eight fit, with stated limits, and no instruction was missing. What ran short was registers and
                program words, not timing. The round found no bug in the chip, and one in escert, now fixed. The pool itself
                was chosen, so this shows the chip takes protocols nobody picked to fit it, not every protocol.{" "}
                <a href="https://github.com/parthDOOM/escapement/blob/master/heldout/RESULTS.md">Every result and
                limit</a>, and <a href="https://github.com/parthDOOM/escapement/blob/master/heldout/README.md">the
                seal, to check yourself</a>.</p>
            </div>
            <div className="table-box panel">
              <table>
                <thead><tr><th>Protocol</th><th className="num">Words</th><th>Certified at</th><th>Outside judge</th><th>Bench</th></tr></thead>
                <tbody>
                  <tr><td>MIL-STD-1553B remote terminal</td><td className="num">462, spans</td><td>40 to 50 MHz, 2 MHz steps</td><td>none exists</td><td>bring-up; no bus controller to answer</td></tr>
                  <tr><td>S/PDIF transmitter</td><td className="num">255</td><td>cells of 8 and 10 ticks; the clock is 128 × fs × the cell</td><td>sigrok spdif</td><td>captured, decoded by sigrok</td></tr>
                  <tr><td>Microwire 93C46 EEPROM master</td><td className="num">133</td><td>16 to 50 MHz</td><td>sigrok microwire, eeprom93xx</td><td>captured, decoded by sigrok</td></tr>
                  <tr><td>DHT22 sensor host</td><td className="num">128</td><td>4, 25 and 50 MHz</td><td>sigrok am230x</td><td>captured, every edge as the simulator made it</td></tr>
                  <tr><td>BiSS C encoder master</td><td className="num">123</td><td>16, 25 and 50 MHz</td><td>none exists</td><td>captured, every edge as the simulator made it</td></tr>
                  <tr><td>PS/2 host</td><td className="num">166</td><td>4, 25 and 50 MHz</td><td>sigrok ps2</td><td>captured, every edge as the simulator made it</td></tr>
                  <tr><td>SNES pad reader</td><td className="num">28</td><td>4, 25 and 50 MHz</td><td>sigrok spi</td><td>captured, within the CD4021B's limits</td></tr>
                  <tr><td>M-Bus slave</td><td className="num">313, spans</td><td>4 to 50 MHz</td><td>sigrok uart</td><td>live, the Pico W as bus master</td></tr>
                </tbody>
              </table>
            </div>
          </div>
        </section>

        <Ruler n={4} />

        <section id="proof">
          <div className="wrap">
            <div className="sec-head">
              <p className="eyebrow">Verification</p>
              <h2>Every claim is checked twice</h2>
              <p className="lede">Tests show that something works on the cases tried. The properties that matter most
                are proved for every reachable state instead.</p>
            </div>
            <Proof />
            <div className="sub-head" id="spec-audit">
              <h3>Times checked against protocol specifications</h3>
              <p>The specification audit tightened device timing checks and tested the judges with deliberately
                bad waveforms. The follow-up exercised <strong>200 of 218 report statements</strong>, with 18 still open.
                Some statements cover more than one timing limit.{" "}
                <a href={`${AUDIT}#how-strict-the-bus-models-are`}>Audit and judge coverage</a></p>
            </div>
            <div className="sub-head" id="clock-bands">
              <h3>Certified clock bands after the audit</h3>
              <p>The refresh checked 38 affected firmware images at each integer kHz from 4 to 50 MHz, at their
                default protocol rates. <strong>1,299,362 builds were certified</strong> and 448,676 were refused by the
                assembler, with zero results left <code>POSSIBLE</code>.{" "}
                <a href={`${AUDIT}#clock-band-refresh-after-the-specification-audit`}>Scope, changed bands and results</a></p>
            </div>
            <div id="results">
              <CiResults />
            </div>
            <div className="cols" style={{ marginTop: "3rem" }}>
              <div className="prose">
                <h3>Two models in lockstep</h3>
                <p>The RTL and an independent Python model of the machine run side by side and are compared on every
                  tick: each commit, every register, every pin, the queues and the memories. In the final run 191 random
                  programs, 100 aimed at the specification's corners and 85 firmware cases (87 of the 91 programs) agree
                  with zero mismatches, after thousands more in earlier runs. That Python model is the simulator in the
                  playground above.</p>
                <p>Two models that agree can still share a misreading of the specification, so a third reading checks
                  both: a checker of every instruction, written from the specification alone, proved against the RTL
                  at every commit and also run inside the co-simulation. It found one such misreading, in the
                  specification itself: GETM sets the Z flag in both models, from the value it reads, as GETP, GETI, GETX and GETC do, but
                  its row listed no flag. The row now says Z.</p>
                <p>A 32-bit <strong>execution digest</strong> folds every commit, register write and pin change of a
                  run into one word. After a run, on the chip, the netlist or the FPGA build, one SPI read
                  compares it with the model's prediction.</p>
                <p>To check the tests themselves, faults are planted in the RTL one at a time, across every module,
                  the line unit and the bus monitor included, and simulated on the PDK's standard-cell models. The
                  final campaign, on version 3.4, planted 1,027: the tests caught 935, 33 are proved to change no output
                  of the chip, and 59 are excluded with a written reason, most of them reset or start values that nothing
                  reads before they are reloaded. None survives. Version 3.4 read version 3.3's 60 exclusions again: 50 now
                  have a proof behind their argument (they are among the 59 above), and two that mattered after all are caught by a new test. CI reruns the whole campaign on every change to the RTL.
                  Every fault that slipped through a run was read against the RTL, and each hole it showed was closed
                  with a new test.</p>
              </div>
              <ProofTable />
            </div>
            <div className="sub-head" id="microscope">
              <h3>Non-interference, under a microscope</h3>
              <p>The non-interference proof is about the RTL. This experiment asks the layout the same question: it
                reads the netlist back from the GDS, simulates it gate by gate, and watches which contexts can reach
                each of the chip's flip-flops and latches.</p>
            </div>
            <Later h={420}><Microscope /></Later>
          </div>
        </section>

        <Ruler n={5} />

        <section id="silicon" className="band">
          <div className="wrap">
            <div className="sec-head">
              <p className="eyebrow">Physical design</p>
              <h2>The die</h2>
              <p className="lede">Eight by four Tiny Tapeout tiles, laid out with LibreLane and OpenROAD on IHP's open
                130 nm process. Zoom in until the wires become separate, or switch on the blocks to see where the four
                contexts ended up.</p>
            </div>
            <Later h={520}><DieZoom /></Later>

            <p className="more"><a href={asset("silicon/")}>Down to the transistors, and the twelve layouts that led
              here →</a></p>
            <div className="stats" style={{ marginTop: "3rem" }} aria-label="Sign-off results">
              <div><b>39,699</b><span>standard cells</span></div>
              <div><b>64.8%</b><span>utilisation</span></div>
              <div><b>2.33 m</b><span>of wire</span></div>
              <div><b>17.4 ns</b><span>shortest clock the slow corner passes (signed off at 20 ns, rated 50 MHz)</span></div>
              <div><b>+0.128 ns</b><span>worst hold slack, fast corner</span></div>
              <div><b>0</b><span>slew, capacitance, DRC, LVS and antenna errors</span></div>
            </div>

            <div className="cols" style={{ marginTop: "3rem" }}>
              <div className="prose">
                <h3>Power: measure, then cut what dominates</h3>
                <p>The first netlist used 93% of its busy power while doing nothing, all of it clocking flip-flops and
                  reading memories every cycle. Clock gating, on-demand memory selects and a split hold margin removed
                  most of it, and version 3.2 gated almost every register that was left and parked waiting contexts.
                  On its signed-off layout, with the wiring extracted from its routes, version 3.4 uses 2.15 mW sending
                  a UART and 1.38 mW stopped. Measured the way every earlier version was, after clock-tree synthesis with
                  the wiring estimated from placement, version 3.2, whose clock gating 3.3 and 3.4 keep, uses 1.85 and 1.27 mW, against 8.61 and 7.99 mW for that first
                  netlist and 4.42 and 3.36 mW for version 3.1.</p>
                <p>Figures are from gate-level simulation at the typical corner, with the memory energy counted edge by
                  edge.</p>
              </div>
              <Power />
            </div>
          </div>
        </section>

        <Ruler n={6} />

        <section id="use">
          <div className="wrap">
            <div className="sec-head">
              <p className="eyebrow">Using the chip</p>
              <h2>Bring it up</h2>
            </div>
            <div className="cols">
              <ol className="steps">
                <li><p><strong>Load.</strong> Over a four-wire SPI link, write the program memory, the tape and the
                  configuration: which contexts run, where each starts, which pins each owns.</p></li>
                <li><p><strong>Run.</strong> START begins all contexts on the same tick. Each talks to the host through
                  its own two-word mailboxes, for example the bytes a UART should send.</p></li>
                <li><p><strong>Watch.</strong> While it runs, read any context's registers, queue telemetry and checker
                  results, or let the capture unit record every edge into the tape.</p></li>
                <li><p><strong>Check.</strong> After STOP, read the execution digest and compare it with the simulator's
                  prediction for the same program and inputs.</p></li>
              </ol>
              <div className="prose">
                <p>A staged bring-up script for the Tiny Tapeout demo board's RP2350 tests the link, both memories,
                  every pin and every firmware in order, and says what each failure most likely means. It has run on
                  the RTL in an FPGA: <a href={asset("fpga/")}>the bench, its wiring and every result</a>,
                  with the chip's pinout.</p>
                <p>The chip is also an instrument. Its capture unit timestamps every change of the watched pins to the
                  40 ns tick, and the host reads the records during the run, so a capture lasts as long as the host
                  keeps up and a record is never overwritten before it has been read. PulseView and sigrok-cli record from
                  the chip through their existing Openbench Logic Sniffer driver: on the FPGA bench it captured two test
                  waves at 1 MHz with every edge on its sample, for as long as the bench's host link kept up.</p>
                <p>Everything is open: RTL, firmware, assembler, simulator, certificate checker, proofs and the flow
                  configuration. Only the DOOM console's game side is kept separately.</p>
                <ul className="links">
                  <li><a href="https://github.com/parthDOOM/escapement">Source: github.com/parthDOOM/escapement</a></li>
                  <li><a href={`${REPO}#quick-start`}>Run <code>make quickstart</code></a> to assemble, certify,
                    simulate and run one example on the RTL.</li>
                  <li><a href={PAPER}>Paper (PDF)</a></li>
                  <li><a href={asset("isa/")}>Instruction set, bit by bit</a> and the <a href="https://github.com/parthDOOM/escapement/blob/master/docs/02-ISA.md">ISA reference</a></li>
                  <li><a href="https://github.com/parthDOOM/escapement/blob/master/docs/14-FIRMWARE-GUIDE.md">Firmware guide</a></li>
                  <li><a href="https://github.com/parthDOOM/escapement/blob/master/docs/16-BRING-UP.md">Bring-up</a></li>
                  <li><a href="https://github.com/parthDOOM/escapement/blob/master/docs/17-INSTRUMENT.md">Capture, streaming and PulseView</a></li>
                  <li><a href="https://github.com/parthDOOM/escapement/blob/master/docs/19-LINE-UNIT.md">Line unit and the USB keyboard</a></li>
                </ul>
              </div>
            </div>
          </div>
        </section>
      </main>
      <footer>
        <div className="wrap">
          <span>Escapement · Apache-2.0 · an entry to the Jane Street protocol emulator competition</span>
          <span>SRAM macros from IHP-Open-PDK · built with Tiny Tapeout, LibreLane and OpenROAD</span>
        </div>
      </footer>
    </>
  );
}
