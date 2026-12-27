import { useRef, useState } from "react";
import { reduced } from "../lib/util";

// 5 columns x 4 rows; every wire runs in the channels between blocks
const BW = 160, BH = 60, C = [10, 220, 430, 640, 850], R = [20, 165, 310, 455];
const KIND: Record<string, [string, string]> = {
  host: ["--m2", "host side"], mem: ["--m1", "memory"], time: ["--brass", "time and core"], io: ["--m4", "pins and inputs"],
};
type Block = { c: number; r: number; k: string; t: string; s: string; d: string; f: [string, string][] };
const B: Record<string, Block> = {
  host: { c: 0, r: 1, k: "host", t: "Host link", s: "SPI, 4 wires",
    d: "The host talks to the chip over SPI mode 0 on four pins. The link is oversampled in the core clock, so the whole chip has one clock domain.",
    f: [["Commands", "load and verify memories, configure, start, stop, swap the copies of a pair, mailboxes, debug reads"], ["Clock", "SCK up to f_clk / 8"], ["Also", "an interrupt line and a running flag"]] },
  hi: { c: 1, r: 1, k: "host", t: "Host interface", s: "commands, mailboxes",
    d: "Decodes commands and gives each context two 32-bit mailbox entries in each direction, so firmware and host exchange data while the chip runs. Every debug register, the telemetry and the digest are read here.",
    f: [["Mailboxes", "2 words each way, per context"], ["Debug reads", "registers, telemetry, faults, digest"]] },
  imem: { c: 2, r: 0, k: "mem", t: "Program memory", s: "SRAM 1024 × 32",
    d: "One IHP single-port SRAM holds four pages of 256 words. A context fetches from its configured page and can span its disabled partner's page. A retry can use the held instruction word instead of reading SRAM.",
    f: [["Macro", "RM_IHPSG13_1P_1024x32_c2_bm_bist"], ["Written", "by the host while stopped, or in a free slot during a run"]] },
  core: { c: 2, r: 1, k: "time", t: "Barrel core", s: "4 fixed slots",
    d: "Four contexts share a fixed-slot pipeline, and cycle t belongs to context t mod 4. An instruction fetched in cycle t reaches the commit stage in cycle t + 3. No context can shift another's instructions.",
    f: [["Per context", "6 registers, shift register, input history, loop counter, timer, PC, link, flags"], ["Slots", "one every 4 ticks, or every 2 for a context whose partner is off"], ["Understudy", "contexts 0 and 1, or 2 and 3, can run one program a tick apart; when one ends, the other drives"]] },
  tape: { c: 2, r: 2, k: "mem", t: "Tape", s: "SRAM 256 × 32",
    d: "Firmware, the line unit, the capture drain and the host share one tape port. During a run, the host reads when the chip leaves the port free, so it can stream captured records as long as it keeps up.",
    f: [["Firmware access", "LDT / STT"], ["Host writes", "while stopped"]] },
  time: { c: 3, r: 0, k: "time", t: "Tick counter", s: "32-bit run counter",
    d: "The counter starts at zero for each run and stops on STOP. At 25 MHz it wraps after about 171.8 s.",
    f: [["Resolution", "40 ns at 25 MHz"], ["Admission horizon", "strictly less than 2³¹ ticks ahead"]] },
  fifo: { c: 3, r: 1, k: "time", t: "Event queues", s: "4 entries per context",
    d: "DRIVE, SAMPLE and LINE carry absolute deadlines. SEND queues a LINE event. The head retires on the edge ending its deadline cycle, unless a stop or fault cancels it.",
    f: [["Refusals", "MASK, OWNER, PAST, ORDER"], ["Proved", "no head is ever past its deadline"]] },
  tel: { c: 4, r: 0, k: "time", t: "Telemetry", s: "lead, depth, digest",
    d: "Each context records the minimum lead of admitted events and its maximum queue depth. The 32-bit digest folds commit records, general-purpose register writes and sampled pin output changes.",
    f: [["Compare with", "the timing certificate and the simulator digest"], ["Read by", "the host over SPI"]] },
  pins: { c: 4, r: 1, k: "io", t: "Pin banks", s: "A 8 pins, B 5 split",
    d: "A context selects one bank. For a pair with an understudy, a multiplexer takes the pins from whichever copy drives. Bank A has eight bidirectional pins with per-pin push-pull or open-drain operation. Bank B has five separate input/output pairs. Bank B logical pins 5 to 7 read as zero.",
    f: [["Signals", "up to 18: 8 bidirectional, 5 out and 5 in"], ["Open drain", "can never drive high, by construction"]] },
  sync: { c: 4, r: 2, k: "io", t: "Input side", s: "sync, sampling",
    d: "The core normally sees the rising-edge input samples two cycles later. The line unit’s cell decoder can also use the half-tick samples. SAMPLE shifts an input bit into a context register at an exact tick.",
    f: [["Delay", "2 ticks, the same for every pin"]] },
  line: { c: 3, r: 2, k: "time", t: "Line unit", s: "NRZI, stuffing, CRC",
    d: "One context, or a pair with an understudy, owns the line unit for a run. It sends and receives packets with configured coding, stuffing and CRC. A queued LINE event can start transmission. On receive, the unit writes data to the tape and records the packet’s end tick for reply scheduling.",
    f: [["Instructions", "SEND queues a packet, LINE manages the unit, GETL reads its status"], ["Configuration", "three tape words, or five for symbol coding, longer packets and CRCs wider than 16 bits"], ["Examples", "USB, CAN and 10BASE-T Ethernet"]] },
  cap: { c: 2, r: 3, k: "io", t: "Capture unit", s: "timestamped edges",
    d: "Watches selected inputs in one bank and records sampled changes to the tape. If the staging queue overflows, the unit stops generating records and reports the tick of the first lost record.",
    f: [["Record", "8 level bits and a 24-bit tick"], ["Firmware fetches", "none needed while capturing"]] },
  mon: { c: 4, r: 3, k: "io", t: "Bus monitor", s: "4 timing rules",
    d: "Checks the timing of sampled edges on either bank, including pins Escapement drives. Each rule checks the interval between two selected edges, with optional minimum and maximum bounds. The monitor counts violations and records the first one.",
    f: [["Instructions", "MON writes a rule or clears results. GETM reads the counts and record."], ["Intervals", "up to 65,535 ticks"]] },
};
// [from, to, points, label, label x, label y, both ways]
const W: [string, string, number[][], string, number, number, boolean?][] = [
  ["host", "hi", [[170, 195], [220, 195]], "SPI", 195, 186, true],
  ["hi", "imem", [[380, 180], [405, 180], [405, 50], [430, 50]], "load", 411, 116],
  ["hi", "core", [[380, 195], [430, 195]], "", 0, 0, true],
  ["hi", "tape", [[380, 210], [405, 210], [405, 340], [430, 340]], "", 0, 0, true],
  ["imem", "core", [[510, 80], [510, 165]], "fetch", 516, 126],
  ["core", "fifo", [[590, 190], [640, 190]], "push", 615, 182],
  ["time", "fifo", [[720, 80], [720, 165]], "now", 726, 126],
  ["fifo", "tel", [[800, 180], [825, 180], [825, 50], [850, 50]], "lead", 831, 116],
  ["fifo", "pins", [[800, 205], [850, 205]], "drive", 825, 222],
  ["pins", "sync", [[930, 225], [930, 310]], "pads", 936, 270],
  ["sync", "cap", [[850, 360], [825, 360], [825, 485], [590, 485]], "edges", 760, 501],
  ["sync", "mon", [[930, 370], [930, 455]], "pin edges", 936, 416],
  ["cap", "tape", [[510, 455], [510, 370]], "records", 516, 416],
  ["fifo", "line", [[720, 225], [720, 310]], "start", 726, 270],
  ["core", "line", [[575, 225], [575, 285], [680, 285], [680, 310]], "LINE / GETL", 586, 301, true],
  ["line", "tape", [[640, 345], [590, 345]], "packets", 615, 337, true],
  ["sync", "line", [[850, 345], [800, 345]], "line in", 825, 338],
  ["line", "pins", [[775, 310], [775, 279], [880, 279], [880, 225]], "TX drive", 834, 295],
  ["core", "tape", [[510, 225], [510, 310]], "LDT / STT", 516, 270, true],
  // the hop at x 720 jumps the queue's "start" wire to the line unit
  ["sync", "core", [[850, 325], [825, 325], [825, 255], [727, 255], [727, 247], [713, 247], [713, 255],
    [615, 255], [615, 215], [590, 215]], "inputs", 664, 249],
];
const MID = new Set(["SPI", "push", "drive", "edges", "inputs", "packets", "line in"]);

// each block's neighbours, read off the wires: [block, "in" | "out" | "both", wire label]
const NB: Record<string, [string, string, string][]> = {};
W.forEach(([a, z, , lab, , , both]) => {
  (NB[a] ||= []).push([z, both ? "both" : "out", lab]);
  (NB[z] ||= []).push([a, both ? "both" : "in", lab]);
});
const ARROW: Record<string, string> = { in: "←", out: "→", both: "↔" };

export default function Arch() {
  const [sel, setSel] = useState("fifo");
  const b = B[sel];
  const svgBox = useRef<HTMLDivElement>(null);
  // pick a block from the detail panel; on a narrow screen, bring it into the cropped diagram
  const go = (k: string) => {
    setSel(k);
    const el = svgBox.current;
    const block = el?.querySelector<SVGGElement>(`[data-block="${k}"]`);
    if (!el || !block) return;
    block.focus({ preventScroll: true });
    if (el.scrollWidth > el.clientWidth) {
      const rect = block.getBoundingClientRect();
      const cx = rect.left + rect.width / 2 - el.getBoundingClientRect().left + el.scrollLeft;
      el.scrollTo({ left: cx - el.clientWidth / 2, behavior: reduced() ? "instant" : "smooth" });
    }
  };
  return (
    <div className="arch">
      <div className="arch-svg panel" ref={svgBox}>
        <svg viewBox="0 0 1020 530" role="group" aria-label="Block diagram">
          <defs>
            <marker id="ah" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path className="ahead" d="M0,0 L8,4 L0,8 z" />
            </marker>
          </defs>
          {W.map(([a, z, pts, lab, lx, ly, both], i) => {
            const hot = a === sel || z === sel;
            return (
              <g key={i}>
                <polyline points={pts.map((q) => q.join(",")).join(" ")} className={"wire" + (hot ? (both ? " hot both" : " hot") : "")}
                  markerEnd="url(#ah)" markerStart={both ? "url(#ah)" : undefined} />
                {lab && (
                  <text x={lx} y={ly} className={"wlab" + (hot ? " hot" : "")} textAnchor={MID.has(lab) ? "middle" : undefined}>
                    {lab}
                  </text>
                )}
              </g>
            );
          })}
          {Object.entries(B).map(([k, v]) => {
            const x = C[v.c], y = R[v.r];
            return (
              <g key={k} data-block={k} className="blk" tabIndex={0} role="button" aria-pressed={k === sel} aria-label={v.t}
                onClick={() => setSel(k)}
                onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setSel(k); } }}>
                <rect x={x} y={y} width={BW} height={BH} rx={8} className="box" />
                <circle cx={x + BW - 14} cy={y + 14} r={4} style={{ fill: `var(${KIND[v.k][0]})` }} />
                <text x={x + 14} y={y + 26}>{v.t}</text>
                <text x={x + 14} y={y + 45} className="sub">{v.s}</text>
              </g>
            );
          })}
        </svg>
        <div className="arch-key">
          {Object.values(KIND).map(([v, n]) => (
            <span key={n}><i style={{ background: `var(${v})` }} />{n}</span>
          ))}
        </div>
      </div>
      {/* every block's page sits in the same grid cell, so the panel keeps the height of the
          tallest and the page below never moves when the selection changes */}
      <div className="arch-detail panel">
        <span className="visually-hidden" aria-live="polite">{b.t}</span>
        {Object.entries(B).map(([k, v]) => (
          <div key={k} className={"arch-page" + (k === sel ? " on" : "")} aria-hidden={k !== sel}>
            <h3>{v.t}</h3>
            <div className="prose"><p>{v.d}</p></div>
            <dl>
              {v.f.map(([a, x]) => (
                <div key={a} style={{ display: "contents" }}>
                  <dt>{a}</dt>
                  <dd>{x}</dd>
                </div>
              ))}
            </dl>
            <div className="arch-nb">
              <span className="dim">Connects to</span>
              {(NB[k] || []).map(([n, dir, lab], i) => (
                <button key={i} type="button" className="chip" tabIndex={k === sel ? 0 : -1} onClick={() => go(n)}
                  title={lab ? lab + " (" + ARROW[dir] + ")" : undefined}>
                  {ARROW[dir]} {B[n].t}{lab && <span className="dim"> {lab}</span>}
                </button>
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
