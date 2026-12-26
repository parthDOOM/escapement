import { useLayoutEffect, useRef, useState } from "react";
import Pagination from "./Pagination";
import TableBox from "./TableBox";

const P: [string, string, string, string, string][] = [
  ["P2", "Never late", "No event queue head is ever past its deadline, in any reachable state, including the 32-bit counter wrap.", "unbounded, assume-guarantee", "time"],
  ["P6", "Admitted means ahead", "Every admitted event's deadline is ahead of its commit tick and the last event remaining after retirement, on the wrapping 32-bit counter.", "unbounded, PDR", "time"],
  ["B1–B9, D1–D3", "Early values are exact", "The deadline tests, the decoded instruction, its operands and each queue's next head, computed a cycle before the commit that uses them, equal the same values on that commit's own state.", "unbounded, k-induction", "time"],
  ["ISA", "Every instruction does what the spec says", "Each of the 53 instructions, at every commit, against a restatement of the specification written from it alone: every register, flag, PC, queue entry and telemetry field it may change, and what it hands the unit it uses. It found the specification wrong about one flag.", "unbounded, k-induction", "instructions"],
  ["F", "The word executed is the program's", "A committing instruction matches the store word at its fetch PC and selected page, including the partner's page in span mode. It matches the current word if the page has had no live write since fetch.", "unbounded, k-induction", "instructions"],
  ["P7", "Fixed slots", "A commit always belongs to the context that owns that slot, so no context can steal another's time.", "unbounded, PDR", "time"],
  ["P1", "Open drain stays open", "An open-drain pin is never driven high, whatever the firmware does.", "unbounded, PDR", "pins"],
  ["P3, P5", "Pins stay owned", "A pin no context owns is never driven, and a faulted context drives none of its pins, in either bank.", "unbounded, PDR", "pins"],
  ["P4, H1–H4", "Queue bounds", "Queue occupancy stays in bounds. Deadlines are at or after the current tick and strictly increase from head to tail.", "unbounded, PDR and k-induction", "time"],
  ["C1–C3", "Capture stays in bounds", "The capture unit never writes outside its region, never stages more than two records, and records only during a run.", "unbounded, PDR", "memory"],
  ["C4", "Streaming never overwrites", "While the host streams a capture, the capture unit never writes over a record the host has not yet acknowledged.", "unbounded, PDR", "memory"],
  ["L1", "The line unit stays in its lane", "The line unit claims only pins its owner owns, and is idle and unconfigured while the chip is stopped or once its owner has faulted.", "unbounded, PDR", "pins"],
  ["T1–T9", "The line unit does what the spec says", "Against models written from the specification alone: every transmit boundary falls on its tick with exactly the levels the specification gives; a receive starts, samples and decodes each bit where it says, then destuffs, hunts for sync, stores the bits, writes the tape, keeps the CRC and ends as it says; and its CONFIG and CRC jobs read, fault, claim pins and compute as it says. These models found three RTL bugs, all fixed.", "unbounded, k-induction", "pins"],
  ["L2", "Early pin writes are exact", "The line unit's pin writes and transmit bit, decided a cycle before each boundary, equal what it would compute at the boundary itself.", "unbounded, k-induction with the core", "pins"],
  ["G1–G3", "Clock gates are safe", "A gated register bank equals a flip-flop with an enable. The gated clock stays low while the source clock is low and rises only on a source-clock edge.", "unbounded, k-induction", "power"],
  ["G4–G5", "Latches hold what was written", "Each latch register bank equals a flip-flop with an enable at every instant, because its input is always the value registered at the write edge.", "unbounded, k-induction and PDR", "power"],
  ["Y1–Y9", "The tape port preserves accesses", "The core, line unit, capture drain and host share one tape port. The proof checks that reads return the last written word, writes keep their order, and each user waits as specified. The macro is checked against the vendor’s model to depth 10.", "k-induction and PDR, bounded check for the macro", "memory"],
  ["DG1–DG3", "The digest is the spec's", "In every cycle after a start, the execution digest equals a model of its specification: it folds exactly the active edges, with every field the specification lists, and the host reads that value.", "unbounded, k-induction", "silicon"],
  ["S1", "Configuration is fixed during a run", "Enabled contexts, entry points, pin ownership, open-drain pins and pin banks stay fixed during a run.", "unbounded, PDR on the host interface", "pins"],
  ["C6", "Live reload is clean", "The grant preserves the pending word and address and writes in a free fetch slot. The four-cycle bound requires an owner to stay out of RUNNING while the run continues without a restart.", "unbounded, induction and PDR", "memory"],
  ["NI", "Context isolation under the reload rules", "A context has identical commits, state and pins in two copies with the same inputs and tape read data, even when other contexts receive different commands or code. The observed context leaves capture unused and has exclusive access to any line unit or monitor it uses.", "unbounded, k-induction with an invariant", "time"],
  ["M1–M7", "The monitor keeps true counts", "The bus monitor's counts never wrap and move by at most one, a rule write that keeps the rules changes none, its first-violation record holds until a start or a clear, and its latch banks hold what was written.", "unbounded, k-induction", "pins"],
  ["M8–M15", "The monitor does what the spec says", "In every cycle the bus monitor equals a model of its specification written from it alone: the edges, the early and late rules, the counts, the record with its tick and interval, and what GETM reads; and the core evaluates it at every edge of a run but the stop edge.", "unbounded, k-induction", "pins"],
  ["X1–X10", "The host link does what the protocol says", "With the specified SPI timing, the host interface matches a reference model at the MISO sample points, and on every host strobe, mailbox, tape and program write, and configuration field.", "unbounded, k-induction", "pins"],
  ["TW", "Tripwires never fire", "Twelve proved properties are also built into the chip as sticky flags; the bank of flags stays zero in every reachable state.", "unbounded, k-induction", "silicon"],
  ["≡", "Netlist equals RTL", "The routed netlist is sequentially equivalent to the RTL for every input sequence after reset.", "ABC dprove in two steps, about 6 minutes", "silicon"],
  ["≡ GDS", "The layout reads back as the netlist", "The sign-off GDS is read back by cell geometry and compared with the routed netlist. The extracted netlist is proved equivalent to the RTL. The comparison includes a missing-via control and two short-circuit controls.", "KLayout extraction, then ABC dprove", "silicon"],
];
const KINDS = ["all", "time", "instructions", "pins", "memory", "power", "silicon"];

export default function Proof() {
  const [k, setK] = useState("all");
  const [first, setFirst] = useState(0);
  const [columns, setColumns] = useState(1);
  const grid = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const el = grid.current;
    if (!el) return;
    // Read the rendered grid tracks so the page size follows the available width.
    const measure = () => setColumns(getComputedStyle(el).gridTemplateColumns.split(" ").length);
    const observer = new ResizeObserver(measure);
    measure();
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  const proofs = P.filter((p) => k === "all" || p[4] === k);
  const pageSize = columns * 2;
  const page = Math.floor(first / pageSize);
  const start = page * pageSize;
  return (
    <>
      <div className="tabs small-tabs" role="group" aria-label="Filter properties">
        {KINDS.map((x) => (
          <button key={x} type="button" className="tab" aria-pressed={k === x} onClick={() => {
            setK(x);
            setFirst(0);
          }}>{x}</button>
        ))}
      </div>
      <Pagination page={page} pageSize={pageSize} total={proofs.length} label="Proof property"
        items={["property", "properties"]} controls="proof-properties" onPageChange={(next) => setFirst(next * pageSize)} />
      <div className="cards" id="proof-properties" ref={grid}>
        {proofs.slice(start, start + pageSize).map(([id, t, d, how]) => (
          <div className="card" key={id}>
            <b>{id}</b>
            <h3>{t}</h3>
            <p>{d}</p>
            <span className="how">{how}</span>
          </div>
        ))}
      </div>
    </>
  );
}

const CHECKS = [
  ["Formal proof, cover and bounded-check tasks", "162", "Passed. One timed out in CI and proves on the laptop with two lemmas. All 207 planted bugs made their proof fail: 123 with a counterexample, 84 in the induction step."],
  ["Instructions against the specification, at every commit and in every reachable state", "53", "Proved under the documented RTL assumptions."],
  ["Lockstep cases against the model, behavioural and standard-cell builds", "200 random, 100 corner, 85 firmware", "0 mismatches in either build, and none in round 2's 96 cases on the behavioural build"],
  ["Programs in the firmware library with timing certificates", "107", "107 CHECKED"],
  ["Planted RTL faults (mutants) across every module, standard-cell models", "1,045", "948 caught, 35 proved equivalent, 62 excluded with written reasons"],
  ["Timing certificates against the leads measured on the RTL, 85 firmware cases", "86 bounds", "69 exact, 0 below"],
  ["The same for held-out round 2, 96 cases", "105 bounds", "99 exact, 0 below"],
  ["Planted firmware timing bugs", "1,024", "234 refuted, 35 unproved, 755 certified. No certified mutant faulted in the checks."],
  ["Software tests: assembler, simulator, certificates, models, bring-up and firmware", "3,117", "Passed, with 7 skipped"],
  ["Outside judges on the programs outside round 2: decoders by others (sigrok, IRMP, Wireshark, rtl_433, rc-switch)", "79 of 91 programs", "82 checks agree and reject their corrupted recordings."],
  ["The puzzle chip: its reference model proved equal to the netlist recovered from the puzzle's layout, and the emulation judged by that netlist and by the puzzle's own waveform", "4 proofs, 5 controls", "equivalent; every control fails, on the laptop and in CI"],
  ["Firmware cases with every pin up to three ticks slower each way (pads and board)", "85", "Passed"],
  ["Generated contract images through the netlist's pins, without delays and with SDF at three corners", "6,456 runs", "Passed on v3.4.1. The directed cases passed again on v3.4.2's netlist; nothing it changed affects these images."],
  ["Bus models and receivers against recordings of real devices made by others (sigrok-dumps)", "21 sets", "Agree"],
  ["Chip tests on the final gate-level netlist", "12", "pass"],
  ["Firmware through the pins and SDF chip tests at three corners", "9, and 12 × 3", "Passed. The simulator left out four output-wire delays of 1 to 3 ps at each corner."],
  ["Netlist against RTL, sequential equivalence", "337 bits", "Proved with shared SRAM read data."],
];
const CHECKS_PER_PAGE = 8;

export function ProofTable() {
  const [page, setPage] = useState(0);
  const first = page * CHECKS_PER_PAGE;
  return (
    <div>
      <h3 className="over-table">v3.4.2 verification results</h3>
      <Pagination page={page} pageSize={CHECKS_PER_PAGE} total={CHECKS.length} label="Verification check"
        items={["check", "checks"]} controls="proof-check-table" onPageChange={setPage} />
      <TableBox label="What each proof covers">
        <table id="proof-check-table" aria-label="Verification checks">
          <thead><tr><th>Check</th><th className="num">Size</th><th>Result</th></tr></thead>
          <tbody>
            {CHECKS.slice(first, first + CHECKS_PER_PAGE).map(([check, size, result]) => (
              <tr key={check}><td>{check}</td><td className="num">{size}</td><td>{result}</td></tr>
            ))}
          </tbody>
        </table>
      </TableBox>
    </div>
  );
}
