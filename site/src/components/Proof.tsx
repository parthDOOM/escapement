import { useLayoutEffect, useRef, useState } from "react";
import Pagination from "./Pagination";

const P: [string, string, string, string, string][] = [
  ["P2", "Never late", "No event queue head is ever past its deadline, in any reachable state, including the 32-bit counter wrap.", "unbounded, assume-guarantee", "time"],
  ["P6", "Admitted means ahead", "Every admitted event is strictly after its commit tick and after the last event already queued.", "unbounded, PDR", "time"],
  ["B1–B9 · D1–D3", "Early values are exact", "The deadline tests, the decoded instruction, its operands and each queue's next head, computed a cycle before the commit that uses them, equal the same values on that commit's own state.", "unbounded, k-induction", "time"],
  ["ISA", "Every instruction does what the spec says", "Each of the 55 instructions, at every commit, against a restatement of the specification written from it alone: every register, flag, PC, queue entry and telemetry field it may change, and what it hands the unit it uses. It found the specification wrong about one flag.", "unbounded, k-induction", "instructions"],
  ["F", "The word executed is the program's", "The word that commits is the program store's word at the committing context's own page and PC, as it was fetched, and the word there now unless a live reload rewrote that page.", "unbounded, k-induction", "instructions"],
  ["P7", "Fixed slots", "A commit always belongs to the context that owns that slot, so no context can steal another's time.", "unbounded, PDR", "time"],
  ["P1", "Open drain stays open", "An open-drain pin is never driven high, whatever the firmware does.", "unbounded, PDR", "pins"],
  ["P3 · P5", "Pins stay owned", "A pin no context owns is never driven, and a faulted context drives none of its pins, in either bank.", "unbounded, PDR", "pins"],
  ["P4 · H1–H4", "Queues stay sane", "Queue occupancy stays in bounds; queued deadlines are ahead of now and strictly increasing.", "unbounded, PDR and k-induction", "time"],
  ["C1–C3", "Capture stays in bounds", "The capture unit never writes outside its region, never stages more than two records, and records only during a run.", "unbounded, PDR", "memory"],
  ["C4", "Streaming never overwrites", "While the host streams a capture, the capture unit never writes over a record the host has not yet acknowledged.", "unbounded, PDR", "memory"],
  ["L1", "The line unit stays in its lane", "The line unit claims only pins its owner owns, and is idle and unconfigured while the chip is stopped or once its owner has faulted.", "unbounded, PDR", "pins"],
  ["T1–T9", "The line unit does what the spec says", "Against models written from the specification alone: every transmit boundary falls on its tick with exactly the levels the specification gives; a receive starts, samples and decodes each bit where it says, then destuffs, hunts for sync, stores the bits, writes the tape, keeps the CRC and ends as it says; and its CONFIG and CRC jobs read, fault, claim pins and compute as it says. These models found three RTL bugs, all fixed.", "unbounded, k-induction", "pins"],
  ["L2", "Early pin writes are exact", "The line unit's pin writes and transmit bit, decided a cycle before each boundary, equal what it would compute at the boundary itself.", "unbounded, k-induction", "pins"],
  ["G1–G3", "Clock gates are safe", "A gated register bank equals an enable flip-flop at every instant, and its clock never glitches.", "unbounded, k-induction", "power"],
  ["G4–G5", "Latches hold what was written", "Each latch register bank equals a flip-flop with an enable at every instant, because its input is always the value registered at the write edge.", "unbounded, k-induction and PDR", "power"],
  ["Y1–Y9", "The tape port loses nothing", "Every user of the one tape port, a load or store, the line unit, the capture unit and the host, reads the word last written; no write is lost or reordered; a user denied the port waits exactly as the specification says; and the memory macro returns the word last written.", "unbounded, k-induction and PDR; the macro bounded", "memory"],
  ["DG1–DG3", "The digest is the spec's", "In every cycle after a start, the execution digest equals a model of its specification: it folds exactly the active edges, with every field the specification lists, and the host reads that value.", "unbounded, k-induction", "silicon"],
  ["S1", "Configuration is frozen", "Enabled contexts, entry points, pin ownership and pin banks never change while the chip runs.", "unbounded, on the host interface", "pins"],
  ["C6", "Live reload is clean", "A program word the host writes during a run reaches the store intact and never meets a running context's fetch, and a free slot comes within four cycles.", "unbounded, induction and PDR", "memory"],
  ["NI", "Contexts cannot disturb each other", "Two chips that differ in every command and program word aimed at the other contexts give context j the same commits, state and pins, for a context that does not use the capture unit and is the only one that can claim the line unit or the monitor if it uses them.","unbounded, k-induction with an invariant", "time"],
  ["M1–M7", "The monitor keeps true counts", "The bus monitor's counts never wrap and move by at most one, a rule write that keeps the rules changes none, its first-violation record holds until a start or a clear, and its latch banks hold what was written.", "unbounded, k-induction", "pins"],
  ["M8–M15", "The monitor does what the spec says", "In every cycle the bus monitor equals a model of its specification written from it alone: the edges, the early and late rules, the counts, the record with its tick and interval, and what GETM reads; and the core evaluates it at every edge of a run but the stop edge.", "unbounded, k-induction", "pins"],
  ["X1–X10", "The host link does what the protocol says", "The host interface equals a model of the host protocol, written from the protocol document alone, at every point the chip or the host observes: MISO wherever the host may sample it, every strobe, every mailbox, tape and program write, and the configuration.", "unbounded, k-induction", "pins"],
  ["TW", "Tripwires never fire", "Twelve proved properties are also built into the chip as sticky flags; the bank of flags stays zero in every reachable state.", "unbounded, k-induction", "silicon"],
  ["≡", "Netlist equals RTL", "The routed netlist is sequentially equivalent to the RTL for every input sequence after reset.", "ABC dprove in two steps, about 6 minutes", "silicon"],
  ["≡ GDS", "The layout reads back as the netlist", "The submitted GDS, read back with every cell known by its shapes rather than its name, matches the sign-off netlist cell for cell and net for net, and is itself proved equal to the RTL; a deleted via and a drawn short are each caught.", "KLayout extraction, then ABC dprove", "silicon"],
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
  ["Proof tasks: unbounded core proofs, other proofs and covers, bounded from reset to depth 20", "146", "pass; 170 planted bugs each make their proof fail"],
  ["Instructions against the specification, at every commit and in every reachable state", "55", "proved; 253 covers reached, 76 planted bugs caught, one specification error found"],
  ["Random programs against the model, behavioural and standard-cell builds", "191 each", "19,850 commits each, 0 mismatches"],
  ["Firmware cases with independent bus models, RTL against the model", "85", "0 mismatches"],
  ["Line unit against its model, every output every cycle", "3.8 million edges", "0 mismatches"],
  ["Planted RTL faults (mutants) across every module, standard-cell models", "1,027", "935 caught, 33 proved equivalent, 59 excluded, 0 surviving"],
  ["Timing certificates against measured leads (84 cases, 84 contexts with a bound; version 3.3)", "84", "64 exact, 0 below"],
  ["Planted firmware timing bugs: escert must refute every one that can fault, and what it certifies is attacked on the simulator", "840", "203 refuted, 26 not proven, 611 certified, 0 certified that fault"],
  ["Software tests: assembler, simulator, certificates, models, bring-up, firmware at 33 to 50 MHz", "2,053", "pass"],
  ["Outside judges: decoders by others (sigrok, IRMP, Wireshark, rtl_433, rc-switch)", "79 of 91 programs in v3.4", "all 79 agree. Every control fails."],
  ["The puzzle chip (firmware 91): its reference model proved equal to the netlist recovered from the puzzle's layout, and the emulation judged by that netlist and by the puzzle's own waveform", "4 proofs, 5 controls", "equivalent; every control fails, on the laptop and in CI"],
  ["Firmware cases with every pin up to three ticks slower each way (pads and board; version 3.3)", "84", "pass"],
  ["Chip tests on the final gate-level netlist", "12", "pass"],
  ["Firmware through the pins on the final netlist; SDF-annotated chip tests at three corners", "9 · 12 × 3", "pass"],
  ["Netlist against RTL, sequential equivalence (two steps)", "337 bits", "proved"],
];
const CHECKS_PER_PAGE = 8;

export function ProofTable() {
  const [page, setPage] = useState(0);
  const first = page * CHECKS_PER_PAGE;
  return (
    <div>
      <Pagination page={page} pageSize={CHECKS_PER_PAGE} total={CHECKS.length} label="Verification check"
        items={["check", "checks"]} controls="proof-check-table" onPageChange={setPage} />
      <div className="table-box panel">
        <table id="proof-check-table" aria-label="Verification checks">
          <thead><tr><th>Check</th><th className="num">Size</th><th>Result</th></tr></thead>
          <tbody>
            {CHECKS.slice(first, first + CHECKS_PER_PAGE).map(([check, size, result]) => (
              <tr key={check}><td>{check}</td><td className="num">{size}</td><td>{result}</td></tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
