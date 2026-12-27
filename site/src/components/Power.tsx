import { useEffect, useRef, useState } from "react";
import { css, fit, useResize, useThemeTick } from "../lib/util";

// 25 MHz workload estimates from three routed layouts: docs/15-POWER.md, and docs/history/POWER.md for v1.1.
const SERIES = [
  { version: "v1.1", color: "before", decimals: 2 },
  { version: "v3.4.2", color: "previous", decimals: 2 },
  { version: "v4.0", color: "after", decimals: 2 },
];
const ROWS: [string, number, number, number][] = [
  ["Sending a UART", 3.25, 2.19, 1.58],
  ["Capturing a UART", 2.86, 1.81, 1.24],
  ["Stopped", 2.33, 1.41, 0.85],
];
const MAX = 3.5;

export function Power() {
  return (
    <figure className="panel">
      <dl className="bars">
        {ROWS.map(([n, ...values]) => (
          <div key={n} className="bar-pair">
            <dt>{n}</dt>
            {SERIES.map(({ version, color, decimals }, i) => (
              <dd className="row" key={version}>
                <span>{version}</span>
                <div className="track" aria-hidden="true"><div className={`fill ${color}`} style={{ width: `${values[i] / MAX * 100}%` }} /></div>
                <span className="val">{values[i].toFixed(decimals)} mW</span>
              </dd>
            ))}
          </div>
        ))}
      </dl>
      <figcaption>25 MHz, typical corner, 1.2 V and 25 °C.</figcaption>
    </figure>
  );
}

// Layout milestones, from asic/reports/area.csv.
const VERSIONS = [
  { v: "v1.0", date: "11 Oct", cells: 28749, util: 55.6,
    what: "The first full chip: host link, four-context core, program memory." },
  { v: "v1.1", date: "15 Oct", cells: 23978, util: 55.2,
    what: "Adds the tape SRAM, capture and replay, and still ends 4,771 cells below v1.0: clock gating and a split hold margin. Metal1 carries signals." },
  { v: "v1.2", date: "19 Oct", cells: 25864, util: 58.9,
    what: "Pin bank B: five spare inputs and outputs become split pins, so four protocols run at once. Hold is repaired again after routing." },
  { v: "v1.3", date: "19 Oct", cells: 25931, util: 59.7,
    what: "Streaming capture: the host reads the tape during a run, so a capture lasts as long as the host keeps up, and PulseView records through the board." },
  { v: "v1.4", date: "21 Oct", cells: 27972, util: 58.2,
    what: "Adds the line unit for USB and CAN signalling. Moving register banks to latches let it fit in less standard-cell area than v1.3." },
  { v: "v1.5", date: "31 Oct", cells: 28961, util: 59.5,
    what: "Deadline tests decided a cycle early: the slow-corner limit rises from 28.6 to 38.6 MHz, so the chip is rated up to 33 MHz." },
  { v: "v1.6", date: "1 Nov", cells: 32239, util: 65.9,
    what: "Decode, operands and pin writes a stage earlier: signed off at 20 ns, so the chip is rated up to 50 MHz. 10BASE-T transmit runs inside the rating." },
  { v: "v3", date: "14 Nov", cells: 37230, util: 61.9,
    what: "Eight by four tiles, with what versions 1.7 and 2 built: pair mode and live reload, a 1,024-word store in four pages and proof tripwires. Version 3 adds line-unit receive, a half-tick input sampler and a bus timing monitor. Still signed off at 20 ns." },
  { v: "v3.1", date: "22 Nov", cells: 38514, util: 62.6,
    what: "A program can span into its idle partner's page, and reset gains a synchroniser. Better wire estimates and slow-corner repair settings close the electrical rules at all corners. Signed off at 20 ns, with a 16.6 ns limit at the slow corner." },
  { v: "v3.2", date: "26 Nov", cells: 39588, util: 64.4,
    what: "Extends clock gating and parks waiting contexts. Estimated stopped-chip power fell from 3.36 to 1.27 mW. A flip-flop shortened the transmit-pin claim path, and turning off rebuffering in one repair step prevented a 97-buffer chain. Signed off at 20 ns, with a 17.0 ns limit at the slow corner." },
  { v: "v3.3", date: "29 Nov", cells: 39638, util: 64.5,
    what: "The line unit's proofs found two corners where the RTL departed from the specification: a cell decoder sum that wrapped after a long silence, and a prefetch that read one word past a very long stream. Both comparisons are a bit wider. Signed off at 20 ns; the slow corner passes down to 17.2 ns." },
  { v: "v3.4", date: "2 Dec", cells: 39699, util: 64.8,
    what: "Specification-based proofs found a receive that could lose its last word and a refused host command that still wrote later words. The receive fix adds one flip-flop and the host fix costs about 40 cells. Signed off at 20 ns, with a 17.4 ns limit at the slow corner." },
  { v: "v3.4.1", date: "17 Dec", cells: 42113, util: 67.26,
    what: "Adds full-speed USB signalling. Placement at 61.9% and a 200 µm routing repair limit clear the clock connectivity and slew checks. The pinned CI flow reproduced the 20 ns layout and passed shuttle precheck." },
  { v: "v3.4.2", date: "23 Dec", cells: 42080, util: 67.13,
    what: "Fixes four faults that needed an unusual program or host: a cancelled packet's deadline, state left by a context restart, and two timers more than half the 32-bit range old. Ten flip-flops, the same flow settings, and 33 cells fewer. Signed off at 20 ns, with a 17.2 ns limit at the slow corner." },
  { v: "v4.0", date: "27 Dec", cells: 42654, util: 65.96,
    what: "The understudy, two more registers a context, and a line unit that a pair can share. With the old router settings it missed 50 MHz: two steps disagreed on the longest wire, and the clock's root nets took detours. A common 250 µm limit and 10% of the tracks held back instead of 20% closed it. Signed off at 20 ns, with a 16.2 ns limit at the slow corner." },
];

/** Cells of each adopted layout on a labelled axis (the changes are a few thousand cells on
 *  24,000 to 42,700, which bars from zero hide), with each version's tag under its point. One
 *  card below tells the selected version's story: the latest by default, any other while its
 *  point or tag is hovered, focused or tapped, until another is. Every card is laid out in the same grid cell, so
 *  the card area is as tall as the longest story and does not move when the selection changes. */
export function History() {
  const ref = useRef<HTMLCanvasElement>(null);
  const scroll = useRef<HTMLDivElement>(null);
  const LAST = VERSIONS.length - 1;
  const [sel, setSel] = useState(LAST);
  const theme = useThemeTick();
  const LO = 22000, HI = 44000, H = 180, PAD = 34;
  const n = VERSIONS.length;
  const X = (i: number, w: number) => PAD + ((i + 0.5) / n) * (w - PAD);
  const draw = () => {
    const c = ref.current;
    if (!c) return;
    const { g, w, h } = fit(c, H);
    g.clearRect(0, 0, w, h);
    const top = 28, bot = h - 10;
    const Y = (v: number) => bot - ((v - LO) / (HI - LO)) * (bot - top);
    const mono = css("--font-mono");
    g.font = "500 10px " + mono; g.strokeStyle = css("--line"); g.fillStyle = css("--fg-3");
    g.textAlign = "left"; g.textBaseline = "middle";
    for (let v = LO; v <= HI; v += 2000) {
      const y = Math.round(Y(v)) + 0.5;
      g.beginPath(); g.moveTo(PAD, y); g.lineTo(w, y); g.stroke();
      if ((v - LO) % 4000 === 0) g.fillText((v / 1000).toFixed(0) + "k", 0, y);
    }
    const brass = css("--brass");
    // the selected version: a guide from its point down to its tag
    const sx = Math.round(X(sel, w)) + 0.5, sy = Y(VERSIONS[sel].cells);
    g.strokeStyle = brass; g.globalAlpha = 0.45; g.setLineDash([3, 3]);
    g.beginPath(); g.moveTo(sx, sy); g.lineTo(sx, h); g.stroke();
    g.setLineDash([]); g.globalAlpha = 1;
    g.lineWidth = 2; g.beginPath();
    VERSIONS.forEach((x, i) => (i ? g.lineTo(X(i, w), Y(x.cells)) : g.moveTo(X(i, w), Y(x.cells))));
    g.stroke();
    VERSIONS.forEach((x, i) => {
      const on = i === sel;
      g.fillStyle = on ? brass : css("--bg"); g.strokeStyle = brass; g.lineWidth = 2;
      g.beginPath(); g.arc(X(i, w), Y(x.cells), on ? 6 : 4.5, 0, Math.PI * 2); g.fill(); g.stroke();
    });
    g.lineWidth = 1;
    // the selected point's cell count, kept inside the canvas at either end
    const label = VERSIONS[sel].cells.toLocaleString();
    g.font = "600 11px " + mono; g.fillStyle = css("--fg"); g.textBaseline = "bottom";
    const tw = g.measureText(label).width;
    g.textAlign = "left";
    g.fillText(label, Math.min(Math.max(sx - tw / 2, PAD), w - tw), sy - 10);
  };
  useEffect(draw, [sel, theme]);
  useResize(draw, [sel]);
  useEffect(() => {
    const el = scroll.current;
    if (el) el.scrollLeft = el.scrollWidth - el.clientWidth;
  }, []);
  const pick = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const i = Math.floor(((e.clientX - r.left - PAD) / (r.width - PAD)) * n);
    setSel(Math.min(n - 1, Math.max(0, i)));
  };
  return (
    <figure className="panel history">
      <div className="hist-scroll" ref={scroll}>
        <div className="hist-plot">
          <canvas ref={ref} className="hist-chart" role="img"
            onPointerMove={(e) => { if (e.pointerType === "mouse") pick(e); }} onClick={pick}
            aria-label={"Standard cells per layout: " + VERSIONS.map((x) => `${x.v} ${x.cells.toLocaleString()}`).join(", ")} />
          <div className="hist-axis" style={{ "--n": n, paddingLeft: PAD } as React.CSSProperties}>
            {VERSIONS.map((x, i) => (
              <button key={x.v} type="button" className={"hist-tag" + (i === sel ? " on" : "")}
                aria-pressed={i === sel} onMouseEnter={() => setSel(i)} onFocus={() => setSel(i)}
                onClick={() => setSel(i)}>{x.v}</button>
            ))}
          </div>
        </div>
      </div>
      <div className="hist-cards" aria-live="polite">
        {VERSIONS.map((x, i) => {
          const d = i ? x.cells - VERSIONS[i - 1].cells : 0;
          return (
            <div key={x.v} className={"hist-card" + (i === sel ? " on" : "")} aria-hidden={i !== sel}>
              <div className="hist-head">
                <b>{x.v}</b>
                <span className="dim small">{x.date}</span>
              </div>
              <div className="hist-nums mono">
                <span>{x.cells.toLocaleString()} cells</span>
                {i > 0 && <span className={"delta " + (d < 0 ? "down" : "up")}>{d < 0 ? "−" : "+"}{Math.abs(d).toLocaleString()} on {VERSIONS[i - 1].v}</span>}
                <span className="dim">{x.util}% used</span>
              </div>
              <p>{x.what}</p>
            </div>
          );
        })}
      </div>
      <figcaption>The vertical axis starts at 22,000 cells.{" "}
        <a href="https://github.com/parthDOOM/escapement/blob/master/asic/reports/area.csv">Layout run log</a></figcaption>
    </figure>
  );
}
