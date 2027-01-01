// "Stop it here": the program on the page, with the visitor's edits, stopped at a tick they pick, with an
// understudy and without (site/py/stopat.py). The first view is a run made when the site was built.
import { useEffect, useRef, useState } from "react";
import { css, fit, fmtTime, useJson, useResize, useThemeTick } from "../lib/util";
import { loadPython, py, usePyStatus } from "../lib/py";
import Provenance, { type Revision } from "../components/Provenance";
import type { View } from "./WaveView";

type Edges = [tick: number, level: number][];
type Side = { result: string; ok: boolean; whole: string; differ: number; first: number | null; ticks: number;
  was: boolean; w: Edges[]; oe: Edges[] };
export type Stopped = Revision & { ok: true; scenario: string; at: number; span: number;
  signals: { name: string; pin: string }[]; pair: Side; one: Side };
type Refused = Revision & { ok: false; why: string };

const TOP = 30, HEAD = 26, ROW = 38, FOOT = 18;

export default function StopIt({ sid, source, params, stock, view, tickNs }: {
  sid: string; source: string; params: Record<string, string>; stock: boolean; view: View; tickNs?: number }) {
  const [built, error, retry] = useJson<Stopped | Refused>(`data/stopat/${sid}.json`);
  const [live, setLive] = useState<{ inputs: string; r: Stopped | Refused } | null>(null);
  const [picked, setPicked] = useState<number | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const status = usePyStatus();
  const ref = useRef<HTMLCanvasElement>(null);
  const theme = useThemeTick();
  const inputs = JSON.stringify([source, params]);
  const shown = live?.r ?? built;
  const d = shown?.ok ? shown : null;
  const at = picked ?? d?.at ?? Math.round((view[0] + view[1]) / 2);
  const current = live ? live.inputs === inputs : stock;
  const moved = !d || at !== d.at || !current;

  const left = (w: number) => (w < 560 ? 62 : 118);
  const n = d?.signals.length ?? 1;
  const H = TOP + 2 * (HEAD + n * ROW) + FOOT;
  const [v0, v1] = view;
  const draw = () => {
    const cv = ref.current;
    if (!cv || !d) return;
    const { g, w, h } = fit(cv, H);
    const L = left(w), R = w - 12, x = (t: number) => L + ((t - v0) / (v1 - v0)) * (R - L);
    const mono = css("--font-mono"), fg2 = css("--fg-2"), fg3 = css("--fg-3"), bad = css("--bad");
    g.clearRect(0, 0, w, h);
    g.lineJoin = "round";
    const inside = (body: () => void) => {
      g.save(); g.beginPath(); g.rect(L, 0, R - L, h); g.clip(); body(); g.restore();
    };
    const group = (title: string, side: Side, y0: number, before: string, after: string) => {
      g.fillStyle = fg2; g.font = "600 11px " + mono; g.textAlign = "left"; g.textBaseline = "alphabetic";
      g.fillText(title, L, y0 + HEAD - 9);
      d.signals.forEach((s, i) => {
        const y = y0 + HEAD + i * ROW, hi = y + 4, lo = y + ROW - 17, on = y + ROW - 11;
        g.fillStyle = fg3; g.font = "500 11px " + mono; g.textBaseline = "middle";
        g.fillText(L < 100 ? s.name.slice(0, 7) : s.name, 0, (hi + lo) / 2);
        const span = (e: Edges, f: (a: number, b: number, lv: number, last: number) => void) => {
          let last = e[0]?.[1] ?? 1;
          e.forEach(([t, lv], j) => {
            const end = e[j + 1]?.[0] ?? d.span;
            if (end >= v0 && t <= v1) f(t, end, lv, last);
            last = lv;
          });
        };
        inside(() => {
          for (const [from, to, colour] of [[0, d.at, before], [d.at, d.span, after]] as [number, number, string][]) {
            g.save();
            g.beginPath(); g.rect(x(from), y, x(to) - x(from), ROW); g.clip();
            g.strokeStyle = colour; g.fillStyle = colour; g.lineWidth = 2;
            g.beginPath();
            span(side.w[i], (a, b, lv, last) => {
              g.moveTo(x(a), last ? hi : lo); g.lineTo(x(a), lv ? hi : lo); g.lineTo(x(b), lv ? hi : lo);
            });
            g.stroke();
            span(side.oe[i], (a, b, lv) => { if (lv) g.fillRect(x(a), on, Math.max(1, x(b) - x(a)), 4); });
            g.restore();
          }
        });
      });
    };
    group("With a second copy", d.pair, TOP, css("--c0"), css("--c1"));
    group("One copy", d.one, TOP + HEAD + n * ROW, fg2, fg2);
    const mark = (t: number, dashed: boolean) => {
      if (t < v0 || t > v1) return;
      const X = Math.round(x(t)) + 0.5;
      g.strokeStyle = bad; g.fillStyle = bad; g.lineWidth = 1.5; g.setLineDash(dashed ? [4, 4] : []);
      g.beginPath(); g.moveTo(X, 16); g.lineTo(X, h - FOOT); g.stroke(); g.setLineDash([]);
      g.beginPath(); g.moveTo(X - 6, 6); g.lineTo(X + 6, 6); g.lineTo(X, 16); g.fill();
    };
    mark(d.at, false);
    if (at !== d.at) mark(at, true);
    g.fillStyle = fg3; g.font = "500 10px " + mono; g.textBaseline = "alphabetic";
    g.textAlign = "left"; g.fillText(fmtTime(v0, tickNs), L, h - 4);
    g.textAlign = "right"; g.fillText(fmtTime(v1, tickNs), R, h - 4);
  };
  useEffect(draw, [d, at, v0, v1, theme, H, tickNs]);
  useResize(draw, [d, at, v0, v1, H]);

  const go = async () => {
    if (busy) return;
    setFailed(null);
    try {
      setPicked(at);
      setBusy("Loading Python…");
      await loadPython();
      setBusy("Running it undisturbed, as a pair and alone…");
      const ready = await py.stopReady(source, sid, params);
      if (!ready.ok) return setLive({ inputs, r: ready });
      setBusy("Stopping it…");
      setLive({ inputs, r: await py.stopAt(source, sid, params, at) });      // (the marker may have been moved since)
    } catch (e) {
      setFailed(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const drag = useRef(false);
  const pick = (t: number) => setPicked(Math.max(0, Math.min((d?.span ?? 1) - 1, Math.round(t))));
  const setFrom = (e: React.PointerEvent) => {
    const r = ref.current!.getBoundingClientRect(), L = left(r.width);
    pick(Math.max(v0, Math.min(v1, v0 + ((e.clientX - r.left - L) / (r.width - 12 - L)) * (v1 - v0))));
  };

  const side = (title: string, s: Side) => (
    <div>
      <b>{title}</b>
      <span className={"pill " + (s.ok ? "ok" : "bad")}>{s.result}</span>
      <span className="dim">{s.differ
        ? `Pins differ from its undisturbed run on ${s.differ.toLocaleString("en")} of ${s.ticks.toLocaleString("en")} ticks, from tick ${s.first!.toLocaleString("en")}`
        : `Pins equal to its undisturbed run on all ${s.ticks.toLocaleString("en")} ticks`}</span>
      {!s.ok && <span className="dim">Undisturbed: {s.whole}</span>}
    </div>
  );
  return (
    <figure className="panel stop-fig stopit" data-tour="stop">
      <div className="step-head">
        <h3>Stop it here</h3>
        <span className="grow" />
        {(d || (live && !live.r.ok) || !stock) && (
          <button type="button" className="run-btn" onClick={go} disabled={!!busy || (!!d && !moved)}>
            {d ? `Stop it at ${fmtTime(at, tickNs)}` : "Try this program"}
          </button>
        )}
      </div>
      {error && !live && <p className="small bad">The prepared run did not load.{" "}
        <button type="button" className="icon-btn" onClick={retry}>Retry</button></p>}
      {shown && !shown.ok && <p className="small">{shown.why}</p>}
      {d && <>
        <canvas ref={ref} tabIndex={0} role="slider" aria-label="When the program is stopped" aria-valuemin={0}
          aria-valuemax={d.span - 1} aria-valuenow={at}
          aria-valuetext={`${fmtTime(at, tickNs)}${moved ? ", not run yet" : `. With a second copy: ${d.pair.result}. One copy: ${d.one.result}`}`}
          onPointerDown={(e) => { drag.current = true; e.currentTarget.setPointerCapture(e.pointerId); setFrom(e); }}
          onPointerMove={(e) => drag.current && setFrom(e)}
          onPointerUp={() => (drag.current = false)}
          onLostPointerCapture={() => (drag.current = false)}
          onKeyDown={(e) => {
            const by = e.shiftKey ? 1 : Math.max(1, Math.round((v1 - v0) / 100));
            const to = { ArrowRight: at + by, ArrowLeft: at - by, Home: v0, End: v1 }[e.key];
            if (to === undefined) { if (e.key === "Enter" && moved) go(); return; }
            e.preventDefault();
            pick(to);
          }} />
        <div className="stop-verdicts" aria-live="polite">
          {side("With a second copy", d.pair)}
          {side("One copy", d.one)}
        </div>
        {!d.one.was && <p className="small">The program had already ended at that tick.</p>}
      </>}
      <p className="pg-status mono" aria-live="polite">
        {failed ? <span className="bad">{failed}</span>
          : busy ? <span>{busy === "Loading Python…" && status !== "ready" ? status : busy}</span>
          : d && moved ? <span className="dim">{current ? `Shown: the stop at ${fmtTime(d.at, tickNs)}. The dashed marker has not been run.` : "Shown: the run before your changes."}</span>
          : d ? <span className="dim">Drag the marker, or use the arrow keys, with Shift for one tick. A bar under a pin marks where the chip drives it.</span>
          : null}
      </p>
      {d && <Provenance of={live ? null : d} live={!!live} />}
    </figure>
  );
}
