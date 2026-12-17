// Make it late: a dare. Any program, assembled, certified and run on the simulator, then
// audited: the pins against the events the program queued, on every tick. The tricks'
// results load from JSON; editing one starts the real tools in the Python worker.
import { useEffect, useMemo, useRef, useState } from "react";
import { fmtTime, useJson } from "../lib/util";
import { loadPython, py, usePyStatus } from "../lib/py";
import Editor from "./Editor";
import WaveView, { View } from "./WaveView";
import { FAULTS, autoView } from "./Playground";
import type { Run, RunError } from "./types";

type Attempt = { id: string; title: string; blurb: string; expect: string };
type Audit = { ticks: number; due_drives: number; mismatch_ticks: number; withdrawn: number; queued: number;
  mismatches: { t: number; pins: number }[]; unaudited_pins: number; min_lead: number | null };
type LateRun = Run & { audit: Audit };

const NONE: number[] = [];

export default function Late() {
  const [attempts, indexError, retryIndex] = useJson<Attempt[]>("data/late/index.json");
  const [aid, setAid] = useState("wait");
  const a = attempts?.find((x) => x.id === aid);
  const [stock, stockError, retryStock] = useJson<LateRun>(`data/late/${aid}.json`);
  const [sources, setSources] = useState<Record<string, string>>({});
  const [live, setLive] = useState<LateRun | null>(null);
  const [err, setErr] = useState<RunError | null>(null);
  const [busy, setBusy] = useState(false);
  const [view, setView] = useState<View>([0, 1]);
  const [selected, setSelected] = useState<number | null>(null);
  const [tally, setTally] = useState({ runs: 0, drives: 0, mismatches: 0 });
  const request = useRef(0);
  const status = usePyStatus();
  const ready = status === "ready";

  const run = live ?? stock;
  useEffect(() => {
    setSelected(null);
    if (run) setView(autoView(run));
  }, [run]);

  const resetRun = () => {
    request.current++;
    setLive(null);
    setErr(null);
    setBusy(false);
  };
  const source = sources[aid] ?? stock?.source ?? "";
  const go = async () => {
    if (busy || !stock) return;
    const id = ++request.current;
    setErr(null);
    setBusy(true);
    try {
      await loadPython();
      if (id !== request.current) return;
      const r = await py.late(source);
      if (id !== request.current) return;
      if (r.ok) {
        setLive(r);
        setTally((t) => ({ runs: t.runs + 1, drives: t.drives + r.audit.due_drives,
          mismatches: t.mismatches + r.audit.mismatch_ticks }));
      } else setErr(r);
    } catch (e) {
      if (id === request.current) setErr({ ok: false, error: String(e), line: null });
    } finally {
      if (id === request.current) setBusy(false);
    }
  };

  const text = useMemo(() => {
    const m = new Map<number, string>();
    run?.listing.forEach(([pc, , dis]) => m.set(pc, dis));
    return m;
  }, [run]);
  const au = run?.audit;
  const f = run?.fault;
  const key = f ? f.cause + (f.subcode ? " " + f.subcode : "") : "";
  const mismatch = !!au?.mismatch_ticks;

  return (
    <div className="learn late">
      <div className="tabs" role="tablist" aria-label="Attempt">
        {(attempts || []).map((x) => (
          <button key={x.id} type="button" role="tab" className="tab" aria-selected={x.id === aid}
            onClick={() => { if (x.id !== aid) { resetRun(); setAid(x.id); } }}>{x.title}</button>
        ))}
        {indexError && <button type="button" className="icon-btn" onClick={retryIndex}>{indexError}. Retry</button>}
      </div>

      <div className="learn-grid">
        <div className="panel pg-editor">
          <div className="pg-bar">
            <span className="mono pg-file">{a?.title}</span>
            <span className="grow" />
            {sources[aid] != null && sources[aid] !== stock?.source && (
              <button type="button" className="icon-btn" onClick={() => {
                setSources((s) => { const n = { ...s }; delete n[aid]; return n; });
                resetRun();
              }}>reset</button>
            )}
            <button type="button" className="run-btn" onClick={go} disabled={busy || !stock}>
              {busy ? (ready ? "running…" : "loading…") : "Run"}
              <kbd>⇧↵</kbd>
            </button>
          </div>
          {stock ? <Editor key={aid} value={source}
            onChange={(v) => setSources((s) => ({ ...s, [aid]: v }))}
            onRun={go}
            onCursorLine={() => {}}
            onFocus={() => { if (status === "idle") loadPython().catch(() => {}); }}
            errorLine={err?.line ?? null}
            focusLine={null}
            hitLines={NONE} /> : <div className="editor loading">{stockError
              ? <button type="button" className="icon-btn" onClick={retryStock}>{stockError}. Retry</button>
              : "loading…"}</div>}
          <div className="pg-status mono" aria-live="polite">
            {err ? <span className="bad">{err.error}</span>
              : busy ? <span>{ready ? "Assembling, certifying, simulating, auditing…" : status}</span>
              : <span className="dim">{a?.blurb} Edit it and press Run.</span>}
          </div>
        </div>

        <div className="panel learn-side">
          {run && au && (
            <>
              <div className="learn-head">
                <h4>Verdict</h4>
                <span className={"pill " + (mismatch ? "bad" : f ? "warn" : "ok")}>
                  {mismatch ? "mismatch" : f ? "faulted" : au.due_drives ? "on time" : "matched"}</span>
              </div>
              {mismatch ? (
                <div className="fault">
                  <b>Pin samples differ from the schedule</b>
                  <span>first mismatch at tick {au.mismatches[0]?.t}</span>
                  <p>The pins differ from what the queued events asked for. This should be impossible: please open an
                    issue with this program.</p>
                </div>
              ) : f ? (
                <div className="fault">
                  <b>Context {f.ctx} refused: {key}</b>
                  <span>at tick {f.tick}, pc {f.pc}{f.line && f.line[0] === run.name ? `, line ${f.line[1]}` : ""}</span>
                  <p>{FAULTS[key] || ""} The fault cancels that context's queued events and releases its pins.</p>
                </div>
              ) : null}
              <ul className="found mono">
                <li>{au.due_drives.toLocaleString()} DRIVE events due on audited pins</li>
                <li>{mismatch ? `${au.mismatch_ticks.toLocaleString()} ticks with mismatches out of ` : "Audited pin samples matched on all "}
                  {au.ticks.toLocaleString()} ticks ({fmtTime(au.ticks)})</li>
                {au.unaudited_pins !== 0 && <li>Pins excluded for line-unit activity: 0x{au.unaudited_pins.toString(16)}</li>}
                {au.min_lead !== null && <li>closest call: queued {au.min_lead} tick{au.min_lead === 1 ? "" : "s"} before its deadline</li>}
                {au.withdrawn > 0 && <li>{au.withdrawn} DRIVE events withdrawn by faults</li>}
                {au.queued > 0 && <li>{au.queued} DRIVE events still queued when the run ended</li>}
                {run.certs.map((c) => (
                  <li key={c.ctx}>context {c.ctx}: {c.status === "CHECKED"
                    ? `CHECKED${c.min_lead === null ? "" : `, lead ≥ ${c.min_lead}`}`
                    : c.status === "POSSIBLE" || c.status === "REFUTED" || c.status === "NOT_PROVEN"
                      ? `escert warned before the run: may fault ${c.findings?.[0]?.[1] ?? ""}` : c.status.toLowerCase()}</li>
                ))}
              </ul>
              {tally.runs > 0 && (
                <p className="dim small">Your runs on this page: {tally.runs}, {tally.drives.toLocaleString()} DRIVE events due,{" "}
                  {tally.mismatches.toLocaleString()} ticks with mismatches.</p>
              )}
            </>
          )}
          {!run && !stockError && <div className="loading" style={{ minHeight: 200 }}>loading…</div>}
        </div>
      </div>

      {run && (
        <div className="panel pg-wave">
          <WaveView run={run} view={view} setView={setView} selected={selected} onSelect={setSelected}
            hitPcs={new Set<number>()} text={text} onStep={() => {}} />
        </div>
      )}
    </div>
  );
}
