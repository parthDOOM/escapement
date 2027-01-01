// The firmware playground: the stock runs load instantly from JSON; editing or changing a
// parameter starts the real assembler and simulator in a Python worker.
import { useEffect, useMemo, useRef, useState } from "react";
import { json, useJson, fmtTime, hex } from "../lib/util";
import { loadPython, py, usePyStatus } from "../lib/py";
import Editor from "./Editor";
import StopIt from "./StopIt";
import WaveView, { View } from "./WaveView";
import type { Commit, Ev, Run, RunError, Scenario } from "./types";
import { EVENT_KIND, runTickNs } from "./types";
import SmoothHeight from "../lib/SmoothHeight";
import TableBox from "../components/TableBox";
import Tour, { type Step } from "../components/Tour";

export const FAULTS: Record<string, string> = {
  ILLEGAL: "The word at this address is not an instruction, or has reserved bits set.",
  PC_RANGE: "The program ran past the last word of program memory.",
  "ADMIT MASK": "An event names no pins.",
  "ADMIT OWNER": "The event drives a pin this context does not own (see .own).",
  "ADMIT PAST": "The deadline is not after the commit tick: the program fell behind its own schedule. The chip refuses the edge rather than make it late.",
  "ADMIT ORDER": "The deadline is not after the event already at the tail of the queue.",
  "ADMIT CONFIG": "The configuration a LINE instruction loaded from the tape is not one the line unit has: a field out of range, or two that exclude each other. The unit is left unconfigured.",
  LATE_HEAD: "A queue head passed its deadline. This is proved impossible.",
};

export function autoView(run: Run): View {
  let a = Infinity, b = 0;
  for (const s of run.signals) {
    if (s.w.length > 1) { a = Math.min(a, s.w[1][0]); b = Math.max(b, s.w[s.w.length - 1][0]); }
  }
  if (run.fault) { a = Math.min(a, run.fault.tick); b = Math.max(b, run.fault.tick); }
  if (!isFinite(a)) return [0, run.span];
  const pad = Math.max(40, (b - a) * 0.04);
  return [Math.max(0, a - pad), Math.min(run.span, b + pad)];
}

const NONE: number[] = [];

type Regs = { t: number; ctx: number; pc: number; insn: string; text: string; outcome: string;
  post: Record<string, number> };

export default function Playground() {
  const [scenarios, scenarioError, retryScenarios] = useJson<Scenario[]>("data/runs/index.json");
  const [sid, setSid] = useState("uart");
  const sc = scenarios?.find((s) => s.id === sid);
  const [stock, setStock] = useState<Record<string, Run>>({});
  const stockRun = stock[sid];
  const [stockError, setStockError] = useState<string | null>(null);
  const [stockRetry, setStockRetry] = useState(0);
  const [sources, setSources] = useState<Record<string, string>>({});
  const [params, setParams] = useState<Record<string, Record<string, string>>>({});
  const [run, setRun] = useState<Run | null>(null);
  const tickNs = runTickNs(run);
  const [liveInputs, setLiveInputs] = useState<{ source: string; params: Record<string, string> } | null>(null);
  const live = liveInputs !== null;
  const [runError, setErr] = useState<(RunError & { source: string }) | null>(null);
  const [busy, setBusy] = useState(false);
  const pendingRun = useRef<symbol | null>(null);
  const [ms, setMs] = useState<number | null>(null);
  const [view, setView] = useState<View>([0, 1]);
  const [selected, setSelected] = useState<number | null>(null);
  const [cursorLine, setCursorLine] = useState<number | null>(null);
  const [regs, setRegs] = useState<Regs | null>(null);
  const [regsUnavailable, setRegsUnavailable] = useState(false);
  const status = usePyStatus();
  const ready = status === "ready";
  const [request, setRequest] = useState<{ sid: string; edit?: [string, string] } | null>(null);
  const [autoRun, setAutoRun] = useState(false);

  // "try it" links elsewhere on the page: open a scenario, apply an edit, run it
  useEffect(() => {
    const take = () => {
      const r = (window as any).__escPlay;
      if (!r) return;
      (window as any).__escPlay = null;
      pendingRun.current = null;
      setBusy(false);
      setSid(r.sid);
      setCursorLine(null);
      setRequest(r);
    };
    take();
    addEventListener("esc:play", take);
    return () => removeEventListener("esc:play", take);
  }, []);

  // the stock run of each scenario, fetched once
  useEffect(() => {
    setStockError(null);
    if (!sc || stockRun) return;
    let active = true;
    json<Run>(`data/runs/${sid}.json`).then(
      (r) => { if (active) setStock((s) => ({ ...s, [sid]: r })); },
      (error) => { if (active) setStockError(String(error)); },
    );
    return () => { active = false; };
  }, [sc, sid, stockRun, stockRetry]);
  const source = sources[sid] ?? stockRun?.source ?? "";
  const err = runError?.source === source ? runError : null;
  const sourceMatchesRun = source === (liveInputs?.source ?? stockRun?.source);
  const p = useMemo(() => {
    const d: Record<string, string> = {};
    sc?.params.forEach((q) => (d[q.key] = q.default));
    return { ...d, ...(params[sid] || {}) };
  }, [sc, params, sid]);
  const edited = !!stock[sid] && (source !== stock[sid].source ||
    (sc?.params || []).some((q) => p[q.key] !== q.default));
  const matchesRun = sourceMatchesRun &&
    (sc?.params ?? []).every((q) => p[q.key] === (liveInputs?.params[q.key] ?? q.default));

  // show the stock run when switching scenario (unless an edited run is wanted)
  useEffect(() => {
    setRun(stockRun ?? null); setLiveInputs(null); setErr(null); setSelected(null); setRegs(null); setMs(null);
    setView(stockRun ? autoView(stockRun) : [0, 1]);
  }, [sid, stockRun]);

  const doRun = async (keep = false) => {
    if (!sc || !stockRun || pendingRun.current) return;
    const job = Symbol();
    pendingRun.current = job;
    const inputs = keep ? liveInputs ?? { source: stockRun.source ?? "",
      params: Object.fromEntries(sc.params.map((param) => [param.key, param.default])) } : { source, params: p };
    setBusy(true);
    setErr(null);
    try {
      await loadPython();
      if (pendingRun.current !== job) return;
      const t0 = performance.now();
      const r = await py.run(inputs.source, sid, inputs.params);
      if (pendingRun.current !== job) return;
      if (r.ok) {
        setMs(performance.now() - t0);
        setRun(r); setLiveInputs(inputs);
        if (!keep || (selected != null && selected >= r.commits.length)) { setSelected(null); setView(autoView(r)); }
      } else setErr({ ...r, source: inputs.source });
    } catch (error) {
      if (pendingRun.current === job) {
        setErr({ ok: false, error: String(error), line: null, source: inputs.source });
      }
    } finally {
      if (pendingRun.current === job) {
        pendingRun.current = null;
        setBusy(false);
      }
    }
  };
  const runRef = useRef(doRun);
  runRef.current = doRun;

  useEffect(() => {
    if (!request || !stock[request.sid] || request.sid !== sid) return;
    if (request.edit) {
      const [a, b] = request.edit;
      setSources((s) => ({ ...s, [sid]: stock[sid].source!.replace(a, b) }));
      setAutoRun(true);
    }
    setRequest(null);
  }, [request, stock, sid]);
  useEffect(() => {
    if (!autoRun) return;
    setAutoRun(false);
    doRun();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoRun]);

  // registers after the selected commit come from the live simulator
  useEffect(() => {
    setRegs(null);
    setRegsUnavailable(false);
    if (selected == null || !run || !live || !ready || busy) return;
    let active = true;
    py.regsAt(selected).then(
      (r) => {
        if (!active) return;
        setRegs(r);
        setRegsUnavailable(!r);
      },
      () => { if (active) setRegsUnavailable(true); },
    );
    return () => { active = false; };
  }, [run, selected, live, ready, busy]);

  const text = useMemo(() => {
    const m = new Map<number, string>();
    run?.listing.forEach(([pc, , dis]) => m.set(pc, dis));
    return m;
  }, [run]);
  const lineOf = useMemo(() => {
    const m = new Map<number, number>();
    run?.listing.forEach(([pc, , , where]) => where && where[0] === run.name && m.set(pc, where[1]));
    return m;
  }, [run]);
  const hitPcs = useMemo(() => {
    const s = new Set<number>();
    if (cursorLine == null || !sourceMatchesRun) return s;
    lineOf.forEach((ln, pc) => ln === cursorLine && s.add(pc));
    return s;
  }, [cursorLine, lineOf, sourceMatchesRun]);
  const sel: Commit | null = selected != null && run ? run.commits[selected] ?? null : null;
  const focusLine = sel && sourceMatchesRun ? lineOf.get(sel[2]) ?? null : null;

  // step through one context's commits, keeping the selection on screen
  const step = (dir: 1 | -1) => {
    if (!run || !run.commits.length) return;
    let i = selected;
    if (i == null) {
      i = run.commits.findIndex((c) => c[0] >= view[0]);
      if (i < 0) i = 0;
      setSelected(i);
    } else {
      const k = run.commits[i][1];
      let j = i + dir;
      while (j >= 0 && j < run.commits.length && run.commits[j][1] !== k) j += dir;
      if (j < 0 || j >= run.commits.length) return;
      i = j;
      setSelected(j);
    }
    const t = run.commits[i][0], span = view[1] - view[0];
    if (t < view[0] + span * 0.05 || t > view[1] - span * 0.05) {
      const a = Math.max(0, Math.min(run.span - span, t - span / 2));
      setView([a, a + span]);
    }
  };
  const certFor = (k: number) => run?.certs.find((c) => c.ctx === k);
  const faultKey = run?.fault ? (run.fault.cause + (run.fault.subcode ? " " + run.fault.subcode : "")) : "";

  // the guided walk (components/Tour.tsx), on the UART program; its last act edits the bytes sent
  const TOUR: Step[] = [
    { at: "pick", title: "Pick a program",
      text: <p>Each name is a program for the chip, with a model of whatever is on the other end of the wires. This
        walk uses UART transmit, which sends four characters down one wire.</p> },
    { at: "editor", title: "This is the program",
      text: <><p><code>ADDT BIT</code> moves the deadline on by one bit. <code>EMIT</code> asks for the pin to change
        at that deadline.</p><p>The chip makes the change itself, on that exact tick. The program only has to ask
        early enough.</p></> },
    { at: "run", title: "Run it here",
      text: <p>The project's own assembler and simulator run in your browser. The first run has to download them, so
        give it a moment.</p>,
      act: { label: "Run it", run: () => runRef.current() } },
    { at: "result", title: "What arrived",
      text: <><p>The first line is what the receiver decoded.</p><p><b>Lead</b> is the closest call: how many ticks
        before its deadline an event was queued. The <b>certificate</b> comes from checking the program without
        running it: under its stated assumptions, the lead never falls below that number.</p></> },
    { at: "wave", title: "See every tick",
      text: <p>The pin is at the top. Under it are the instructions as they finish, and the pin changes waiting in
        the queue for their time. Drag to move, press + or − to zoom, and click an instruction to select it.</p> },
    { at: "commit", title: "One instruction at a time",
      text: <p>The selected instruction shows here: when it finished, which source line it is, and the pin change it
        asked for. The arrows walk through the program.</p>,
      act: { label: "Step forward", run: () => step(1) } },
    { at: "editor", title: "Now change something",
      text: <p>The characters are in the <code>MOVI r0</code> and <code>MOVHI r0</code> lines. Put 0x4948 in place of
        0x4B55 and the chip sends HI instead of UK.</p>,
      act: { label: "Change it and run", run: () => {
        setSources((s) => ({ ...s, uart: (stock.uart?.source ?? "").replace(/MOVI  r0, 0x4B55.*/, 'MOVI  r0, 0x4948          ; "H" (0x48) then "I" (0x49)') }));
        setAutoRun(true);
      } } },
    { at: "result", title: "Your change, decoded",
      text: <p>When the run ends, the first line reads HI. Press reset above the source to get the original back, or
        try another program.</p> },
  ];

  return (
    <div className="pg" data-tour-root>
      <Tour about="the playground" steps={TOUR} onStart={() => {
        if (sid !== "uart") { pendingRun.current = null; setBusy(false); setSid("uart"); setCursorLine(null); }
      }} />
      <div className="tabs" role="tablist" aria-label="Firmware" data-tour="pick">
        {(scenarios || []).map((s) => (
          <button key={s.id} type="button" role="tab" className="tab" aria-selected={s.id === sid}
            onClick={() => {
              if (sid !== s.id) {
                pendingRun.current = null;
                setBusy(false);
                setSid(s.id);
                setCursorLine(null);
              }
            }}>
            {s.title}
          </button>
        ))}
      </div>

      {/* a different firmware has a different height: the page below slides, not jumps */}
      <SmoothHeight innerClassName="pg-body">
      <div className="pg-main">
        <div className="panel pg-editor" data-tour="editor">
          <div className="pg-bar">
            <span className="mono pg-file">{sc?.firmware ? "firmware/" + sc.firmware : "main.asm"}</span>
            {run && <span className="mono dim">{run.words} words</span>}
            <span className="grow" />
            {edited && (
              <button type="button" className="icon-btn" onClick={() => {
                pendingRun.current = null;
                setBusy(false);
                setSources((s) => { const n = { ...s }; delete n[sid]; return n; });
                setParams((q) => { const n = { ...q }; delete n[sid]; return n; });
                if (stockRun) {
                  setRun(stockRun); setLiveInputs(null); setErr(null); setSelected(null); setRegs(null); setMs(null);
                  setView(autoView(stockRun));
                }
              }}>reset</button>
            )}
            <button type="button" className="run-btn" data-tour="run" onClick={() => doRun()} disabled={busy || !stockRun}>
              {busy ? (ready ? "running…" : "loading…") : "Run"}
              <kbd>⇧↵</kbd>
            </button>
          </div>
          {stock[sid] ? <Editor key={sid} value={source}
            onChange={(v) => setSources((s) => ({ ...s, [sid]: v }))}
            onRun={() => runRef.current()}
            onCursorLine={setCursorLine}
            onFocus={() => { if (status === "idle") loadPython().catch(() => {}); }}
            errorLine={err?.line ?? null}
            focusLine={focusLine}
            hitLines={NONE} /> : <div className="editor loading">{scenarioError || stockError ? <>
              Could not load the firmware.{" "}
              <button type="button" className="icon-btn" onClick={scenarioError ? retryScenarios : () => setStockRetry((n) => n + 1)}>Retry</button>
            </> : "loading the firmware…"}</div>}
          <div className="pg-status mono" aria-live="polite">
            {err ? <span className="bad">{err.error}</span>
              : busy ? <span>{ready ? "Simulating…" : status}</span>
              : live && ms != null ? <span>Assembled, analysed and simulated {run?.span.toLocaleString()} ticks ({fmtTime(run?.span || 0, tickNs)}) in {(ms / 1000).toFixed(2)} s, in your browser.
                {!matchesRun && " Showing the previous inputs."}</span>
              : run && !matchesRun ? <span className="dim">Showing the stock run. Press Run to test your changes.</span>
              : status.startsWith("error") ? <span className="bad">Python could not start: {status.slice(7)}</span>
              : status !== "idle" && !ready ? <span>{status}</span>
              : <span className="dim">{ready ? "Python is ready. Edit and run." : "The stock run, precomputed. Edit anything and press Run: the assembler and simulator start in your browser."}</span>}
          </div>
        </div>

        <div className="pg-side">
          <div className="panel">
            <h3>{sc?.title}</h3>
            <p className="dim small">{sc?.blurb}</p>
            {sc && sc.params.length > 0 && (
              <form className="params" onSubmit={(e) => { e.preventDefault(); doRun(); }}>
                {sc.params.map((q) => (
                  <label key={q.key}>
                    <span>{q.label}</span>
                    {q.type === "select" ? (
                      <select value={p[q.key]} onChange={(e) => {
                        setParams((s) => ({ ...s, [sid]: { ...(s[sid] || {}), [q.key]: e.target.value } }));
                        if (status === "idle") loadPython().catch(() => {});
                      }}>
                        {q.options!.map((o) => <option key={o}>{o}</option>)}
                      </select>
                    ) : (
                      <input value={p[q.key]} spellCheck={false} inputMode={q.type === "int" ? "numeric" : "text"}
                        onChange={(e) => {
                          setParams((s) => ({ ...s, [sid]: { ...(s[sid] || {}), [q.key]: e.target.value } }));
                          if (status === "idle") loadPython().catch(() => {});
                        }} />
                    )}
                  </label>
                ))}
                <button type="submit" className="icon-btn" disabled={busy || !stockRun}>run with these</button>
              </form>
            )}
          </div>

          {run && (
            <div className="panel" data-tour="result">
              <p className="result">{run.result}</p>
              {run.leds && run.leds.length > 0 && (
                <div className="leds" aria-label="LED colours the decoder model received">
                  {run.leds.map((grb, i) => {
                    const g = (grb >> 16) & 255, r = (grb >> 8) & 255, b = grb & 255;
                    const k = 255 / Math.max(1, r, g, b);
                    return <i key={i} title={"GRB " + hex(grb, 6)}
                      style={{ background: `rgb(${Math.round(r * k)},${Math.round(g * k)},${Math.round(b * k)})` }} />;
                  })}
                </div>
              )}
              {run.errors.length > 0 && <p className="bad small mono">{run.errors.join("; ")}</p>}
              {run.fault && (
                <div className="fault">
                  <b>Context {run.fault.ctx} faulted: {faultKey}</b>
                  <span>at tick {run.fault.tick}, pc {run.fault.pc}{run.fault.line && run.fault.line[0] === run.name ? `, line ${run.fault.line[1]}` : ""}</span>
                  <p>{FAULTS[faultKey] || ""} Its pins are released; the other contexts run on.</p>
                </div>
              )}
              <TableBox label="The contexts at the end of the run" panel={false}><table className="ctx-table">
                <thead>
                  <tr><th>ctx</th><th>state</th><th className="num" title="instructions completed / waited / faulted">C / W / F</th>
                    <th className="num" title="smallest lead observed in simulation, in ticks">lead</th>
                    <th title="the static certificate from escert">certificate</th></tr>
                </thead>
                <tbody>
                  {run.contexts.map((c) => {
                    const cert = certFor(c.ctx);
                    return (
                      <tr key={c.ctx}>
                        <td><i className="dot" style={{ background: `var(--c${c.ctx})` }} />{c.ctx}{c.bank === "B" ? " B" : ""}</td>
                        <td className={c.state === "FAULTED" ? "bad" : ""}>{c.state.toLowerCase()}</td>
                        <td className="num">{c.C} / {c.W} / {c.F}</td>
                        <td className="num">{c.min_lead === 0xffff ? "–" : c.min_lead}</td>
                        <td>{cert ? <span className={"pill " + (cert.status === "CHECKED" ? "ok" : "bad")}
                          title={cert.status === "CHECKED" ? "Certified within the certificate's assumptions" : (cert.findings || []).map((f) => `pc ${f[0]}: ${f[1]} ${f[2]}`).join("; ")}>
                          {cert.status === "CHECKED" ? cert.min_lead == null ? "checked" : "lead ≥ " + cert.min_lead : cert.status === "POSSIBLE" ? "not proved" : cert.status.toLowerCase()}</span> : "–"}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table></TableBox>
              {run.certs.filter((c) => c.status !== "CHECKED").map((c) => (
                <ul className="findings" key={c.ctx}>
                  {(c.findings || []).map(([pc, kind, note], i) => (
                    <li key={i}>escert, before running: context {c.ctx} <b>may fault {kind}</b> at pc {pc}
                      {lineOf.get(pc) ? `, line ${lineOf.get(pc)}` : ""} ({note})</li>
                  ))}
                  {c.note && <li>{c.note}</li>}
                </ul>
              ))}
              <p className="dim small">A checked certificate bounds lead under its stated assumptions.
                The simulator can also run an experimental edit without a certificate.</p>
            </div>
          )}
        </div>
      </div>

      {run && (
        <div className="panel pg-wave" data-tour="wave">
          <WaveView run={run} view={view} setView={setView} selected={selected} onSelect={setSelected}
            hitPcs={hitPcs} text={text} onStep={step} />
        </div>
      )}

      {run && stockRun && <StopIt key={sid} sid={sid} source={source} params={p} stock={!edited} view={view} tickNs={tickNs} />}

      {run && (
        <div className="pg-foot">
          <div className="panel" data-tour="commit">
            <div className="step-head">
              <h4>Selected commit</h4>
              <span className="grow" />
              <button type="button" className="icon-btn" onClick={() => step(-1)} aria-label="Previous commit of this context">◀</button>
              <button type="button" className="icon-btn" onClick={() => step(1)} aria-label="Next commit of this context">▶</button>
            </div>
            {sel ? (
              <div className="commit">
                <p className="mono">{text.get(sel[2])}</p>
                <dl>
                  <dt>tick</dt><dd>{sel[0]}, {fmtTime(sel[0], tickNs)}</dd>
                  <dt>context</dt><dd>{sel[1]} (slot {sel[0] % 4})</dd>
                  <dt>pc</dt><dd>{sel[2]}{focusLine ? `, line ${focusLine}` : ""}</dd>
                  <dt>outcome</dt><dd>{sel[3] === "C" ? "completed" : sel[3] === "W" ? "waited at this PC" : "faulted"}</dd>
                  {sel[3] === "C" && sel[4] && typeof sel[4][0] === "number" && (() => {
                    const ev = sel[4] as Ev;
                    return (<>
                      <dt>event</dt><dd>{EVENT_KIND[ev[0]]} {ev[7] ? "retired at" : "scheduled for"} the edge ending tick {ev[1]}, lead {ev[5]} ticks ({fmtTime(ev[5], tickNs)}){ev[0] === 3 ? `, pin ${ev[6]}` : ""}</dd>
                      {ev[0] === 1 && <><dt>pins</dt><dd>mask {hex(ev[2], 2)}, value {hex(ev[3], 2)}, oe {hex(ev[4], 2)}</dd></>}
                    </>);
                  })()}
                </dl>
                {regs ? (
                  <div className="regs mono">
                    {["r0", "r1", "r2", "r3", "r4", "r5", "sh", "tmr"].map((k) => (
                      <span key={k}><b>{k}</b>{hex(regs.post[k])}</span>
                    ))}
                    <span><b>lc</b>{regs.post.lc}</span>
                    <span><b>Z C</b>{regs.post.z} {regs.post.c}</span>
                  </div>
                ) : live && ready && !regsUnavailable ? <p className="dim small">Reading registers…</p> : (
                  <button type="button" className="icon-btn" onClick={() => doRun(true)} disabled={busy}>
                    {busy ? "starting Python…" : regsUnavailable ? "rerun to read registers" : "show registers (runs it live)"}
                  </button>
                )}
              </div>
            ) : <p className="dim small">Click a commit in a lane, or a pin edge with a matching retired DRIVE.
              Put the cursor on a line of the source to mark every commit of that line. With the waveform focused,
              the arrow keys step through one context's commits.</p>}
          </div>
          <div className="panel listing-box">
            <h4>Program memory <span className="dim">{run.words} words</span></h4>
            <div className="listing mono">
              {run.listing.map(([pc, word, dis, where]) => (
                <button type="button" key={pc} className={(sel && sel[2] === pc ? "on " : "") + (hitPcs.has(pc) ? "hit" : "")}
                  onClick={() => where && where[0] === run.name && setCursorLine(where[1])}>
                  <span className="dim">{String(pc).padStart(3, " ")}</span>
                  <span className="hexw">{word}</span>
                  <span>{dis}</span>
                </button>
              ))}
            </div>
          </div>
          <div className="panel">
            <h4>Execution digest</h4>
            <p className="digest mono">{run.digest}</p>
            <p className="dim small">Every commit, every value written to a general register and every pin
              change of the run, folded into one 32-bit word. After a run, one SPI read compares the chip with this prediction.</p>
          </div>
        </div>
      )}
      </SmoothHeight>
    </div>
  );
}
