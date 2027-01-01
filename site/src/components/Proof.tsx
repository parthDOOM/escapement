import { useLayoutEffect, useRef, useState } from "react";
import Pagination from "./Pagination";
import TableBox from "./TableBox";

const P: [string, string, string, string, string][] = [
  ["P2", "Never late", "No queue head is ever past its deadline, in any reachable state, including the wrap of the 32-bit counter.", "unbounded, k-induction on one context, with P6 and P8 proved on the core", "time"],
  ["P6", "Admitted means ahead", "An admitted event is ahead of the tick it was admitted on and of the event at the queue's tail.", "unbounded, PDR", "time"],
  ["R1", "A due event reaches its pins", "When a DRIVE retires, its pins take its values and enables at that edge, unless the line unit claims the pin or its context ends there.", "unbounded, k-induction", "time"],
  ["UN", "A copy of one tick ago", "Until one of a pair ends, the understudy is the lead copy of one tick before, register by register, and the pins are the same whichever drives, with a swap allowed at any edge.", "unbounded, k-induction", "takeover"],
  ["UE", "The end does not reach the understudy", "Nothing done to the lead copy, by its program, a stop, a restart or a fault, changes the understudy's state, commits or pin values.", "unbounded, k-induction on two chips side by side", "takeover"],
  ["UR", "Nor does the other end", "Nothing done to the understudy, by its program, a stop, a restart or a fault, changes the lead copy's state, commits or pin values, as long as it loads the same words from the tape.", "unbounded, k-induction on two chips side by side", "takeover"],
  ["US", "No store lost but one", "In step, every store of a pair is written, whichever copy ends and when, unless the understudy drives and ends on the tick of its own store. A run from reset to that one case is found.", "unbounded, k-induction; the case by a bounded search", "takeover"],
  ["Y10", "One driver, one tape", "A pair's tape store is written exactly when its context drives after that edge.", "unbounded, k-induction", "takeover"],
  ["Y11", "A swap waits for quiet", "A swap changes the driver only at the end of a whole window in which neither copy acted, and at most two windows after the pair last acted.", "unbounded, k-induction", "takeover"],
  ["PN1–PN8", "Pins, owners and drivers", "The pin registers, ownership, synchronisers and the choice of driver, after every combination of stops, faults, restarts and swaps, equal a model of the specification.", "unbounded, k-induction", "takeover"],
  ["ISA", "Every instruction does what the spec says", "Each of the 53 instructions, at every commit, against a restatement of the specification written from it alone: every register, flag, address, queue entry and telemetry field it may change, and what it hands to the unit it uses.", "unbounded, k-induction", "instructions"],
  ["F", "The word executed is the program's", "A committing instruction is the word in the program store at the context's page and address, also while the host is writing other words.", "unbounded, k-induction", "instructions"],
  ["B0–B9, D1–D3", "Early values are exact", "The deadline tests, the decoded instruction, its operands and each queue's next head are computed a cycle early, and equal their definitions in the cycle that uses them.", "unbounded, k-induction", "time"],
  ["P7", "Fixed slots", "A commit belongs to the context whose slot it is, so no context can take another's time.", "unbounded, PDR", "time"],
  ["P4, H1, H2", "Queue bounds", "A queue holds at most four events. Their deadlines are ahead of now, within half the counter's range, and increase from head to tail.", "unbounded, PDR and k-induction", "time"],
  ["P1", "Open drain stays open", "An open-drain pin is never driven high, whatever the program does.", "unbounded, PDR", "pins"],
  ["P3, P5", "Pins stay owned", "A pin that no context owns is never driven, and a faulted context drives none of its pins.", "unbounded, PDR", "pins"],
  ["S5", "A restart starts clean", "A restarted context drives no pin, and leaves no line unit, monitor or capture behind.", "unbounded, PDR", "pins"],
  ["FF", "The first fault is kept", "The fault record holds the first fault and nothing else, also when two faults, or a fault and a stop, meet at one edge.", "unbounded, k-induction", "instructions"],
  ["NI", "Contexts cannot reach each other", "Two chips that differ only in the commands and program words aimed at other contexts give a context the same commits, state and pins. It may use the line unit or the monitor if no other context can claim it, but not the capture unit, nor tape words that another context changes.", "unbounded, k-induction on two chips side by side", "time"],
  ["C6", "A live reload is clean", "A program word written during a run arrives unchanged, in a store cycle no fetch uses, within four cycles of a slot falling free.", "unbounded, k-induction and PDR", "memory"],
  ["L1, L2", "The line unit stays in its lane", "It drives only pins its owner owns and is idle without an owner, and its registered outputs equal their definitions at each bit boundary.", "unbounded, PDR and k-induction", "line unit"],
  ["T1–T9", "The line unit does what the spec says", "Against models written from the specification: every boundary of a transmission and its levels, when a receive samples and what it reads, destuffing, sync, the words it stores, the CRC, and its CONFIG and CRC jobs.", "unbounded, k-induction", "line unit"],
  ["C1–C4", "Capture stays in bounds", "The capture unit writes only inside its region, stages at most two records, records only during a run, and never overwrites a record that the host has not acknowledged.", "unbounded, PDR", "memory"],
  ["C5, C7–C13", "A record says what happened", "What each record holds, when it is made and written, and how the region ends, wraps or overflows equal a model of the specification.", "unbounded, k-induction and PDR", "memory"],
  ["Y1–Y9", "The tape loses nothing", "Every read returns the last word written, no write is lost, the port has one user a cycle, and whoever is refused waits as specified. The memory macro around its vendor's model is checked to 10 cycles.", "unbounded, k-induction; bounded for the macro", "memory"],
  ["M1–M15", "The monitor does what the spec says", "Every edge, interval, violation, count and record of the bus monitor equals a model of the specification, and the core starts, stops and stamps it on the right ticks.", "unbounded, k-induction", "pins"],
  ["X1–X11", "The host link does what the protocol says", "Every bit the host may sample, and every start, stop, write, mailbox access, interrupt clear and swap, equal a model of the host protocol. A refused command does nothing more.", "unbounded, k-induction", "pins"],
  ["S1", "The configuration holds still", "Which contexts run, where they start, the pins they own and their banks do not change during a run.", "unbounded, PDR on the host interface", "pins"],
  ["CG, G1–G5", "Stopped clocks lose nothing", "Every clock-gated bank equals a copy clocked at every edge, or, for three banks that may go stale unread, equals it whenever something reads them. The gated clock has no short pulse, and a latch bank equals flip-flops with an enable.", "unbounded, k-induction and PDR", "power"],
  ["DG1–DG3", "The digest is the spec's", "The execution digest equals a model that sees only commits, tape loads and outputs, and is what the host reads.", "unbounded, k-induction", "silicon"],
  ["TW", "Tripwires never fire", "Twelve proved properties are also watched on the chip, one sticky bit for each. A proof shows that the register stays zero.", "unbounded, k-induction", "silicon"],
  ["≡", "The netlist is the RTL", "The routed netlist and the RTL give the same outputs, SRAM inputs and reset for every input sequence: 337 bits.", "ABC, by induction, after the line unit's recoded state machines are proved equal", "silicon"],
  ["≡ GDS", "The layout is the netlist", "The sign-off GDS is read back by the shapes of its cells and compared with the routed netlist, and what was read is proved equal to the RTL. A deleted via and two shorts are each caught.", "KLayout extraction, then ABC", "silicon"],
];
const KINDS = ["all", "time", "takeover", "instructions", "pins", "line unit", "memory", "power", "silicon"];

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
  ["Formal proof, cover and bounded-check tasks", "174", "All pass. 258 planted bugs each make their proof fail, 148 with a counterexample from reset and 110 in the induction step"],
  ["Instructions against the specification, at every commit", "53", "Proved for every program"],
  ["Lockstep with the simulator, on two builds of the RTL", "198 random, 100 aimed at corners, 182 library cases", "No difference on any commit or pin. The second round's 97 cases run on one build"],
  ["Netlist against RTL, sequential equivalence", "337 bits", "Proved"],
  ["GDS read back against the sign-off netlist", "138,034 cells, 42,365 nets", "All agree, and the netlist read back is proved equal to the RTL"],
  ["Planted RTL faults, on standard-cell models", "1,146", "1,059 caught, 26 proved equivalent, 61 excluded with an argument, 57 of those with a proof"],
  ["Chip tests through the pins", "12", "12 of 12 pass on the RTL, and 11 of 11 on the netlist, without delays and with extracted ones at three corners. The other one watches the memories’ enable pins inside the RTL"],
  ["Firmware tests through the pins", "9", "Pass on the RTL and the netlist"],
  ["Library programs with a timing certificate", "107", "All CHECKED"],
  ["Certified leads against leads measured on the RTL", "191", "168 equal to the tick, 23 above, 0 below"],
  ["Timing bugs planted in the library's programs", "1,023", "233 refuted, 33 not proved, 757 certified. None of the certified ones faulted"],
  ["Decoders by other people (sigrok, Wireshark, IRMP, rtl_433 and others) on the pins", "86 programs", "All 89 checks agree with the chip and reject a damaged recording"],
  ["Recordings of real devices, against programs and bus models", "21 entries", "Pass"],
  ["Cases with every pin three ticks slower each way", "182", "180 pass. The USB keyboard passes with two ticks, and an SSI encoder at the limit of its clock allows none"],
  ["Contract suites on the RTL, the netlist and at three corners", "1,614 runs", "All pass"],
  ["The puzzle chip's reference model against the netlist recovered from the puzzle", "4 proofs, 5 controls", "Equivalent, and every control fails"],
  ["Programs made from other people's Verilog against their originals, on the RTL", "102,000 steps, 2,744 alignments of the clocks", "All equal. Of 348 originals changed in one cell, 316 differ on the pins, as their netlists do"],
  ["Software tests: assembler, simulator, certificates, models, bench scripts", "3,480", "Pass"],
];
const CHECKS_PER_PAGE = 8;

export function ProofTable() {
  const [page, setPage] = useState(0);
  const first = page * CHECKS_PER_PAGE;
  return (
    <div>
      <h3 className="over-table">Version 4 verified</h3>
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
