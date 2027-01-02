import { Component, lazy, Suspense, useEffect, useState } from "react";
import Header from "./components/Header";
import Footer from "./components/Footer";
import Sources from "./components/Sources";
import Ruler from "./components/Ruler";
import Deadline from "./components/Deadline";
import Stop from "./components/Stop";
import Arch from "./components/Arch";
import Datapath from "./components/Datapath";
import Barrel from "./components/Barrel";
import Proof, { ProofTable } from "./components/Proof";
import CiResults from "./components/CiResults";
import { Power } from "./components/Power";
import Film, { type FilmInfo } from "./components/Film";
import { asset, scrollToSection, useJson, useVisible } from "./lib/util";
import TableBox from "./components/TableBox";

const REPO = "https://github.com/parthDOOM/escapement";
const AUDIT = `${REPO}/blob/master/docs/04-VERIFICATION.md`;
const PAPER = asset("paper/escapement.pdf");

// the heavy parts load when they come near the screen
const Die3D = lazy(() => import("./components/Die3D"));
const DieZoom = lazy(() => import("./components/DieZoom"));
const Playground = lazy(() => import("./playground/Playground"));
const TryPeripheral = lazy(() => import("./playground/TryPeripheral"));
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
  const [long] = useJson<FilmInfo>("data/watch.json");
  return (
    <>
      <Header />
      <main id="top">
        <section className="hero">
          <div className="wrap">
            <h1>Escapement</h1>
            <div className="hero-grid">
              <div>
                <p className="claim">A protocol chip that is never late, and keeps talking when its program stops.</p>
                <p className="lede">A program books each pin change for an exact clock tick. The chip makes the change on
                  that tick or refuses it before it is queued, and a second copy of the program can take over the pins in
                  the middle of a byte.{" "}
                  <a href="#proof">Both are proved in the RTL</a>, and the routed netlist is proved equivalent to it.</p>
                <p className="spec">Four programs run at once on 13 protocol pins, timed to 40 ns at 25 MHz and signed
                  off at 50. The library has 107 programs for 61 protocols, among them UART, SPI, I²C, CAN, SWD, USB
                  and <span className="nobr">10BASE-T</span> Ethernet. Sending a UART at 25 MHz takes an estimated
                  1.58 mW. The die is eight by four Tiny Tapeout tiles in IHP's SG13CMOS5L, a 130 nm process.</p>
                <div className="hero-cta">
                  <a className="run-btn" href="#try">Try a peripheral</a>
                  <a className="icon-btn" href="#play">Run the firmware</a>
                  <a className="icon-btn" href={asset("fpga/")}>See the FPGA bench</a>
                  <a className="icon-btn" href={PAPER} target="_blank" rel="noopener">Read the paper</a>
                </div>
              </div>
              <Later h={460}><Die3D /></Later>
            </div>
          </div>
        </section>

        {film && <Film info={film} long={long} />}

        <Ruler n={0} />

        <section id="try">
          <div className="wrap">
            <div className="sec-head">
              <h2>Try a peripheral</h2>
              <p className="lede">Give the chip a job on someone's bus, change it, and see what the other end sees. The project
                runs in your browser and your files stay there. Download it, and the{" "}
                <a href={`${REPO}/blob/master/docs/36-PROJECTS.md`}>command <code>esc</code></a> makes the same image and the
                same run on your machine.</p>
            </div>
            <Later h={900}><TryPeripheral /></Later>
          </div>
        </section>

        <Ruler n={1} />

        <section id="time">
          <div className="wrap">
            <div className="sec-head">
              <h2>On time or refused</h2>
            </div>
            <div className="cols">
              <div className="prose">
                <p>Firmware that bit-bangs a protocol keeps its timing by being fast enough. When an interrupt or a slow
                  branch gets in the way, the edge goes out late with nothing to report it. On Escapement a program never
                  drives a pin.</p>
                <p><code>EMIT</code> queues a set of levels with a 32-bit deadline, and the chip applies them on the
                  clock edge that ends the deadline's cycle. A context's queue holds four events. When it is
                  full, <code>EMIT</code> waits, and the queue sets the pace from then on.</p>
                <p>The deadline has to be ahead of the current tick and of the last event queued. If it is not, the chip
                  refuses the event, stops that program, releases its pins and records the instruction and the tick. The
                  others carry on. <code>SEND</code>, which launches a packet, is dropped instead, and a flag tells the
                  program.</p>
                <p>No queued event is ever past its deadline: that is proved for every program and every reachable
                  state.</p>
                <p>Try it in the figure, or{" "}
                  <button type="button" className="link" onClick={() => tryInPlayground("blank", [".equ DELAY, 10", ".equ DELAY, 9"])}>
                    make a real program fall behind</button>.</p>
              </div>
              <Deadline />
            </div>
            <div className="cols" style={{ marginTop: "2.5rem" }}>
              <div className="prose">
                <h3>Timed events</h3>
                <p>There are three kinds. <strong>DRIVE</strong> sets pins, <strong>SAMPLE</strong> takes one input bit at
                  an exact tick, and <strong>LINE</strong> starts a packet in the line unit. A UART and an I²C bus are
                  different programs over the same queue.</p>
              </div>
              <div className="prose">
                <h3>Certified before it runs</h3>
                <p>An absolute deadline can be worked out from the program's code. <code>escert</code> follows every path
                  through it, for any input, and certifies how early each event is queued. All 107 programs of the library
                  certify. The chip checks every event itself, so a mistake in the checker, which is tested and not
                  proved, means a refused program and never a late edge.{" "}
                  <a href={`${REPO}/blob/master/docs/33-CERTIFICATES.md`}>Certificates</a></p>
              </div>
            </div>
          </div>
        </section>

        <Ruler n={2} />

        <section id="stop">
          <div className="wrap">
            <div className="sec-head">
              <h2>When the program stops</h2>
              <p className="lede">A stop, a crash or a reload ends a program in the middle of whatever it was sending.
                An <strong>understudy</strong> is a second context that holds the same edges and drives the pins from the
                clock edge on which the first one ends.</p>
            </div>
            <Stop />
            <div className="cols" style={{ marginTop: "2.5rem" }}>
              <div className="prose">
                <h3>One tick behind</h3>
                <p>The understudy gets its instruction slots one tick after the first copy, and the chip shows it the tick
                  counter and the inputs of the cycle before. It sees exactly what the first copy saw and does the same,
                  so its state is the first copy's of one tick ago. The two never exchange anything.</p>
                <p>One more register delays the first copy's pin values by that tick. Both inputs of the pin multiplexer
                  then carry the same level in every cycle, and moving its select changes nothing on the wire. The price
                  is one tick of output delay and a second context.</p>
                <p>That the pins are the same whichever copy drives is proved for every program that leaves the capture
                  unit and the bus monitor alone.{" "}
                  <a href={`${REPO}/blob/master/docs/32-UNDERSTUDY.md#proof`}>The proof and what it assumes</a></p>
              </div>
              <div className="prose">
                <h3>A new build under a running bus</h3>
                <p>The host can write a new build into the copy that is not driving, let it follow the traffic, and ask for
                  a swap. The chip changes over at the end of a window in which neither copy acted on anything outside
                  itself. With a window longer than any pause inside a transfer, everything a transfer stores comes from
                  one build.</p>
                <p>On the FPGA we recorded 12,000 stops, crashes and swaps on consecutive ticks, and every recording
                  matched an undisturbed run. An ESP32's I²C controller made 146,196 transfers without an error through
                  1,300 takeovers and 500 live updates. With two pairs at once the chip typed on a laptop and drew the same
                  characters on a display, and nothing was lost when both driving copies were stopped at each.{" "}
                  <a href={asset("fpga/#esp32")}>The ESP32 bench</a></p>
                <p>The silent copy is also where a fault can be looked for. An EEPROM program that loses a clock when an
                  unrelated pin moves ran there while the corrected one served the ESP32. It was flagged, trapped and
                  replaced in six runs, and none of 128,258 transfers was wrong, where the faulty program alone broke 329 of
                  15,269 under the same traffic.
                  <Sources><a href={`${REPO}/blob/master/docs/32-UNDERSTUDY.md#finding-and-repairing-a-fault-in-use`}>How it is done</a>
                  <a href={`${REPO}/blob/master/fpga/results/2026-12-31-repair/RUNLOG.md`}>Record</a>
                  <a href={`${REPO}/blob/master/scripts/replay.py`}>Replay one such fault</a></Sources></p>
                <p>Two copies share the program's mistakes. The pair can also run two independently written programs for one
                  protocol, and the chip raises a flag on the tick at which they ask for different pins. On the FPGA one of
                  two UART transmitters was made to crash 5,731 times in 40,000 bytes, and none was lost.{" "}
                  <a href={`${REPO}/blob/master/docs/32-UNDERSTUDY.md#two-programs`}>The two programs</a>,
                  and an understudy's <a href={`${REPO}/blob/master/docs/32-UNDERSTUDY.md#limits`}>limits</a></p>
              </div>
            </div>
          </div>
        </section>

        <Ruler n={3} />

        <section id="inside" className="band">
          <div className="wrap">
            <div className="sec-head">
              <h2>One timebase, four programs</h2>
              <p className="lede">Select a block to see what it does.</p>
            </div>
            <Arch />
            <div className="sec-head" style={{ marginTop: "4rem" }}>
              <h3>The barrel</h3>
              <p className="dim">Each context has every fourth slot, whatever the others do. The trace shows the first 160 ticks
                of PS/2, JTAG, SPI and UART running together.</p>
            </div>
            <Barrel />
            <Datapath />
            <div className="cols" style={{ marginTop: "3.5rem" }}>
              <div className="prose">
                <h3>The line unit: packets as events</h3>
                <p>In a low-speed USB bit at 24 MHz a context has four instructions, too few to code NRZI, stuff a bit and
                  update a CRC. The line unit does that work for one context at a time. <code>SEND</code> queues a packet
                  that starts at a deadline like any other event, and a receive records the tick on which the packet ended,
                  from which the program counts its reply.</p>
                <p>Three words on the tape configure it, or five for symbol coding, longer packets and CRCs wider than 16
                  bits. USB, CAN and 10BASE-T are different settings of the same unit.</p>
              </div>
              <div className="prose">
                <h3>A low-speed USB keyboard in 254 words</h3>
                <p>Every reply is due 96 ticks after the end of the host's packet and shows on the pins at 99, which is 6.19
                  bit times where USB allows 2 to 6.5. The certificate covers all four places from which the program
                  replies. The simulated keyboard also enumerates on a Linux kernel through USB/IP, and
                  the <a href={asset("fpga/#usb")}>one on the bench</a> types on a laptop.</p>
                <p><button type="button" className="link" onClick={() => tryInPlayground("usb")}>
                  Type through it in the playground</button>.</p>
              </div>
            </div>
          </div>
        </section>

        <Ruler n={4} />

        <section id="play">
          <div className="wrap">
            <div className="sec-head">
              <h2>Protocols are programs</h2>
              <p className="lede">Run library firmware on the chip’s instruction-set simulator against models of the
                devices on the bus. Edit the source, change what the device sends, or stop the
                program at a tick of your choice, with an understudy and without. The browser
                runs the project’s assembler, certificate checker and simulator. The library has 107 programs for{" "}
                <a href="https://github.com/parthDOOM/escapement/blob/master/docs/31-PROTOCOLS.md">61 protocols</a>,
                68 counting SMBus, UDP/IPv4 and signalling conventions such as Morse code.</p>
            </div>
            <Later h={900}><Playground /></Later>

            <div className="sub-head learn-intro" id="learn">
              <h3>A protocol from a recording</h3>
              <p>Point the chip at a transmitter it has never seen. It records the waveform, the
                host works out the protocol's timing table, and generates firmware that escert certifies. The chip
                then sends new messages in that protocol, such as a command the remote never sent, and the same table
                gives a receiver that reads them back. The samples below come from sigrok-dumps. The browser
                sends and decodes each example on the instruction-set simulator. On the bench the chip learned one of
                them <a href={asset("fpga/#learn")}>from its own capture</a>.</p>
            </div>
            <Later h={700}><Learn /></Later>

            <div className="sub-head learn-intro" id="chips">
              <h3>A chip from its Verilog</h3>
              <p>A program can also start from a chip. <code>escrtl</code> reads the Verilog of a small design and writes a
                program that does the same on the pins. We translated four chips that others designed for Tiny Tapeout, and ran
                each program and its author's own Verilog in the same FPGA on the same inputs. Over 12 million
                steps for each chip, the pins were equal in every one.</p>
              <p>A program is slower than the hardware it copies. The I²C chip needs two programs that share the work to
                keep up with a bus at 20 kHz. Of 511 published designs, 175 could be translated, and each matched its
                netlist in simulation for the 1,500 steps it was run, though in 19 of them no output moved in that time. A chip known only from its layout has to be written down again
                first, as we did with Jane Street's <a href={`${REPO}/blob/master/docs/26-PUZZLE-CHIP.md#from-verilog`}>puzzle
                chip</a>.{" "}
                <a href={`${REPO}/blob/master/docs/34-CHIPS-FROM-VERILOG.md`}>How it works, and its limits</a></p>
            </div>
            <TableBox label="The four translated chips">
              <table>
                <thead><tr><th>Chip</th><th>Designed by</th><th className="num">Instructions</th><th>At 50 MHz</th></tr></thead>
                <tbody>
                  <tr><td>I²C register chip: memory, an I/O pin and PWM</td><td>Jonas Nilsson</td><td className="num">498, in two programs</td><td>an I²C bus at 20 kHz</td></tr>
                  <tr><td>SPI driver for seven PWM outputs</td><td>Ivan Krasin</td><td className="num">230</td><td>a clock of 247 kHz</td></tr>
                  <tr><td>RC-5 infrared receiver with a volume counter</td><td>Jean Thomas</td><td className="num">93</td><td>a clock of 342 kHz</td></tr>
                  <tr><td>74HC595 shift register</td><td>Hirosh Dabui</td><td className="num">48</td><td>568,000 pin changes a second</td></tr>
                </tbody>
              </table>
            </TableBox>

            <div className="sub-head learn-intro" id="late">
              <h3>A dare: make one edge late</h3>
              <p>Can you make a pin change later than its deadline?  The audit reconstructs the output from queued DRIVE events and
                faults, then compares it with the simulator's pin samples on every tick. It excludes pins owned
                by contexts that ran a line-unit instruction. </p>
            </div>
            <Later h={700}><Late /></Later>

            <div className="sub-head learn-intro" id="heldout">
              <h3>Protocols it was not designed for</h3>
              <p>We listed 24 protocols with public specifications and drew eight at random. The hash of the draw was
                committed before any of the eight was written. They were then written without a change to the chip, assembler
                or simulator of version 3.1, each against a model of the other device. Program and model were drafted in separate
                AI sessions under the authors' supervision and review. Samhita Patil led the round and verified its work. All
                eight fit, certify and match the RTL in lockstep. Six could be read by a sigrok decoder, and seven were
                recorded on the FPGA's pins.</p>
              <p>What ran short was registers and program words: two programs needed a second page. Version 4 answers the
                first with six registers in place of four. The round found one
                missing check in <code>escert</code>, and a later audit against the specifications found faults in the
                programs for 1553B, BiSS C, DHT22 and Microwire, which their models had shared.{" "}
                <a href="https://github.com/parthDOOM/escapement/blob/master/heldout/RESULTS.md">Every result and
                limit</a>, and <a href="https://github.com/parthDOOM/escapement/blob/master/heldout/README.md">the
                seal, to check yourself</a>.</p>
              <p>A second round, led by Dhruv Shah and Gahan Makwana, took the other sixteen on version 3.4.1. All
                sixteen fit and certify. One AI session drafted both the programs and their tests, under the same supervision
                and review. Of 186 planted timing
                bugs <code>escert</code> refused 48, and none of the 138 it certified faulted in the searches. Two programs keep
                the round's FAIL mark, because four of their cases let through a control that the rules say they must
                catch. A review the next day found faults in thirteen of the programs that their own cases had
                missed. <a href="https://github.com/parthDOOM/escapement/blob/master/heldout/judges/README.md">Second
                judges</a>, written later with their rules taken again from the specifications, fail all thirteen as they
                were handed in and pass all sixteen as they are now.{" "}
                <a href="https://github.com/parthDOOM/escapement/blob/master/heldout/round2/RESULTS.md">The round's
                results</a></p>
              <p>Every fault named here is fixed, and all 24 programs are in the library.</p>
              <p>The third round came after the hardware was final. We published a pool of twelve more protocols with their
                briefs, and a public random number of the next day, named in advance, picked six. An AI assistant that had
                never seen the project drafted the checkers and the programs, in a round led by Dhruv Shah and Gahan
                Makwana, under the same supervision and review. All six run on the chip's Verilog and on the FPGA, where
                a Pico W played the other end live. Each went on through 20 of 20 stops of its driving copy in the middle
                of an exchange.{" "}
                <a href={`${REPO}/blob/master/heldout/round3/RESULTS.md`}>The results</a>, and{" "}
                <a href={`${REPO}/blob/master/heldout/round3/README.md`}>the pool, the rules and the draw</a></p>
            </div>
            <p style={{ margin: "1.5rem 0 0" }}><strong>The third round</strong></p>
            <TableBox label="The third round, protocol by protocol">
              <table>
                <thead><tr><th>Protocol</th><th>The chip is</th><th className="num">Words</th><th>Clocks</th><th className="num">Its edges recorded on the FPGA</th></tr></thead>
                <tbody>
                  <tr><td>Apple Desktop Bus</td><td>the device</td><td className="num">233</td><td>4 to 50 MHz</td><td className="num">72</td></tr>
                  <tr><td>DS1302 clock and RAM</td><td>the chip itself</td><td className="num">177</td><td>40 to 50 MHz</td><td className="num">99</td></tr>
                  <tr><td>Silicon Labs C2</td><td>the programmer</td><td className="num">169</td><td>18 ticks a strobe or more</td><td className="num">453</td></tr>
                  <tr><td>UNI/O</td><td>the EEPROM's master</td><td className="num">220</td><td>240 ticks a bit or more</td><td className="num">449</td></tr>
                  <tr><td>ZX Spectrum tape</td><td>the recorder</td><td className="num">109</td><td>96 ticks a pulse or more</td><td className="num">124, and 8,370 of a whole header</td></tr>
                  <tr><td>NFC at 106 kbit/s</td><td>the reader's transmitter</td><td className="num">162</td><td>20 to 50 MHz</td><td className="num">168</td></tr>
                </tbody>
              </table>
            </TableBox>
            <p style={{ margin: "2.5rem 0 0" }}><strong>The first round</strong></p>
            <TableBox label="The first held-out round, protocol by protocol">
              <table>
                <thead><tr><th>Protocol</th><th className="num">Words now</th><th>Clocks</th><th>Outside judge</th><th>On the bench</th></tr></thead>
                <tbody>
                  <tr><td>MIL-STD-1553B remote terminal</td><td className="num">487, spans</td><td>40 to 50 MHz, 2 MHz steps</td><td>mil-std-1553, proposed to sigrok</td><td>bring-up; no bus controller to answer</td></tr>
                  <tr><td>S/PDIF transmitter</td><td className="num">255</td><td>cells of 8 and 10 ticks; the clock is 128 × fs × the cell</td><td>sigrok spdif</td><td>captured, decoded by sigrok</td></tr>
                  <tr><td>Microwire 93C46 EEPROM master</td><td className="num">133</td><td>16 to 50 MHz</td><td>sigrok microwire, eeprom93xx</td><td>captured, decoded by sigrok</td></tr>
                  <tr><td>DHT22 sensor host</td><td className="num">138</td><td>4, 25 and 50 MHz</td><td>sigrok am230x</td><td>captured, every edge as the simulator made it</td></tr>
                  <tr><td>BiSS C encoder master</td><td className="num">138</td><td>16, 25 and 50 MHz</td><td>none in sigrok</td><td>captured, every edge as the simulator made it</td></tr>
                  <tr><td>PS/2 host</td><td className="num">166</td><td>4, 25 and 50 MHz</td><td>sigrok ps2</td><td>captured, every edge as the simulator made it</td></tr>
                  <tr><td>SNES pad reader</td><td className="num">28</td><td>4, 25 and 50 MHz</td><td>sigrok spi</td><td>captured, within the CD4021B's limits</td></tr>
                  <tr><td>M-Bus slave</td><td className="num">313, spans</td><td>4 to 50 MHz</td><td>sigrok uart</td><td>live, the Pico W as bus master</td></tr>
                </tbody>
              </table>
            </TableBox>
          </div>
        </section>

        <Ruler n={5} />

        <section id="proof">
          <div className="wrap">
            <div className="sec-head">
              <h2>What the proofs and tests cover</h2>
            </div>
            <Proof />
            <div className="sub-head" id="spec-audit">
              <h3>Testing the tests of a protocol</h3>
              <p>A bus model that never complains proves nothing. We broke waveforms on purpose, and 230 of the
                models' 238 protocol checks have refused one.{" "}
                <a href={`${REPO}/blob/master/docs/31-PROTOCOLS.md#bus-models`}>The bus models</a></p>
            </div>
            <div className="sub-head" id="clock-bands">
              <h3>Certified at every clock</h3>
              <p>98 programs take the clock as a parameter. We certified each at every integer kHz from 4 to 50 MHz:{" "}
                <strong>all 3,617,447 builds the assembler accepts are certified</strong>. It refuses the other 890,651,
                where a bit time or a loop does not fit. 52 programs accept every clock in the range.{" "}
                <a href={`${REPO}/blob/master/docs/33-CERTIFICATES.md#every-clock-from-4-to-50-mhz`}>Every program's clocks</a></p>
            </div>
            <div id="results">
              <div className="cols">
              <div className="prose">
              <p>Version 4 passes 176 formal proof, cover and bounded-check tasks, every lockstep case against the
                simulator on two builds of the RTL, and 3,710 <strong>software tests</strong>.
                Each of 261 bugs planted in the RTL makes its proof fail.
                <Sources><a href={`${REPO}/actions/runs/53103291355`}>Proofs</a>
                <a href={`${REPO}/actions/runs/52443035417`}>Lockstep</a>
                <a href={`${REPO}/actions/runs/53130163723`}>Software tests</a></Sources></p>
              </div>
              <div className="prose">
              <p>The routed netlist and a netlist read back from the GDS are each proved equivalent to the RTL.
                Of 1,023 timing bugs planted in the library's programs, <code>escert</code> certified 757, and none of
                those faulted.
                <Sources><a href={`${AUDIT}#results`}>Every check, its result and its command</a></Sources></p>
              </div>
              </div>
              <div className="sub-head" id="contracts">
                <h3>Timed contracts</h3>
                <p>A contract states what the chip must do on the wire and what the other device may do. The compiler turns
                  it into a certified program, or names the limit that rules one out.{" "}
                  <a href={`${REPO}/blob/master/docs/28-CONTRACTS.md`}>How contracts work</a></p>
              </div>
              <div className="facts">
                <div><b>740</b><span>runs passed by the compiled I²C controller under each of two contracts, against a target that makes the most of what the contract allows</span></div>
                <div><b>1.3 µs</b><span>the shortest bit the compiler offers when asked for Fast mode Plus at its full 1 MHz, with the chain of times that makes it so</span></div>
                <div><b>41 of 107</b><span>library programs admitted by a kernel of 337 lines, which checks a certificate without trusting <code>escert</code></span></div>
                <div><b>24</b><span>live replacements of one program in simulation while the other's pins and replies stayed the same, tick for tick</span></div>
              </div>
              <div className="cols">
              <div className="prose">
              <p>All 1,614 runs of the contract suites also pass on the RTL, and through the pins of a version 4 netlist
                without delays and with extracted delays at three corners. That netlist is of the layout before the final
                one, whose RTL differs only in the bus monitor, which no contract program uses.
                <Sources><a href={`${REPO}-lab/actions/runs/51947910487`}>The netlist runs</a></Sources></p>
              </div>
              <div className="prose">
              <p>On the FPGA the compiled controller read late data and a stretched clock right and gave up on a held one.
                One program was replaced four times while another served its bus. Admission by certificate over the real
                host link took one image and refused four without sending a frame.
                <Sources><a href={`${REPO}/blob/master/fpga/results/2026-12-28-bench/RUNLOG.md`}>28 December run</a></Sources></p>
              </div>
              </div>
              <CiResults />
            </div>
            <div className="cols" style={{ marginTop: "3rem" }}>
              <div className="prose">
                <h3>Two models in lockstep</h3>
                <p>The RTL and a simulator were drafted from the same specification in separate AI sessions, under the authors'
                  supervision and review, and run side by side. They are
                  compared on every commit and on every pin on every tick, and at the end of a run on the debug state, the
                  digest and all 256 tape words. 198 random programs, 100 aimed at the corners of the specification and the
                  library's 182 cases agree without a difference.</p>
                <p>Two models that agree can still share a misreading, so a third reading checks both: a checker of every
                  instruction, drafted from the specification in a session of its own, proved against the RTL at every commit and also run
                  in the lockstep. Writing it found one mistake, in the specification itself. <code>GETM</code> sets the Z
                  flag in both models, and its row had listed no flag.</p>
                <p>A mistake in the specification would pass all of this, so it has checks of its own. Four such faults were
                  found and fixed in version 3.4.2, and two more in version 4. The chip is now also compared with itself: the same program after a
                  short wait and a very long one, or after a restart and from reset.</p>
                <p>A 32-bit <strong>execution digest</strong> folds every commit, every value written to a general register and
                  every pin change of a run into one word. The host reads it over SPI and compares it with the simulator's prediction.</p>
                <p>The tests are tested too. 1,146 faults were planted in the RTL one at a time. The suites catch 1,059, 26
                  are proved to change no output, and 61 are excluded with a written argument, 57 of them with a
                  proof.</p>
              </div>
              <ProofTable />
            </div>
            <div className="sub-head" id="microscope">
              <h3>Non-interference, under a microscope</h3>
              <p>Which flip-flops and latches can one context's program reach? The proof answers for the RTL. This experiment
                asks the netlist read back from the version 4 GDS.</p>
            </div>
            <Later h={420}><Microscope /></Later>
          </div>
        </section>

        <Ruler n={6} />

        <section id="silicon" className="band">
          <div className="wrap">
            <div className="sec-head">
              <h2>The die</h2>
              <p className="lede">Eight by four Tiny Tapeout tiles, laid out with LibreLane and OpenROAD on IHP's open
                130 nm process. </p>
            </div>
            <Later h={520}><DieZoom /></Later>

            <p className="more"><a href={asset("silicon/")}>Down to the transistors and the layout history</a></p>
            <h3 className="over-facts">Sign-off of version 4</h3>
            <div className="facts" aria-label="Sign-off of version 4">
              <div><b>42,654</b><span>standard cells, and two SRAMs</span></div>
              <div><b>66.0%</b><span>of the core used, SRAMs included</span></div>
              <div><b>2.54 m</b><span>of wire</span></div>
              <div><b>61.8 MHz</b><span>at the slow corner, 1.08 V and 125 °C; signed off at 50</span></div>
              <div><b>+0.051 ns</b><span>smallest hold slack, at the fast corner, after uncertainty and derating</span></div>
              <div><b>0</b><span>setup, hold, slew, capacitance, DRC, LVS and antenna violations</span></div>
            </div>

            <div className="cols" style={{ marginTop: "3rem" }}>
              <div className="prose">
                <h3>What it draws</h3>
                <p>A UART at 115,200 baud changes its pin at most once in 217 ticks, so what the chip draws while it waits
                  matters more than what it draws while it computes. Of its 5,460 storage cells 5,275 are behind a clock
                  gate, and a waiting context reads nothing from memory. Version 4 sends a UART for 28% less than version
                  3.4.2, and stopped it draws 39% less.</p>
                <p>With an understudy the same UART takes 2.11 mW, a third more. At 50 MHz it takes 3.13 mW without
                  one.</p>
                <p>These are estimates: switching activity from a gate-level simulation, wires extracted from the layout,
                  the typical corner. The pads are not included.{" "}
                  <a href={`${REPO}/blob/master/docs/15-POWER.md`}>Power</a></p>
              </div>
              <Power />
            </div>
          </div>
        </section>

        <Ruler n={7} />

        <section id="use">
          <div className="wrap">
            <div className="sec-head">
              <h2>Bring it up</h2>
            </div>
            <div className="cols">
              <ol className="steps">
                <li><p><strong>Load.</strong> Over a four-wire SPI link, write the program memory, the tape and the
                  configuration: which contexts run, where each starts, which pins each owns, and which has an
                  understudy.</p></li>
                <li><p><strong>Run.</strong> START begins all contexts on the same tick. Each talks to the host through
                  its own two-word mailboxes, for example the bytes a UART should send.</p></li>
                <li><p><strong>Watch.</strong> While it runs, read any context's registers and queue telemetry,
                  or let the capture unit record every edge into the tape.</p></li>
                <li><p><strong>Check.</strong> After STOP, read the execution digest and compare it with the simulator's
                  prediction for the same program and inputs.</p></li>
              </ol>
              <div className="prose">
                <p>A bring-up script for the Tiny Tapeout demo board's RP2350 tests the link, both memories, every pin and
                  every program in order, and says what each failure most likely means. It has run on the RTL in an
                  FPGA: <a href={asset("fpga/")}>the bench, its wiring and every result</a>,
                  with the chip's pinout.</p>
                <p>The chip is also an instrument. Its capture unit timestamps sampled changes of the watched pins to the
                  40 ns tick at 25 MHz. In stream mode, the host reads and acknowledges records during the run,
                  and capture stops with an overflow if the host falls behind. PulseView and sigrok-cli record from
                  the chip through their existing Openbench Logic Sniffer driver. On the bench it recorded 10 kHz and 1 kHz
                  square waves for 2 ms at 1 MHz, every interval exact.</p>
                <p>It can also <a href="https://github.com/parthDOOM/escapement/blob/master/docs/20-LEARN.md#asking-a-device">measure
                  an I²C device</a>: it finds the shortest clock phases that the device still answers to.</p>
                <p>Everything is open: RTL, firmware, assembler, simulator, certificate checker, proofs and the flow
                  configuration. Only the DOOM console's game side is kept separately.</p>
                <ul className="links">
                  <li><a href="https://github.com/parthDOOM/escapement">Source: github.com/parthDOOM/escapement</a></li>
                  <li><a href={`${REPO}#run-it`}>Run <code>make quickstart</code></a> to assemble, certify,
                    simulate and run one example on the RTL.</li>
                  <li><a href={`${REPO}/blob/master/docs/00-WRITEUP.md`}>Write-up</a></li>
                  <li><a href={`${REPO}/blob/master/docs/30-TUTORIAL.md`}>Tutorial</a>: a new protocol from an empty file, stopped
                    in the middle of a byte and finished by its understudy</li>
                  <li><a href={`${REPO}/blob/master/docs/36-PROJECTS.md`}>Projects</a> and <a href={`${REPO}/blob/master/docs/37-TEMPLATES.md`}>twelve templates</a> for the command <code>esc</code></li>
                  <li><a href={PAPER} target="_blank" rel="noopener">Paper (PDF)</a></li>
                  <li><a href={asset("isa/")}>Instruction set, bit by bit</a> and the <a href="https://github.com/parthDOOM/escapement/blob/master/docs/02-ISA.md">ISA reference</a></li>
                  <li><a href="https://github.com/parthDOOM/escapement/blob/master/docs/14-FIRMWARE-GUIDE.md">Firmware guide</a></li>
                  <li><a href="https://github.com/parthDOOM/escapement/blob/master/docs/16-BRING-UP.md">Bring-up</a></li>
                  <li><a href="https://github.com/parthDOOM/escapement/blob/master/docs/17-INSTRUMENT.md">Capture, streaming and PulseView</a></li>
                  <li><a href="https://github.com/parthDOOM/escapement/blob/master/docs/19-LINE-UNIT.md">Line unit and the USB keyboard</a></li>
                  <li><a href={`${REPO}/blob/master/docs/32-UNDERSTUDY.md`}>The understudy</a></li>
                  <li><a href={`${REPO}/blob/master/docs/34-CHIPS-FROM-VERILOG.md`}>Chips from their Verilog</a></li>
                  <li><a href={`${REPO}/blob/master/docs/35-PALLET.md`}>Pallet, a control link of our own</a></li>
                  <li><a href={`${REPO}/blob/master/docs/29-AI-USE.md`}>How AI was used</a></li>
                </ul>
              </div>
            </div>
          </div>
        </section>
      </main>
      <Footer>Built with Tiny Tapeout, LibreLane and OpenROAD, on SRAM macros from IHP-Open-PDK.</Footer>
    </>
  );
}
