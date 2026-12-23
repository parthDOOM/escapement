import { useEffect, useState } from "react";
import Header from "../components/Header";
import Pagination from "../components/Pagination";
import Ruler from "../components/Ruler";
import EthCircuit from "./EthCircuit";
import SwdCircuit from "./SwdCircuit";
import UsbCircuit from "./UsbCircuit";
import UsbFsCircuit from "./UsbFsCircuit";
import DoomCircuit from "./DoomCircuit";
import Pinout from "../components/Pinout";
import { scrollToSection, useJson } from "../lib/util";
import PinSchematic from "./PinSchematic";
import MeasuredI2c from "./MeasuredI2c";
import { BlockDiagram, FpgaVsAsic } from "./Blocks";
import type { CheckedRun, Firmware, Fpga } from "./types";
import { REPO } from "./types";
import TableBox from "../components/TableBox";

const SECTIONS = [
  ["bench", "Bench"],
  ["path", "Wiring"],
  ["pins", "Pins"],
  ["design", "On the FPGA"],
  ["results", "Results"],
  ["trace", "Traceability"],
  ["ethernet", "Ethernet"],
  ["swd", "SWD"],
  ["usb", "USB"],
  ["doom", "DOOM"],
  ["refuse", "Refusal"],
  ["learn", "Learning"],
  ["measured-i2c", "Measured I²C"],
  ["heldout", "Held-out"],
  ["puzzle", "Puzzle chip"],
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
const n = (v: number) => v.toLocaleString("en");
const AUDIT_REVISION = "6790603a92c00a10e5c2b0fbd9f9d55fb32e1783";
const FPGA_PROOF_REVISION = "57c1eafe58e50df88bb2b37fe4c6b4872665ac5e";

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
      <footer>
        <div className="wrap">
          <span>Escapement · Apache-2.0 · an entry to the Jane Street protocol emulator competition</span>
          <span><a href={`${REPO}/tree/master/fpga/tangprimer25k`}>Bench sources and results</a></span>
        </div>
      </footer>
    </>
  );
}

function Page({ d }: { d: Fpga }) {
  useEffect(() => {
    const anchor = location.hash.slice(1);
    if (anchor) scrollToSection(anchor);
  }, []);
  const ok = d.firmware.filter((f) => f.ok).length;
  const unc = d.firmware.filter((f) => f.uncertified);
  const digestMatches = d.firmware.filter((f) => f.ok && f.digest).length;
  const passed = d.stages.filter((s) => s.pass).length;
  const lut = d.pnr.util.LUT4, ff = d.pnr.util.DFF, bram = d.pnr.util.BSRAM;
  const commit = d.chip.commit ?? "";
  // a bitstream whose build checks failed and was packed by hand for the run (v3: chip.MANIFEST)
  const packed = !!d.chip.checks_failed;
  return (
    <>
      <section className="hero fpga-hero">
        <div className="wrap hero-grid">
          <div>
            <p className="eyebrow">Bench results · v3.4.1 release bitstream · {d.date}</p>
            <h1>On the <em>bench</em></h1>
            <p className="claim">The chip's RTL on an FPGA, driven pin for pin by the bring-up script it was written
              for. {d.verdict === "PASSED" ? "Every stage passes, and so does every bench below, all in one session on the release bitstream." : unc.length && ok + unc.length === d.firmware.length
                ? `Stage 5 flagged unfinished bundles: ${unc.map((f) => f.name.replace(/\.(asm|json)$/, "")).join(", ")}.`
                : "See the results below."}</p>
            <p className="lede">A Raspberry Pi Pico W plays the Tiny Tapeout demo board and a Sipeed Tang Primer 25K
              plays the chip. The run records {d.firmware.length} bench cases, with {digestMatches} execution
              digests matched to the model. The other passing case uses fault and timing-lead checks.</p>
            <p className="hero-hw"><a href="#v341-regression">Every bench, 22 December</a> ·{" "}
              <a href="#audited-run">Specification audit and FPGA equivalence</a> ·{" "}
              <a href="#measured-i2c">Measured I²C at the timing limits</a></p>
            <div className="facts">
              <div><b>{d.pinid.map.length}</b><span>signals wired, {d.pinid.pass ? "all identified" : "see wiring"}</span></div>
              <div><b>{passed} of {d.stages.length}</b><span>bring-up stages pass</span></div>
              <div><b>{ok} of {d.firmware.length}</b><span>bench cases pass their recorded checks</span></div>
              <div><b>{d.clock_mhz?.toFixed(4)}</b><span>MHz, the clock the chip measured</span></div>
              <div><b>{d.pnr.fmax_mhz?.toFixed(1)}</b><span>MHz, nextpnr's estimate for the routed build</span></div>
              {packed
                ? <div><b>{d.chip.checks_failed}</b><span>clock routing and skew checks failed</span></div>
                : <div><b>{d.chip.skew_ns?.toFixed(3)} ns</b><span>clock skew across every clock sink</span></div>}
            </div>
          </div>
          <figure className="panel photo">
            <img src="../img/bench-setup.jpg" width={1400} height={963}
              alt="The bench: a Raspberry Pi Pico W on the left, its pins wired by a bundle of coloured jumpers to the three Pmod sockets of a Sipeed Tang Primer 25K Dock lying on a breadboard on the right, with a USB-C cable in the Dock and a USB cable in the Pico." />
            <figcaption>The bench as it ran: the Pico W (left) and the Tang Primer 25K Dock (right), each powered
              over its own USB cable, joined by 32 jumpers. See the <a href="#path">pin schematic</a>.</figcaption>
          </figure>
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
            <p><strong>The host.</strong> The Pico W runs the bring-up script. Its GPIO and PWM supply the host
              link, protocol pins and clock through the <code>barepico.py</code> shim.</p>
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

      <Ruler n={13} />

      <section id="design">
        <div className="wrap">
          <div className="sec-head">
            <h2>The design on the FPGA</h2>
            <p className="lede">The same blocks as the silicon floorplan, synthesised for the GW5A with their boundaries
              kept. Each label gives the bit count in the direction of its arrow.</p>
          </div>
          <figure className="panel scroll-x"><BlockDiagram d={d} /></figure>
          <div className="stats" style={{ marginTop: "2rem" }} aria-label="FPGA build">
            <div><b>{n(lut[0])}</b><span>LUT4 of {n(lut[1])} ({Math.round((100 * lut[0]) / lut[1])}%)</span></div>
            <div><b>{n(ff[0])}</b><span>flip-flops of {n(ff[1])} ({Math.round((100 * ff[0]) / ff[1])}%)</span></div>
            <div><b>{bram[0]}</b><span>block RAMs of {bram[1]}</span></div>
            <div><b>{d.pnr.fmax_mhz?.toFixed(1)} MHz</b><span>nextpnr's routed estimate (bench run at 25 MHz)</span></div>
            <div><b>{d.chip.skew_ns?.toFixed(3)} ns</b><span>clock skew{packed ? ", the falling-edge sink" : ""}</span></div>
          </div>
          <div className="cols" style={{ marginTop: "3rem" }}>
            <div className="prose">
              <h3>One design, two forms</h3>
              <p>The RTL as a GW5A bitstream and as the IHP SG13CMOS5L layout, both version 3.4.1. The FPGA column counts each block
                with its boundaries kept ({n(d.hierarchy.total.lut4)} LUT4 in all); the bitstream itself, flattened
                and optimised across blocks, uses {n(lut[0])}. The silicon column is the signed-off version 3.4.1 layout.</p>
              <p>A full gate-level drawing of either is a wall of boxes: tens of thousands of cells. The die views on
                the <a href="../silicon/">layout page</a> show the real layout down to the transistors.</p>
              <p className="note">{d.pnr.hold_flags === 0 ? "nextpnr reported no hold flags for this build." :
                `nextpnr reported ${d.pnr.hold_flags} hold flags for this build.`} Earlier builds reported block RAM
                address hold flags, which a stand-alone counter feeding a block RAM also reproduced. The build requires
                a global clock, at most 0.05 ns skew, setup at 25 MHz and no hold flags outside the block RAM address pins
                {packed ? " (this bitstream failed the first two checks)" : ""}. Bring-up stage 3 exercises the memories
                on the board.</p>
            </div>
            <FpgaVsAsic d={d} />
          </div>
        </div>
      </section>

      <Ruler n={14} />

      <section id="results" className="band">
        <div className="wrap">
          <div className="sec-head">
            <h2>Bring-up {d.verdict === "PASSED" ? "passed" : "result"}</h2>
            <p className="lede">The bring-up script's six stages, in order, each with what it proves and what it
              measured on this run.</p>
          </div>
          <TableBox label="The bring-up stages and their results" stack>
            <table>
              <thead><tr><th>Stage</th><th>Proves</th><th>Result on the board</th></tr></thead>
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
            <p>{digestMatches} cases matched the model's 32-bit execution digest, either directly on the board or by replay.
              The Ethernet transceiver fixture <code>eth_trx.json</code> was checked for faults and timing lead.
              Each certificate gives a lower bound on the lead, in ticks between queueing an event and its deadline.
              A dash means no queued event updated the measured minimum.</p>
          </div>
          <FirmwareTable fw={d.firmware} />
        </div>
      </section>

      <Ruler n={15} />

      <section id="trace">
        <div className="wrap">
          <div className="sec-head">
            <h2>Exactly what ran</h2>
          </div>
          <div className="cols">
            <dl className="trace">
              <dt>Commit</dt><dd><a href={`${REPO}/commit/${commit}`}>{commit}</a>{[d.chip.branch, d.chip.dirty ? "modified" : ""].filter(Boolean).length > 0 &&
                ` (${[d.chip.branch, d.chip.dirty ? "modified" : ""].filter(Boolean).join(", ")})`}</dd>
              <dt>Bitstream</dt><dd>sha256 {d.chip.bitstream_sha256}</dd>
              {d.chip.built && <><dt>Built</dt><dd>{d.chip.built}</dd></>}
              <dt>Tools</dt><dd>{d.chip.tools}</dd>
              <dt>Firmware</dt><dd>the bundles of {d.bundles.date}, {d.bundles.files} files checked by SHA-256 on the laptop and on the Pico (<a href={`${REPO}/blob/master/${d.files}/${d.bundles.list}`}>list</a>)</dd>
              <dt>Evidence</dt><dd><a href={`${REPO}/tree/master/${d.files}`}>{d.files}</a></dd>
            </dl>
            <div className="prose">
              <p>Each build writes a manifest with the commit and the sha256 of every input. The bring-up log, the
                stage 5 telemetry of every program, the place-and-route log of
                {" "}{d.pnr_date === d.date ? "this run" : `the build of ${d.pnr_date}, whose bitstream this run used`}, and the wiring check of
                {" "}{d.pinid.date}, are kept next to the bench sources, and this page is generated from them.</p>
              <p>{packed
                ? "This run's bitstream was packed by hand after the clock routing and skew checks failed. Its sha256 is in the manifest."
                : "The manifest gives the SHA-256 of the bitstream used in this run."} To repeat the
                run, follow <a href={`${REPO}/tree/master/fpga/tangprimer25k`}>fpga/tangprimer25k</a>: two boards,
                32 jumper wires and the OSS CAD Suite.</p>
            </div>
          </div>
          <AuditEvidence audit={d.audited_run} />
          <RegressionEvidence run={d.regression_run} />
        </div>
      </section>

      <Ruler n={16} />

      <section id="ethernet" className="band">
        <div className="wrap">
          <div className="sec-head">
            <h2>10BASE-T with a laptop</h2>
            <p className="lede">At 40 MHz, the Dock connects to a laptop's Ethernet port through resistors, capacitors
              and a patch cable cut open at one end. The bench verified each direction on its own, then combined
              them to answer the laptop's ping and echo its UDP datagrams.
              <span className="run-dates">Last run on version 3.4.1, 22 December 2026; first on version 3, 16 November.</span></p>
          </div>
          <div className="facts" style={{ marginBottom: "2rem" }}>
            <div><b>20 of 20</b><span>test frames from <code>eth_tx</code> counted by the laptop, in three runs on v3.4.1, as on v3.1</span></div>
            <div><b>32 of 32</b><span>received frames with a good FCS on v3.4.1; 25 of 25 on v3.1</span></div>
            <div><b>9 of 10</b><span>pings answered by <code>eth_trx</code> on v3.4.1, with the Pico as the IP stack (7 of 10 logged on v3.1)</span></div>
            <div><b>19 of 20</b><span>UDP datagrams echoed intact on v3.4.1, the first UDP echo on the bench</span></div>
            <div><b>0.9 ms</b><span>to push a frame over the bit-banged link</span></div>
          </div>
          <figure className="panel">
            <div className="scroll-x"><EthCircuit /></div>
            <figcaption>The bench circuits as run on 22 December: the v3.1 receive bias, and a pull-down on each
              transmit line, which holds it while the chip has released it. The chip drives the pair the laptop
              receives on and listens on the pair the laptop sends on. Both circuits are wired during receive so the
              chip's link pulses keep the laptop's link up.</figcaption>
          </figure>
          <figure className="panel photo" style={{ marginTop: "2rem" }}>
            <img src="../img/eth-bench-2026-12-22.jpg" width={1400} height={703} loading="lazy"
              alt="The Ethernet bench on 22 December: the patch cable cut open at one end (left), its green and orange pairs running to the breadboard (right) that holds the transmit and receive networks and the pull-downs, wired to the Tang Primer 25K Dock and the Pico W." />
            <figcaption>The bench of 22 December, which answered ping and UDP echo: the cut cable (left), its pairs
              into the breadboard (right), and the Dock and the Pico W (top).</figcaption>
          </figure>
          <figure className="panel photo" style={{ marginTop: "2rem" }}>
            <img src="../img/eth-board.jpg" width={1400} height={654} loading="lazy"
              alt="The breadboard close up, in November: jumpers from the Dock and the cut-open cable's conductors, joined only by resistors and small ceramic capacitors, the transmit network and the receive network side by side." />
            <figcaption>The breadboard close up, in November, before the transmit pull-downs: nothing but resistors
              and capacitors between the chip's pins and the cable.</figcaption>
          </figure>
          <div className="cols" style={{ marginTop: "2rem" }}>
            <div className="prose">
              <p><strong>Transmit.</strong> <code>eth_tx</code> keeps the laptop's link up with a pulse every 16 ms
                and sends each frame the Pico pushes into its mailbox, 0.9 ms of register writes a frame. Windows'
                own packet capture showed all 20 test frames, <code>escapement eth_tx 1</code> to <code>20</code>,
                and the port counted no error. With the cable unplugged the same run counts none. The line unit's
                report that a frame was sent says only that it left the pins, so the laptop's counters are the
                end-to-end check.</p>
              <p><strong>Two programs in one load.</strong> <code>eth_rx</code> needs the chip's one line unit, so
                the receive bench makes its link pulses in a second context from timed pin events. While the laptop
                sends, that context's timer keeps exact time, so the pulses never stop.</p>
            </div>
            <div className="prose">
              <p><strong>Receive.</strong> <code>eth_rx</code> was written for a line receiver behind a
                transformer. Here an FPGA pin's input threshold stands in for one, so the bias network had to be
                found by experiment (below). The capture unit recorded the line's edges at the pin after each change,
                and with the last one the chip received the laptop's DHCP, ARP and multicast traffic, every frame
                with a good FCS.</p>
              <p><strong>A ping.</strong> <code>eth_trx</code> switches the one line unit between receiving and
                sending, which 10BASE-T's half duplex allows, and the Pico acts as the protocol stack. In the logged
                run the laptop's ping got 7 of 10 echo replies, 154 to 178 ms each, almost all of it the bit-banged
                host link; with the fixed link pulse (below), a later run, checked by hand, got 99 of 100. No chip
                change was needed.</p>
              <p><strong>On version 3.4.1.</strong> On 22 December the release bitstream sent 20 of 20 frames in three
                runs and received 32 of 32 with a good FCS. Ping first failed: the chip received every ARP request and
                reported its replies sent, yet the laptop counted none. <code>eth_trx</code> releases the transmit
                lines between frames, and with nothing to hold them they float; <code>eth_tx</code> tolerates that,
                <code> eth_trx</code> does not. A pull-down on each line (1 kΩ on TD+, 10 kΩ on TD−) fixed it: 9 of 10
                pings answered in 150 to 310 ms, and 19 of 20 UDP datagrams echoed intact. The chip and its programs
                were not changed.</p>
              <p><strong>The link pulse.</strong> With link pulses made of timed pin events, the laptop's link came
                and went, about 0.6 s up and 2.3 s down, though the chip's timer showed the pulses never stopping.
                Starting each pulse with 100 ns of both pins driven low fixed it: with that lead the link holds. Why
                the lead helps is not yet known.</p>
            </div>
          </div>
          <div className="sub-head">
            <h3>How the receive circuit got there</h3>
            <p>Five versions, each changed for the reason given. The first four were judged by the line check: the
              capture unit's record of the high and low times at the pin. A clean 10BASE-T line at 40 MHz shows only
              50 and 100 ns runs, as many low as high. The fifth was judged by the receive count, which resolves a
              skew finer than the check's one tick.</p>
          </div>
          <TableBox label="The receive circuit, version by version" stack>
            <table>
              <thead><tr><th>Circuit</th><th>Why</th><th>What the pin showed</th></tr></thead>
              <tbody>
                {ETH_STEPS.map(([c, why, got, ok], i) => (
                  <tr key={i}>
                    <td className="mono nobr">{c}</td>
                    <td>{why}</td>
                    <td><span className={"pill " + (ok ? "ok" : "bad")}>{ok ? "clean" : "no"}</span> {got}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableBox>
          <p className="note" style={{ marginTop: "1.5rem" }}>
            <a href={`${REPO}/tree/master/fpga/tangprimer25k#ethernet-10base-t-2026-11-16`}>Circuits, captures and commands</a> ·{" "}
            <a href={`${REPO}/blob/master/fpga/results/2026-12-22-bench/RUNLOG.md`}>22 December run</a></p>
        </div>
      </section>

      <Ruler n={17} />

      <section id="swd">
        <div className="wrap">
          <div className="sec-head">
            <h2>The chip debugs an RP2040</h2>
            <p className="lede">The firmware <code>swd_idcode</code> is an Arm Serial Wire Debug host. Here it debugs a
              second Raspberry Pi Pico through that Pico's 3-pin debug header, as a debug probe would, while a logic
              analyser that is not ours records the two wires and sigrok's decoder reads them.
              <span className="run-dates">Last run on version 3.4.1, 22 December 2026; first on version 3, 17 November.</span></p>
          </div>
          <div className="facts" style={{ marginBottom: "2rem" }}>
            <div><b>0x0BC12477</b><span>the RP2040's debug port ID, read by the chip</span></div>
            <div><b>15 of 15</b><span>accesses after the wake-up decoded off the wire as the chip reported them</span></div>
            <div><b>640 ns</b><span>every SWCLK phase as measured: 16 ticks at 25 MHz</span></div>
            <div><b>2 of 2</b><span>cores selected by TARGETSEL; none answers a TARGETSEL that names no port</span></div>
          </div>
          <figure className="panel">
            <div className="scroll-x"><SwdCircuit /></div>
            <figcaption>The wiring. Each line from the Dock goes to a breadboard row, and from it to the spare Pico
              twice: to its debug header, which is the target, and to a GPIO that the same board samples. The debug
              port is separate hardware from the cores, so one Pico can be the target and run the analyser firmware
              at once. The Pico W's own wires to those two Dock holes are unplugged for this run.</figcaption>
          </figure>
          <figure className="panel photo" style={{ marginTop: "2rem", maxWidth: "760px", marginInline: "auto" }}>
            <img src="../img/swd-bench.jpg" width={1400} height={1404} loading="lazy"
              alt="The SWD bench: the Tang Primer 25K Dock and the bench Pico W on the right, the target Pico on the left on its own USB cable, and a small breadboard where the debug lines meet the target's analyser inputs." />
            <figcaption>The SWD bench: the Dock and the bench Pico W (right), the target Pico (left), and the
              breadboard where SWCLK and SWDIO reach both its debug header and the GPIOs it samples them on.</figcaption>
          </figure>
          <div className="cols" style={{ marginTop: "2rem" }}>
            <div className="prose">
              <p><strong>The host only asks.</strong> The bench Pico W pushes one command at a time into the
                chip's mailbox and reads the reply. Every SWCLK and SWDIO edge comes from the chip, at 25 MHz with
                SWCLK at 781 kHz. Nothing is written to the target's memory and no core is halted: the session reads
                the debug port, powers up the debug domain, and reads one word of the boot ROM through the AP.</p>
              <p><strong>A multi-drop port.</strong> The RP2040 puts core 0, core 1 and a rescue port on the same two
                wires (SWD protocol version 2). They start dormant, and a probe must wake them and select one before
                any of them answers. <code>swd_idcode</code> gained both for this bench: one command bit sends the
                wake-up sequence and a line reset, and a debug-port write to address 0xC goes out as TARGETSEL, which
                no target acknowledges. The sequences are the ones OpenOCD sends, and the program keeps its timing
                certificate.</p>
            </div>
            <div className="prose">
              <p><strong>Judged from outside.</strong> The spare Pico runs gusmanb's LogicAnalyzer firmware (v6.0)
                and samples both lines at 25 MS/s during each step. sigrok's <code>swd</code> decoder reads each
                recording. In every access after the wake-up, it took off the wire exactly the data the chip reported
                to its host, or the data the host asked it to write, each with ACK OK.</p>
              <p><strong>The control fails.</strong> The DPIDR recording with one SWDIO pulse inverted no longer
                decodes to the chip's value. The wake-up step is judged on its clock only: sigrok's decoder (0.7.2)
                has no dormant state or TARGETSEL, so it reads the selection alert as packets. The next step shows
                that the wake-up worked, because the RP2040 answers only once it is woken and selected.</p>
            </div>
          </div>
          <div className="sub-head">
            <h3>The session, step by step</h3>
            <p>Each row is one host command, recorded on its own. The chip column is what the firmware reported to the
              host; the decoder column is what sigrok read from the analyser's recording of the wires.</p>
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
            in <a href={`${REPO}/tree/master/fpga/tangprimer25k#swd-the-chip-debugs-an-rp2040-2026-11-17`}>fpga/tangprimer25k</a>.</p>
          <p className="note">On 22 December the version 3.4.1 release bitstream ran the same session: both cores
            read the same values, the TARGETSEL that names no port got no answer, and sigrok again read every access
            after the wake-up off the wire, each ACK OK.{" "}
            <a href={`${REPO}/blob/master/fpga/results/2026-12-22-bench/RUNLOG.md`}>22 December run</a></p>
        </div>
      </section>

      <Ruler n={18} />

      <section id="usb" className="band">
        <div className="wrap">
          <div className="sec-head">
            <h2>A keyboard on a laptop's USB port</h2>
            <p className="lede">The firmware <code>usb_hid</code> makes the chip a low-speed USB keyboard. It uses
              the shared line unit, with two general-purpose pins wired to the laptop through resistors. Windows enumerates
              it, and it types a line into a window: at low speed (1.5 Mb/s) with the library's <code>usb_hid</code>, and
              at full speed (12 Mb/s) with a probe written for the bench.
              <span className="run-dates">Last run on version 3.4.1, 22 December 2026, at low and full speed; first on version 3.1, 22 November, at low speed.</span></p>
          </div>
          <div className="facts" style={{ marginBottom: "2rem" }}>
            <div><b>6 of 6</b><span>low-speed runs typed exactly the line the chip was given, on v3.1 and again on v3.4.1</span></div>
            <div><b>151</b><span>characters in the longest low-speed line, 302 key reports</span></div>
            <div><b>4.69</b><span>bit times for reply turnaround in the audited host model, inside USB's 2 to 6.5</span></div>
            <div><b>24 MHz</b><span>the chip's clock: 16 ticks a bit, the Pico's 144 MHz divided by 6</span></div>
          </div>
          <figure className="panel" style={{ marginBottom: "2rem" }}>
            <div className="scroll-x"><UsbCircuit /></div>
            <figcaption>The wiring. Each data line goes through 27 Ω, the series resistance a low-speed driver
              normally has, to an ordinary USB cable cut open at its far end. The 1.5 kΩ on D− is how a low-speed
              device tells the computer it is there; it hangs from a Pico pin, so the keyboard plugs in only once
              <code> usb_hid</code> is running. The Pico W's own wires to those two Dock holes are unplugged for this
              run.</figcaption>
          </figure>
          <div className="cols">
            <figure className="panel photo">
              <img src="../img/usb-bench.jpg" width={1400} height={914} loading="lazy"
                alt="The USB bench: the laptop, the Tang Primer 25K Dock and the bench Pico W, and the breadboard with the USB cable's two data lines and their resistors." />
              <figcaption>The low-speed USB bench, with the cut cable plugged into the laptop.</figcaption>
            </figure>
            <figure className="panel photo">
              <img src="../img/usb-board.jpg" width={1400} height={1050} loading="lazy"
                alt="The USB bench close up: the cut USB cable, the breadboard with the two 27 ohm resistors and the 1.5 kilohm pull-up, and the wires to the Dock's J6 socket and the Pico." />
              <figcaption>Close up: a 27 Ω resistor on each data line and the 1.5 kΩ pull-up on D−.</figcaption>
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
                fails it, and so does a keyboard that never enumerates.</p>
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
          <p className="note" style={{ marginTop: "1.5rem" }}>These low-speed runs (1.5 Mb/s) used the pid.codes
            test ID 1209:0001. The 3.1 run was logged, the 3.3 repeat was not, and on 22 December the v3.4.1
            release bitstream passed 6 of 6 again, logged: five 26-character lines and one of 151.{" "}
            <a href={`${REPO}/tree/master/fpga/tangprimer25k#usb-keyboard-2026-11-22`}>Circuit, log and commands</a></p>

          <div className="sub-head" id="usb-full-speed">
            <h3>Full speed: a line typed at 12 Mb/s</h3>
            <p>At 48 MHz the line unit has four ticks a bit. On 20 December the v3.4.1 build enumerated as a
              full-speed HID keyboard and sent one key, X, pressed and released. On 22 December it typed whole lines,
              judged as the low-speed bench judges them.</p>
          </div>
          <div className="facts" style={{ marginBottom: "2rem" }}>
            <div><b>6 of 6</b><span>runs typed exactly the line and Enter: five of 24 characters and one of 165</span></div>
            <div><b>5.79 s</b><span>for the 165-character line and Enter, 332 key reports, each acknowledged</span></div>
            <div><b>96 + 128</b><span>host-model cases the probe passed before every bench run, then <code>escert</code> CHECKED</span></div>
            <div><b>48 MHz</b><span>the chip's clock: the Pico's 144 MHz divided by 3</span></div>
          </div>
          <figure className="panel" style={{ marginBottom: "2rem" }}>
            <div className="scroll-x"><UsbFsCircuit /></div>
            <figcaption>The full-speed wiring: the low-speed circuit with the 1.5 kΩ moved to D+, where a
              full-speed device announces itself, still switched by the Pico's GP9. Two more Pico pins sit on D+ and
              D− on the cable side as a passive sampler that records the host's tokens without driving the
              line.</figcaption>
          </figure>
          <div className="cols">
            <figure className="panel photo">
              <img src="../img/usb-fs-bench.jpg" width={1400} height={635} loading="lazy"
                alt="The full-speed USB bench: the breadboard with the cut USB cable's wires, the two 27 ohm resistors and the pull-up, the Pico W, and the Tang Primer 25K Dock with its bundle of jumpers." />
              <figcaption>The full-speed bench, 22 December: the cut cable (left) into the breadboard, the Pico W
                and the Dock (right).</figcaption>
            </figure>
            <div className="prose">
              <p><strong>The probe.</strong> The 20 December probe, unchanged but for two things: it stops after a
                number of acknowledged reports the bench sets for each line, and it takes one mailbox word per report.
                With two, the context waited for the Pico's second word, missed the computer's polls, and Windows
                stopped polling: the last key repeated. The change was gated by the 20 December model cases and 128
                line cases with the host model, including a lost ACK, an LED request and a slow host.</p>
              <p><strong>Judged from the laptop.</strong> A run passes only if Windows lists the keyboard as OK, a
                window receives exactly the line and Enter, every report is acknowledged with no fault, and no
                modifier key is left held. Signals at the connector were not measured.{" "}
                <a href={`${REPO}/blob/master/fpga/results/2026-12-22-bench/RUNLOG.md`}>22 December run</a>{" "}·{" "}
                <a href={`${REPO}/blob/master/fpga/results/2026-12-20-usb-full-speed/RUNLOG.md`}>20 December run</a>{" "}·{" "}
                <a href={`${REPO}/blob/2a59ae3759a468089184d12801f34e15b4246f16/test/cosim/test_cosim.py#L453`}>Directed full-speed tests</a></p>
            </div>
          </div>
        </div>
      </section>

      <Ruler n={19} />

      <section id="doom">
        <div className="wrap">
          <div className="sec-head">
            <h2>DOOM, with the chip as its input/output processor</h2>
            <p className="lede">A Pico W runs the shareware DOOM and sends every frame and every sound to the chip as words
              on the host link. One context streams the frames to an OLED over I2C, a second plays the sound as PWM into a
              laptop's headset jack, a third checks the I2C bus against Fast-mode limits, and a fourth can record the
              sound pin.
              <span className="run-dates">Last run on version 3.4.1, 22 December 2026; first on version 3.1, 23 November.</span></p>
            <p className="lede"><em>I have long been a DOOM fan, and have watched it run on nearly anything that can
              compute, from MS-DOS PCs to lab-grown neurons. Once the bench worked, the chip had to have its turn.</em></p>
          </div>
          <div className="facts" style={{ marginBottom: "2rem" }}>
            <div><b>0 of 557,287</b><span>sound words lost on the host link in a three-minute run, and 0 of 2,488 frames</span></div>
            <div><b>12.4</b><span>frames a second on the 128×64 panel, 1,025 bytes each at 400 kHz</span></div>
            <div><b>11,023</b><span>samples a second played by <code>pwm_audio</code> (2,268 ticks each at 25 MHz), 8 bits on an 88 kHz carrier</span></div>
            <div><b>3.0×</b><span>the link's measured capacity over what the game needs at full speed</span></div>
          </div>
          <div className="cols">
            <figure className="panel photo">
              <img src="../img/doom-bench.jpg" width={1050} height={1400} loading="lazy"
                alt="DOOM on the bench: the OLED on the breadboard showing a dithered frame of the game, the resistors and capacitors of the sound circuit above it, and the bundle of jumpers to the Tang Primer 25K Dock at the bottom right." />
              <figcaption>The OLED shows the game; the parts above it make the chip's PWM into sound for the laptop's
                headset jack.</figcaption>
            </figure>
            <div className="prose">
              <p><strong>The game on the Pico, the signals on the chip.</strong> rp2040-doom runs on the Pico W as it
                would on its own, except that its VGA and I2S output go to a backend that turns each frame into a
                128×64 picture and each sound buffer into 8-bit samples, and feeds both to the chip's mailboxes every
                millisecond. The keyboard and mouse come from a window on the laptop, over USB serial.</p>
              <p><strong>A picture from 320×200.</strong> Each frame is averaged five columns to two and 25 rows to
                eight, stretched from its 2nd to its 98th percentile of brightness, and dithered to black and white
                with Atkinson's method, which keeps dark areas black. <code>i2c_burst</code>'s stream mode sends the
                1,024 bytes straight from the mailbox; a word that is late holds SCL low, which I2C allows.</p>
              <p><strong>Sound that cannot be late.</strong> <code>pwm_audio</code> plays each sample as eight PWM
                periods with every edge at an absolute deadline, and certifies. A ring of 128 words on the tape absorbs
                the host's timing: a full ring leaves the word in the mailbox, which holds the host back, and an empty
                one plays silence and counts it.</p>
              <p>A mailbox holds two words and STATUS reports whether it is full. The Pico pushes at most one
                word to each mailbox with room per STATUS read. The Pico checks the host error flag during play.</p>
            </div>
          </div>
          <figure className="panel" style={{ marginTop: "2rem" }}>
            <div className="scroll-x"><DoomCircuit /></div>
            <figcaption>The sound circuit filters the 88 kHz PWM carrier and attenuates the signal for the laptop's
              microphone input. The filter pole is about 5.2 kHz with the resistor divider in place and the laptop
              disconnected. The 1.5 kΩ load lets the laptop recognise a headset microphone.</figcaption>
          </figure>
          <p className="note" style={{ marginTop: "1.5rem" }}>The game side, rp2040-doom with the console's backend, is
            GPL-licensed and uses id Software's game data, so it is kept outside this repository. On 22 December,
            on the version 3.4.1 release bitstream, a 65-second scripted run sent 181,418 sound words and 817 frames
            with none dropped or lost and no I²C error. The firmware, the
            models, the tests and the load model are in the repository: <a href={`${REPO}/blob/master/docs/25-DOOM-CONSOLE.md`}>docs/25-DOOM-CONSOLE.md</a>.</p>
        </div>
      </section>

      <Ruler n={20} />

      <section id="refuse" className="band">
        <div className="wrap">
          <div className="sec-head">
            <h2>Asked for the impossible, the chip refuses where it was foretold</h2>
            <p className="lede">Two programs exercise the chip's refusal checks. A UART with a five-tick bit period
              misses the deadline for queueing its second edge. Another program tries to drive an unowned pin.
              The certificate checker refutes both, and the FPGA records each fault where the model predicts it.
              <span className="run-dates">Last run on version 3.4.1, 22 December 2026; run on every version since 3.1, 24 November.</span></p>
          </div>
          <div className="facts" style={{ marginBottom: "2rem" }}>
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

      <Ruler n={21} />

      <section id="learn">
        <div className="wrap">
          <div className="sec-head">
            <h2>A remote it was never programmed for, learned from its own capture</h2>
            <p className="lede">The Pico plays the frames of a PT2262 433 MHz socket remote, from a sigrok recording,
              onto one of the chip's pins. The chip never sees the file, only the pin: its capture unit records the
              frames, <code>esclearn</code> learns the code from that capture, and <code>escgen</code> generates a
              receiver and a transmitter, both certified, which then run on the same chip.
              <span className="run-dates">Last run on version 3.4.1, 22 December 2026; run on every version since 3.1, 24 November.</span></p>
          </div>
          <div className="facts" style={{ marginBottom: "2rem" }}>
            <div><b>200</b><span>edges of four frames recorded by the chip, with the line's level at START</span></div>
            <div><b>290 / 920 µs</b><span>the learned marks of a 0 and a 1, 25 bits a frame, 9.817 ms between frames on v3.4.1</span></div>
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
                decodes as the address sent, and since version 3.4 rc-switch, a decoder written by other people, too. The first run, with one frame, timed 24 of 25 marks, and the judge rightly
                read nothing. Log, capture and generated programs:
                <a href={`${REPO}/tree/master/fpga/tangprimer25k#learned-on-the-bench`}> fpga/tangprimer25k</a>.</p>
            </div>
          </div>
        </div>
      </section>

      <MeasuredI2c result={d.measured_i2c} />

      <Ruler n={22} />

      <section id="heldout" className="band">
        <div className="wrap">
          <div className="sec-head">
            <h2>Eight protocols drawn at random, on the same chip</h2>
            <p className="lede">The held-out round wrote eight protocols drawn at random from a public pool by a sealed draw, on
              version 3.1 as tagged. A second Pico recorded the FPGA's digital pins. The host Pico W also
              acted as the M-Bus master at logic level.
              <span className="run-dates">Last run on version 3.4.1, 22 December 2026; first on version 3.1, 25 November.</span></p>
          </div>
          <div className="facts" style={{ marginBottom: "2rem" }}>
            <div><b>94 of 94</b><span>bring-up bundles within their certificates. Of the eight held-out bundles, five matched by digest and three by first fault. On v3.4 all eight matched the model, three by replay.</span></div>
            <div><b>7 of 7</b><span>captured programs passed their judges, on v3.1 and again on v3.4.1: the simulator, the protocol's limits, and sigrok where it can</span></div>
            <div><b>0</b><span>controls passed: each judge refused the same capture with one pulse inverted</span></div>
            <div><b>22.0</b><span>bit times from each M-Bus telegram to the slave's reply, live with the Pico W as master</span></div>
          </div>
          <div className="cols">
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
                <a href={`${REPO}/tree/master/fpga/tangprimer25k#held-out-round-on-the-bench-2026-11-25`}> fpga/tangprimer25k</a>.</p>
              <p><strong>The recorder loads the bus.</strong> On 22 December the first two attempts failed in five
                programs: the recorder's inputs pull their nets down against the Pico W's equally weak pull-up, so each
                recorded line idled near the threshold and picked up its neighbour's edges. With an external pull-up on
                each recorded line, all seven passed.{" "}
                <a href={`${REPO}/blob/master/fpga/results/2026-12-22-bench/RUNLOG.md`}>22 December run</a></p>
            </div>
          </div>
        </div>
      </section>

      <Ruler n={23} />

      <section id="puzzle">
        <div className="wrap">
          <div className="sec-head">
            <h2>The chip of Jane Street's 2026 puzzle, played as its tester would</h2>
            <p className="lede">Jane Street's 2026 reverse-engineering puzzle published the layout of a small chip and
              nothing else. Recovered from that layout, it judges 11 × 11 Star Battle boards sent one cell per clock and
              answers with a 16-byte message. Firmware 91, <code>puzzle_chip</code>, makes the chip behave as that one,
              pin for pin. Here the Pico plays the puzzle's tester: it drives the clock, reset, enable and data bit on
              bank B, and reads the byte on <code>uio[7:0]</code> and the success flag just before every rising edge.
              <span className="run-dates">Last run on version 3.4.1, 22 December 2026; first on version 3.4, 6 December.</span></p>
          </div>
          <div className="facts" style={{ marginBottom: "2rem" }}>
            <div><b>113 of 113</b><span>sequences matched on each image. Of 18,960 stimulus periods, the judge compared 18,847 readings, starting at each sequence's second rising edge.</span></div>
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
                (a shortest period of 439 µs), so the bench shows what the chip answers, not how fast. The rating, a
                period down to 5.68 µs, about 176 kHz, is checked on the simulator at every alignment with the
                firmware's two loops, the checker's poll and the mirror's copy. This run is of the program as it was
                paired on 6 December, after its earlier rating was found to rest on tests that never moved the checker's
                poll; the unpaired program gave the same results on 4 December, and the version 3.4.1 release
                bitstream gave them again on 22 December (shortest period 409 µs). The same program, at that rated clock, is in the <a href="../#play">playground</a>.
                Log, sequences and judge: <a href={`${REPO}/tree/master/fpga/tangprimer25k#the-puzzle-chip`}>fpga/tangprimer25k</a>;
                the program and its proofs: <a href={`${REPO}/blob/master/docs/26-PUZZLE-CHIP.md`}>the puzzle chip</a>.</p>
            </div>
          </div>
        </div>
      </section>
    </>
  );
}

/** The receive circuit's versions (fpga/tangprimer25k/README.md, Ethernet): circuit, reason, result. */
const ETH_STEPS: [string, string, string, boolean][] = [
  ["1 kΩ series · bias 2.0 V",
    "A swing of about ±0.9 V around 2 V stays inside the pin's supply and idles high, as eth_rx expects, assuming the pin switches near half its supply.",
    "Never low in 25 s while the laptop sent about 40 frames: the swing did not reach the real switching point.", false],
  ["100 Ω series · bias 2.0 V",
    "0.86 of the laptop's swing reaches the pin instead of 0.375, to cross the switching point wherever it is; the pin's input diodes clip the excess.",
    "Frames arrived and eth_rx locked on (the first bytes were the broadcast address), then lost sync. Lows 25 ns against 75 ns highs: the bias sits far above the switching point.", false],
  ["bias 1.32 V (1.5 kΩ up, 1 kΩ down)",
    "Move the idle level toward the switching point. The divider's resistance stays 600 Ω, so the swing does not change.",
    "Lows 25 to 50 ns, and some missed altogether (175 ns highs): every frame check sequence bad.", false],
  ["bias 0.94 V (1 kΩ || 1.5 kΩ down)",
    "One step further down, with the swing about the same (430 Ω).",
    "Only 50 and 100 ns runs, as many low as high; 20 of 20 frames with a good FCS. The pin switches near 1 V.", true],
  ["bias 1.12 V (two 10 kΩ across the 1.5 kΩ up)",
    "On 22 November the 0.94 V bias gave 13 good frames of 38, with the highs short: the pin now switched higher. One 10 kΩ across the pull-up (1.04 V) gave 41 of 47; the divider stays near 400 Ω, so the swing is unchanged.",
    "25 of 25 frames with a good FCS.", true],
];

/** The judged SWD session (fpga/tangprimer25k/results/2026-11-17/swd-judge/swdjudge.log):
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

function AuditEvidence({ audit }: { audit: CheckedRun }) {
  const record = `${REPO}/blob/${AUDIT_REVISION}/${audit.files}`;
  const proof = `${REPO}/blob/${FPGA_PROOF_REVISION}/${audit.files}/FPGA-EQUIVALENCE.md`;
  return (
    <>
      <div className="sub-head" id="audited-run">
        <h3>Specification audit bench run</h3>
        <p>{audit.date} · Verified v3.4 bitstream, with the audited firmware loaded over SPI.</p>
      </div>
      <div className="cols" style={{ marginTop: "1rem" }}>
        <div className="prose">
          <p>All <strong>{audit.library_matches} library programs</strong> matched the reference model and met their timing
            certificates. The {audit.total} bench bundles included fixtures. Of these, {audit.direct} matched the model
            directly on the board, {audit.replay} matched by replay, and {audit.fault_lead} passed fault and lead checks.</p>
          <p><a href={`${record}/RUNLOG.md`}>Bench record</a> · <a href={`${record}/proof.json`}>Checked telemetry</a></p>
        </div>
        <div className="prose">
          <h3>Gowin synthesis and SRAM equivalence</h3>
          <p>The archived synthesis netlist for that bitstream was proved equivalent to the FPGA RTL after reset.
            The miters shared SRAM read data, and separate proofs checked the FPGA and IHP SRAM wrappers against
            the same port contract at 256, 512 and 1,024 words. The proof ends at synthesis. The timing report
            and bench record cover the routed build.</p>
          <p><a href={proof}>Proof scope, artifact hashes and controls</a></p>
        </div>
      </div>
    </>
  );
}

function RegressionEvidence({ run }: { run: CheckedRun }) {
  const record = `${REPO}/blob/master/${run.files}`;
  return (
    <div className="sub-head" id="v341-regression">
      <h3>Every bench on the v3.4.1 release bitstream</h3>
      <p>{run.date} · RTL at <code>{run.revision}</code> · At 25 MHz, all <strong>{run.library_matches} library programs</strong> matched the model and
        met their certified timing bounds. Across {run.total} bundles including fixtures, {run.direct} matched the
        digest on the board, {run.replay} matched by replay, and {run.fault_lead} Ethernet fixture passed the fault
        and timing-lead checks.</p>
      <p>The same session then ran every other bench, one after another, each passing: both refusal controls,
        learning a remote from the chip's own capture, the puzzle chip, admission by certificate over the real host
        link, the held-out round, OLED Pong, DOOM, probing a device and the chip's own I²C emulator, measured I²C with
        the hand-written controller and with the one compiled from the I²C contract, the connector replay of the
        timeout boundary, SWD, live reload of one package while another runs, SPI targets on the wire, USB at low and
        full speed, and Ethernet with ping and UDP echo. Where the bench's own circuit or harness failed first, the
        record gives the failure, its cause and the fix.</p>
      <p><a href={`${record}/RUNLOG.md`}>Bench record</a> · <a href={`${record}/proof.json`}>Checked telemetry</a> ·{" "}
        <a href={`${REPO}/blob/master/fpga/results/2026-12-18-v341-regression/RUNLOG.md`}>18 December release regression</a> ·{" "}
        <a href={`${REPO}/blob/master/fpga/results/2026-12-13-v341-regression/RUNLOG.md`}>13 December</a></p>
    </div>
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
                <td className="mono">{f.leads.map(([c, l, k]) => (l === null ? `ctx ${c}: — (cert ${k})` : `ctx ${c}: ${l} ${l >= k ? "≥" : "<"} ${k}`)).join(" · ")}</td>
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
