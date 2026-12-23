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
import TableBox from "./components/TableBox";

const REPO = "https://github.com/parthDOOM/escapement";
const AUDIT = `${REPO}/blob/master/docs/04-VERIFICATION.md`;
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
  scrollToSection("play", true);
}

export default function App() {
  const [film] = useJson<FilmInfo>("data/film.json");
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
              <h1>Escapement</h1>
              <p className="claim">Scheduled pin writes retire on their deadline ticks.
                <a href="#proof">Proved in RTL for arbitrary firmware. Equivalence checked on the v3.4.1 layout.</a></p>
              <p className="lede">A programmable chip for UART, SPI, I²C, CAN, JTAG, SWD, low- and full-speed
                USB and <span className="nobr">10BASE-T</span> Ethernet. Hardware checks each event before queuing it. The timing guarantee applies
                at the output registers.</p>
              <div className="hero-cta">
                <a className="run-btn" href="#play">Run the firmware</a>
                <a className="icon-btn" href={asset("fpga/")}>See the FPGA bench</a>
                <a className="icon-btn" href={PAPER}>Read the paper</a>
                {film && <a className="icon-btn" href="#film">Watch the film ({filmTime(film.duration)})</a>}
              </div>
              <div className="facts">
                <div><b>40 ns</b><span>one tick at 25 MHz, rated to 50</span></div>
                <div><b>4</b><span>programs running at once</span></div>
                <div><b>13</b><span>protocol lines on 18 package pins</span></div>
                <div><b>107</b><span>firmware programs</span></div>
                <div><b>2.22 mW</b><span>UART at 25 MHz · v3.4.1</span></div>
                <div><b>0</b><span>scheduled pin writes past their deadline at the output registers, proved for any program</span></div>
              </div>
            </div>
            <Later h={420}><Die3D /></Later>
          </div>
        </section>

        {film && <Film info={film} />}

        <Ruler n={1} />

        <section id="time">
          <div className="wrap">
            <div className="sec-head">
              <h2>On time or refused</h2>
            </div>
            <div className="cols">
              <div className="prose">
                <p>An interrupt or a busy loop can delay a software-timed pin change. Escapement separates
                  <strong> deciding</strong> an edge from <strong>making</strong> it.</p>
                <p><code>EMIT</code> queues a pin change in its context’s four-entry FIFO with an absolute deadline
                  from the context’s timer. The timing unit applies the change on the clock edge ending the deadline
                  cycle. A fault or stop can clear a queued event before it retires.</p>
                <p>If the queue is full after that cycle’s retirement, <code>EMIT</code> waits. Otherwise, its deadline
                  must be ahead of the commit tick and the last remaining event on the wrapping 32-bit timebase.
                  A deadline that fails either check faults the context, flushes its queue, and releases its pins.
                  The other contexts carry on. After its queue-space and line-unit checks, <code>SEND</code> drops
                  a packet and clears Z if the deadline is outside the strictly forward half-range of the commit tick.
                  A deadline in that range still has to follow the queue tail.</p>
                <p>Hardware enforces the admission rules for arbitrary firmware. The RTL proof shows that
                  the event at the head of a queue can never be past its deadline.</p>
                <p>Drag the deadline in the figure to try it, or{" "}
                  <button type="button" className="link" onClick={() => tryInPlayground("blank", [".equ DELAY, 10", ".equ DELAY, 9"])}>
                    make a real program fall behind</button>.</p>
              </div>
              <Deadline />
            </div>
            <div className="cols" style={{ marginTop: "2.5rem" }}>
              <div className="prose">
                <h3>Timed events</h3>
                <p>UART and I²C use the same timing machinery:
                  <strong> DRIVE</strong> sets pins, <strong>EXPECT</strong> checks that an input holds a level or
                  arrives at it within a window of up to 127 ticks, and <strong>SAMPLE</strong> captures one input bit.
                  Firmware lives in four 256-word program pages. A fourth event, <strong>LINE</strong>, starts
                  transmission through the line unit.</p>
              </div>
              <div className="prose">
                <h3>Proved before it runs</h3>
                <p>Because the deadline is absolute, a program can compute it, reuse it and check it. The static
                  analyser <code>escert</code> tries to prove a minimum lead for admitted events. The playground
                  shows its result alongside the minimum lead observed in the simulation.
                  Only <code>CHECKED</code> certifies the assembled build under its stated assumptions.</p>
              </div>
            </div>
          </div>
        </section>

        <Ruler n={2} />

        <section id="inside" className="band">
          <div className="wrap">
            <div className="sec-head">
              <h2>One timebase, four programs</h2>
              <p className="lede">Select a block to see what it does.</p>
            </div>
            <Arch />
            <div className="sec-head" style={{ marginTop: "4rem" }}>
              <h3>The barrel</h3>
              <p className="dim">In unpaired mode, context <i>t</i> mod 4 owns the fetch slot in cycle <i>t</i>.
                Its commit slot is at the end of cycle <i>t</i> + 3. The trace shows the first 160 ticks of
                PS/2, JTAG, SPI and UART running together.</p>
            </div>
            <Barrel />
            <Datapath />
            <div className="cols" style={{ marginTop: "3.5rem" }}>
              <div className="prose">
                <h3>The line unit: packets as events</h3>
                <p>Low-speed USB at 24 MHz gives an unpaired context four instruction slots per bit, too few for NRZI coding, bit
                  stuffing and a running CRC-16. Version 1.4 gives one context a line unit that does that bit
                  work. <code>SEND</code> can queue a packet to start at a deadline. A receive records the tick the
                  packet ended, so a reply can leave a fixed number of
                  ticks after the host's packet, whatever ran in between.</p>
                <p>A tape configuration sets the pins, coding, stuffing, bit period and CRC. It uses three words,
                  or five with extended settings such as symbol coding or a CRC wider than 16 bits. USB, CAN and
                  10BASE-T Ethernet use different settings of the same line unit.</p>
              </div>
              <div className="prose">
                <h3>A low-speed USB keyboard in 249 words</h3>
                <p>The simulated keyboard enumerates on a Linux kernel through USB/IP. The timing checker proves
                  that every reply is scheduled 72 ticks after the receiver’s recorded packet-end tick. The host
                  model sees 75 ticks on the pins, or 4.69 bit times, within the 2 to 6.5 bit-time window.
                  A reply may drop if the line unit is busy and its deadline becomes stale.</p>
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
              <h2>Protocols are programs</h2>
              <p className="lede">Run library firmware on the chip’s instruction-set simulator against models of the
                devices on the bus. Edit the source or change what the device sends and see the result. The browser
                runs the project’s assembler, certificate checker and simulator. The library has 107 programs for{" "}
                <a href="https://github.com/parthDOOM/escapement/blob/master/docs/31-PROTOCOLS.md">62 protocols</a>,
                69 counting signalling standards such as Morse code and VGA timing.</p>
            </div>
            <Later h={900}><Playground /></Later>

            <div className="sub-head learn-intro" id="learn">
              <h3>A protocol from a recording</h3>
              <p>Point the chip at a transmitter it has never seen. It records the waveform, the
                host works out the protocol's timing table, and generates firmware that escert certifies. The chip
                then sends new messages in that protocol, such as a command the remote never sent, and the same table
                gives a receiver that reads them back. The samples below come from sigrok-dumps. The browser
                sends and decodes each example on the instruction-set simulator. CI has a separate pin test
                for a protocol learned from a chip capture.</p>
            </div>
            <Later h={700}><Learn /></Later>

            <div className="sub-head learn-intro" id="late">
              <h3>A dare: make one edge late</h3>
              <p>Can you make a pin change later than its deadline? The page assembles and simulates the program
                and shows what escert concluded. The audit reconstructs the output from queued DRIVE events and
                faults, then compares it with the simulator's pin samples on every tick. It excludes pins owned
                by contexts that ran a line-unit instruction. Try one of the examples or write your own.</p>
            </div>
            <Later h={700}><Late /></Later>

            <div className="sub-head learn-intro" id="heldout">
              <h3>Protocols it was not designed for</h3>
              <p>Eight protocols were drawn at random from a chosen pool of 24, based on public specifications or
                published interface references. The project committed the hash of the drawn list before writing the
                programs on v3.1. Separate sessions wrote the bus models from the references and supplied interfaces.
                All eight were certified and co-simulated. Six had sigrok decoders for the simulated pins, and seven
                passed FPGA capture checks.</p>
              <p>All eight implementations fit within their tested scope. Two needed a second program page.
                The round found one missing check in escert. A later specification audit corrected gaps in the
                firmware and bus models for 1553B, BiSS C, DHT22 and Microwire. The table shows current program
                sizes and the original round's test evidence.{" "}
                <a href="https://github.com/parthDOOM/escapement/blob/master/heldout/RESULTS.md">Every result and
                limit</a>, and <a href="https://github.com/parthDOOM/escapement/blob/master/heldout/README.md">the
                seal, to check yourself</a>.</p>
              <p>A second round then wrote the pool's other sixteen on v3.4.1, without the first round's separation
                of writer and judge. Every build handed in is certified, and all 96 cases pass on the simulator and in
                lockstep with the RTL. Of 186 planted timing bugs, escert refused 48 and certified 138; none of
                those faulted in the searches, and the bus models caught 85 of them as broken protocol. Four cases
                miss a control the round requires, which marks two of the programs FAIL, and none of the sixteen
                has run on the FPGA bench. A review afterwards corrected faults in the programs that those cases
                had not shown. Both are in{" "}
                <a href="https://github.com/parthDOOM/escapement/blob/master/heldout/round2/RESULTS.md">the
                round's results</a>.</p>
            </div>
            <TableBox label="The first held-out round, protocol by protocol">
              <table>
                <thead><tr><th>Protocol</th><th className="num">Current words</th><th>Round clock checks</th><th>Round judge</th><th>Round bench</th></tr></thead>
                <tbody>
                  <tr><td>MIL-STD-1553B remote terminal</td><td className="num">487, spans</td><td>40 to 50 MHz, 2 MHz steps</td><td>none exists</td><td>bring-up; no bus controller to answer</td></tr>
                  <tr><td>S/PDIF transmitter</td><td className="num">255</td><td>cells of 8 and 10 ticks; the clock is 128 × fs × the cell</td><td>sigrok spdif</td><td>captured, decoded by sigrok</td></tr>
                  <tr><td>Microwire 93C46 EEPROM master</td><td className="num">133</td><td>16 to 50 MHz</td><td>sigrok microwire, eeprom93xx</td><td>captured, decoded by sigrok</td></tr>
                  <tr><td>DHT22 sensor host</td><td className="num">138</td><td>4, 25 and 50 MHz</td><td>sigrok am230x</td><td>captured, every edge as the simulator made it</td></tr>
                  <tr><td>BiSS C encoder master</td><td className="num">138</td><td>16, 25 and 50 MHz</td><td>none exists</td><td>captured, every edge as the simulator made it</td></tr>
                  <tr><td>PS/2 host</td><td className="num">166</td><td>4, 25 and 50 MHz</td><td>sigrok ps2</td><td>captured, every edge as the simulator made it</td></tr>
                  <tr><td>SNES pad reader</td><td className="num">28</td><td>4, 25 and 50 MHz</td><td>sigrok spi</td><td>captured, within the CD4021B's limits</td></tr>
                  <tr><td>M-Bus slave</td><td className="num">313, spans</td><td>4 to 50 MHz</td><td>sigrok uart</td><td>live, the Pico W as bus master</td></tr>
                </tbody>
              </table>
            </TableBox>
          </div>
        </section>

        <Ruler n={4} />

        <section id="proof">
          <div className="wrap">
            <div className="sec-head">
              <h2>What the proofs and tests cover</h2>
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
              <p>The v3.4.1 sweep covered 82 programs at each integer kHz from 4 to 50 MHz at default
                protocol rates. <strong>All 3,009,183 admitted builds were certified.</strong> The assembler
                refused 762,899. A separate sweep of 14 programs at 1–4,000 kHz led to guards that reject
                10,411 builds previously admitted without <code>CHECKED</code>.{" "}
                <a href={`${REPO}/blob/master/docs/04-VERIFICATION.md#timing-certificates`}>Timing certificates and clock bands</a></p>
            </div>
            <div id="results">
              <div className="prose">
              <p>At <code>ce3139c</code>, v3.4.1 CI passed <strong>2,737 software tests</strong> with seven skipped,
                108 lockstep cases on each of two builds, and 151 formal proof, cover and bounded-check tasks.
                All 194 formal controls produced the expected failures.{" "}
                <a href={`${REPO}/actions/runs/50208602692`}>Test CI</a>{" · "}
                <a href={`${REPO}/actions/runs/50208602959`}>Formal CI</a>{" · "}
                <a href={`${REPO}/actions/runs/50208602752`}>RTL mutation CI</a></p>
              <p>On <code>7c9ee21</code>, the release harden passed shuttle precheck
                and both netlist equivalence checks. The firmware campaign certified 616 of 837 planted timing
                mutants. None of the certified mutants faulted, and protocol tests rejected 162 of the 311 they
                exercised.{" "}
                <a href={`${REPO}/actions/runs/50041804713`}>GDS sign-off</a>{" · "}
                <a href={`${REPO}/actions/runs/50041804717`}>Firmware mutation</a></p>
              <p>On master at <code>7f2d6b0</code>, the test, GDS and both mutation workflows passed again. The clean
                harden rebuilt the same layout, and software recorded 2,738 passes with seven skipped.{" "}
                <a href={`${REPO}/actions/runs/50657446552`}>Test CI</a>{" · "}
                <a href={`${REPO}/actions/runs/50657446554`}>GDS sign-off</a>{" · "}
                <a href={`${REPO}/actions/runs/50657446628`}>RTL mutation</a>{" · "}
                <a href={`${REPO}/actions/runs/50657446561`}>Firmware mutation</a></p>
              </div>
              <div className="sub-head" id="contracts">
                <h3>Timed contracts</h3>
                <p>A contract states a controller's timing requirements and what its peer may do. The compiler turns
                  it into a certified program or gives the bound it cannot meet.{" "}
                  <a href={`${REPO}/blob/master/docs/28-CONTRACTS.md`}>How contracts work</a></p>
              </div>
              <div className="facts" style={{ marginBlock: "0 2rem" }}>
                <div><b>740</b><span>runs passed by the compiled I²C controller against a peer making worst-case choices on every clock</span></div>
                <div><b>1.3 µs</b><span>the bound given when a 1 MHz Fast-mode Plus requirement was refused</span></div>
                <div><b>39 of 108</b><span>programs in <code>firmware/</code> admitted by a 333-line kernel, none without escert's certificate</span></div>
                <div><b>24</b><span>live replacements of one package while the other's pins stayed the same, tick for tick</span></div>
              </div>
              <div className="prose">
              <p>In simulation the hand-written controller passed the same 740 runs. The generated images matched the
                simulator on the RTL in all 1,614 runs of the oracle's suites. All 1,614 also pass through the pins of the release netlist, without delays and with SDF timing at 50 MHz at three corners: 6,456 runs in all.</p>
              <p>On the FPGA bench on 22 December, the compiled controller gave the model's outcome in all three
                measured cases, its clock inside the contract's minima on the wire. Admission by certificate over the
                real host link admitted one image and refused four without sending a frame. The I²C package served
                every command while its SPI neighbour was replaced live four times, and the SPI target read the right
                tape bytes at every address before and after.{" "}
                <a href={`${REPO}/blob/master/fpga/results/2026-12-22-bench/RUNLOG.md`}>Bench record</a></p>
              </div>
              <div style={{ marginTop: "1.2rem" }}><CiResults /></div>
            </div>
            <div className="cols" style={{ marginTop: "3rem" }}>
              <div className="prose">
                <h3>Two models in lockstep</h3>
                <p>The RTL and an independent Python simulator run side by side. The checker compares commit
                  records, pin samples every tick, and debug-visible state and all 256 tape words at the end. In the v3.4 run, 191 random
                  programs, 100 aimed at the specification's corners and 85 firmware cases (87 of the 91 programs) agree
                  with zero mismatches, after thousands more in earlier runs. That Python model is the simulator in the
                  playground above.</p>
                <p>Two models that agree can still share a misreading of the specification, so a third reading checks
                  both: a checker of every instruction, written from the specification alone, proved against the RTL
                  at every commit and also run inside the co-simulation. It found one such misreading, in the
                  specification itself: GETM sets the Z flag in both models, from the value it reads, as GETP, GETI, GETX and GETC do, but
                  its row listed no flag. The row now says Z.</p>
                <p>A 32-bit <strong>execution digest</strong> folds commit records, general-purpose register writes
                  and sampled pin output changes into one word. The host can read it over SPI and compare it with the
                  simulator’s prediction. Different traces can produce the same signature.</p>
                <p>To check the tests themselves, faults are planted in the RTL one at a time, across every module,
                  the line unit and the bus monitor included, and simulated on the PDK's standard-cell models. The
                  v3.4.1 campaign planted 1,028. The tests caught 935, equivalence proved 34 to change no output,
                  and 59 are excluded with a written reason. A host test now checks the reset program page
                  before the first page-selection command.</p>
              </div>
              <ProofTable />
            </div>
            <div className="sub-head" id="microscope">
              <h3>Non-interference, under a microscope</h3>
              <p>The RTL proof is accompanied by a gate-level experiment on the GDS read-back of the v3.4.1 layout, hardened locally with the pinned shuttle flow. It shows
                which context’s program variants changed each flip-flop or latch during the run.</p>
            </div>
            <Later h={420}><Microscope /></Later>
          </div>
        </section>

        <Ruler n={5} />

        <section id="silicon" className="band">
          <div className="wrap">
            <div className="sec-head">
              <h2>The die</h2>
              <p className="lede">Eight by four Tiny Tapeout tiles, laid out with LibreLane and OpenROAD on IHP's open
                130 nm process. Zoom in to inspect the routing in the GDS.</p>
            </div>
            <Later h={520}><DieZoom /></Later>

            <p className="more"><a href={asset("silicon/")}>Down to the transistors and the layout history →</a></p>
            <h3 style={{ marginTop: "3rem" }}>v3.4.1 layout results</h3>
            <div className="stats" aria-label="v3.4.1 layout results">
              <div><b>42,113</b><span>standard cells</span></div>
              <div><b>67.26%</b><span>core utilisation including SRAMs</span></div>
              <div><b>2.46 m</b><span>of wire</span></div>
              <div><b>17.0 ns</b><span>shortest tested period at the slow corner (20 ns sign-off, rated 50 MHz)</span></div>
              <div><b>+0.134 ns</b><span>worst hold slack, fast corner</span></div>
              <div><b>0</b><span>slew, capacitance, DRC, LVS and antenna errors</span></div>
            </div>

            <div className="cols" style={{ marginTop: "3rem" }}>
              <div className="prose">
                <h3>Workload power at 25 MHz</h3>
                <p>The ungated v1.1 trial used 8.61 mW sending UART and 7.99 mW stopped in a placement-based estimate.
                  Flip-flops and the clock tree kept switching, and both SRAMs still read every cycle. The chart starts
                  with the first routed release, which already had clock gating. Clock gating and on-demand
                  SRAM reads cut those costs. Version 3.2 extended the gating and reused held instructions for
                  waiting contexts. With the wiring estimated from placement, v3.1 used 4.42 mW sending UART and
                  3.36 mW stopped, compared with v3.2’s 1.85 and 1.27 mW.</p>
                <p>Between v3.4 and v3.4.1, estimated power rose by 3.0% for UART transmit, 3.3% for logic-analyser
                  capture, and 3.4% while stopped. OpenSTA uses switching activity from gate-level simulation and
                  parasitics extracted from the routes. The totals count SRAM energy on read and write edges.</p>
              </div>
              <Power />
            </div>
          </div>
        </section>

        <Ruler n={6} />

        <section id="use">
          <div className="wrap">
            <div className="sec-head">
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
                <p>The chip is also an instrument. Its capture unit timestamps sampled changes of the watched pins to the
                  40 ns tick at 25 MHz. In stream mode, the host reads and acknowledges records during the run,
                  and capture stops with an overflow if the host falls behind. PulseView and sigrok-cli record from
                  the chip through their existing Openbench Logic Sniffer driver. At 1 MHz sampling, the FPGA bench
                  captured every edge of 10 kHz and 1 kHz square waves over 2 ms. A longer capture stopped at 2.9 ms
                  when the host link fell behind.</p>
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
