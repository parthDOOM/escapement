import { useEffect, useMemo, useRef, useState } from "react";
import Provenance, { type Revision } from "./Provenance";
import { css, fit, fmtTime, useJson, useResize, useThemeTick } from "../lib/util";

/** site/py/stopplay.py: a program with and without an understudy, stopped, crashed or
 *  replaced at 48 points. Every point is a run of the simulator made when the site was built. */
type Edges = [tick: number, level: number][];
type Case = { at: number; took: number; differ: number; ticks: number; pair: string; pair_ok: boolean;
  one: string; one_ok: boolean; released: number | null; w: Edges[] };
type Program = Revision & { id: string; title: string; firmware: string; blurb: string; span: number; tick_ns: number;
  result: string; points: number[]; signals: { name: string; w: Edges }[]; runs: Record<Action, Case[]> };
type Action = "stop" | "crash" | "swap";

const PROGRAMS: [string, string][] = [["uart", "UART"], ["i2c", "I²C"], ["can", "CAN"]];
const ACTIONS: [Action, string][] = [["stop", "Stop it"], ["crash", "Crash it"], ["swap", "Replace it"]];
const FIRST: Record<Action, string> = { stop: "stopped", crash: "crashed", swap: "free to reload" };
const ALONE: Record<Action, string> = { stop: "One copy, stopped", crash: "One copy, crashed",
  swap: "One copy, stopped and started again" };
const H = 330, TOP = 26, GAP = 26;

export default function Stop() {
  const [pid, setPid] = useState("uart");
  const [act, setAct] = useState<Action>("stop");
  const [n, setN] = useState(17);
  const [d, error, retry] = useJson<Program>(`data/stop/${pid}.json`);
  const ref = useRef<HTMLCanvasElement>(null);
  const theme = useThemeTick();
  const c = d?.runs[act][n];

  const left = useMemo(() => (w: number) => (w < 560 ? 62 : 118), []);
  const draw = () => {
    const cv = ref.current;
    if (!cv || !d || !c) return;
    const { g, w, h } = fit(cv, H);
    const L = left(w), R = w - 12, x = (t: number) => L + (t / d.span) * (R - L);
    const mono = css("--font-mono"), fg3 = css("--fg-3"), line = css("--line"), bad = css("--bad");
    const one = css("--c0"), two = css("--c1"), alone = css("--fg-2");
    g.clearRect(0, 0, w, h);
    g.lineJoin = "round";
    const label = (s: string, y: number) => {
      g.fillStyle = fg3; g.font = "500 11px " + mono; g.textAlign = "left"; g.textBaseline = "middle"; g.fillText(s, 0, y);
    };
    // time axis
    const us = 1000 / d.tick_ns, total = d.span / us, step = total > 200 ? 50 : total > 100 ? 20 : 10;
    g.strokeStyle = line; g.lineWidth = 1; g.font = "500 10px " + mono; g.textBaseline = "alphabetic"; g.textAlign = "center";
    for (let t = 0; t <= total; t += step) {
      const X = Math.round(x(t * us)) + 0.5;
      g.beginPath(); g.moveTo(X, TOP - 6); g.lineTo(X, h - 18); g.stroke();
      g.fillStyle = fg3; g.fillText(t + (t + step > total ? " µs" : ""), Math.min(X, w - 18), h - 4);
    }
    // the two copies
    const bar = (y: number, a: number, b: number, colour: string, on: boolean) => {
      g.globalAlpha = on ? 1 : 0.32; g.fillStyle = colour; g.fillRect(x(a), y - 5, Math.max(1, x(b) - x(a)), 10); g.globalAlpha = 1;
    };
    const y1 = TOP + 8, y2 = TOP + 30;
    label(L < 100 ? "1st" : "first copy", y1); label(L < 100 ? "2nd" : "second copy", y2);
    bar(y1, 0, c.took, one, true);
    if (act === "swap") bar(y1, c.took, d.span, one, false);
    bar(y2, 0, c.took, two, false); bar(y2, c.took, d.span, two, true);

    // waves
    const k = d.signals.length, room = (h - 18 - (y2 + 14) - GAP * 2) / 2, rh = room / k;
    const wave = (e: Edges, y: number, a: number, b: number, colour: string, dash = false) => {
      const hi = y + 6, lo = y + rh - 6;
      g.strokeStyle = colour; g.lineWidth = 2; g.setLineDash(dash ? [4, 4] : []);
      g.beginPath();
      let v = 1;
      const before = e.filter(([t]) => t < a), after = e.filter(([t]) => t >= a && t < b);
      if (before.length) v = before[before.length - 1][1]; else if (after[0]?.[0] === a) v = after[0][1];
      g.moveTo(x(a), v ? hi : lo);
      for (const [t, lv] of after) { g.lineTo(x(t), v ? hi : lo); g.lineTo(x(t), lv ? hi : lo); v = lv; }
      g.lineTo(x(b), v ? hi : lo); g.stroke(); g.setLineDash([]);
    };
    const head = (s: string, y: number) => {
      g.fillStyle = css("--fg-2"); g.font = "600 11px " + mono; g.textAlign = "left"; g.textBaseline = "alphabetic"; g.fillText(s, L, y);
    };
    const yp = y2 + 14 + GAP, ya = yp + room + GAP;
    head("With a second copy", yp - 7); head(ALONE[act], ya - 7);
    d.signals.forEach((s, i) => {
      label(s.name, yp + rh * (i + 0.5));
      wave(s.w, yp + rh * i, 0, c.took, one); wave(s.w, yp + rh * i, c.took, d.span, two);
      label(s.name, ya + rh * (i + 0.5));
      wave(s.w, ya + rh * i, 0, c.at, alone);
      const cut = c.released ?? d.span;
      wave(c.w[i], ya + rh * i, c.at, cut, alone);
      if (c.released !== null) {
        wave(c.w[i], ya + rh * i, cut, d.span, fg3, true);
        const X = x(cut) + 8;
        if (X + 60 < R) { g.fillStyle = fg3; g.font = "500 10px " + mono; g.textAlign = "left"; g.fillText("released", X, ya + rh * i + 22); }
      }
    });

    // where it happens
    const X = Math.round(x(c.at)) + 0.5;
    g.strokeStyle = bad; g.lineWidth = 1.5; g.beginPath(); g.moveTo(X, TOP - 8); g.lineTo(X, h - 18); g.stroke();
    g.fillStyle = bad; g.beginPath(); g.moveTo(X - 6, TOP - 18); g.lineTo(X + 6, TOP - 18); g.lineTo(X, TOP - 8); g.fill();
    g.font = "600 11px " + mono; g.textBaseline = "middle";
    const tag = FIRST[act], tw = g.measureText(tag).width, after = Math.max(X, x(c.took)) + 10;
    g.textAlign = "left";
    if (after + tw < R) {
      if (act === "swap") { g.fillStyle = css("--bg"); g.fillRect(after - 4, y1 - 8, tw + 8, 16); g.fillStyle = css("--fg-2"); }
      g.fillText(tag, after, y1);
    }
  };
  useEffect(draw, [d, c, theme]);
  useResize(draw, [d, c]);

  const drag = useRef(false);
  const setFrom = (e: React.PointerEvent) => {
    if (!d) return;
    const r = ref.current!.getBoundingClientRect(), L = left(r.width);
    const t = ((e.clientX - r.left - L) / (r.width - 12 - L)) * d.span;
    let best = 0;
    d.points.forEach((p, i) => { if (Math.abs(p - t) < Math.abs(d.points[best] - t)) best = i; });
    setN(best);
  };
  if (error) return <div className="panel loading">{error} <button type="button" className="icon-btn" onClick={retry}>Retry</button></div>;
  return (
    <figure className="panel stop-fig">
      <div className="stop-pick">
        <div className="tabs small-tabs" role="group" aria-label="Program">
          {PROGRAMS.map(([id, t]) => <button key={id} type="button" className="tab" aria-pressed={pid === id} onClick={() => setPid(id)}>{t}</button>)}
        </div>
        <div className="tabs small-tabs" role="group" aria-label="What happens to the copy that drives">
          {ACTIONS.map(([a, t]) => <button key={a} type="button" className="tab" aria-pressed={act === a} onClick={() => setAct(a)}>{t}</button>)}
        </div>
      </div>
      <canvas ref={ref} tabIndex={0} role="slider" aria-label="When the first copy ends" aria-valuemin={0}
        aria-valuemax={(d?.points.length ?? 1) - 1} aria-valuenow={n}
        aria-valuetext={d && c ? `${fmtTime(c.at, d.tick_ns)}. With a second copy: ${c.pair}. ${ALONE[act]}: ${c.one}` : undefined}
        onPointerDown={(e) => { drag.current = true; e.currentTarget.setPointerCapture(e.pointerId); setFrom(e); }}
        onPointerMove={(e) => drag.current && setFrom(e)}
        onPointerUp={() => (drag.current = false)}
        onLostPointerCapture={() => (drag.current = false)}
        onKeyDown={(e) => {
          const to = { ArrowRight: n + 1, ArrowLeft: n - 1, Home: 0, End: (d?.points.length ?? 1) - 1 }[e.key];
          if (to === undefined || !d) return;
          e.preventDefault();
          setN(Math.min(d.points.length - 1, Math.max(0, to)));
        }} />
      <div className="stop-verdicts" aria-live="polite">
        <div>
          <b>With a second copy</b>
          <span className={"pill " + (c?.pair_ok ? "ok" : "bad")}>{c?.pair ?? "…"}</span>
          <span className="dim">{c ? `${c.differ} of ${c.ticks.toLocaleString("en")} ticks differ from an undisturbed run` : ""}</span>
        </div>
        <div>
          <b>{ALONE[act]}</b>
          <span className={"pill " + (c?.one_ok ? "ok" : "bad")}>{c?.one ?? "…"}</span>
          <span className="dim">{c && !c.one_ok ? `expected: ${d?.result.replace(/^(receiver reads|host gets) /, "")}` : ""}</span>
        </div>
      </div>
      <figcaption>Drag the marker, or use the arrow keys. {d?.blurb} <code>{d?.firmware}</code> on the simulator at 25 MHz.</figcaption>
      <Provenance of={d} />
    </figure>
  );
}
