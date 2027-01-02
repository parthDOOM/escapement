// "Try a peripheral": a project of the package sw/escapement, edited here and run in the browser by the package itself
// (site/py/tryplay.py). The page only holds the project's files; every check and every verdict is the package's.
import { useEffect, useMemo, useRef, useState } from "react";
import { css, fit, useJson, useResize, useThemeTick } from "../lib/util";
import { loadPython, py, stopPython, usePyStatus } from "../lib/py";
import Provenance, { type Revision } from "../components/Provenance";
import TableBox from "../components/TableBox";

type Files = Record<string, string>;
type Problem = { code: string; message: string; field?: string; expected?: unknown; actual?: unknown; next?: string };
type Mismatch = { step?: number; what: string; expected: unknown; actual: unknown; us?: number; next?: string };
type Step = { step: number; from_us: number; to_us: number; mismatch?: Mismatch; received?: string; acks?: string };
type Check = { status: string; reason?: string };
type Result = Revision & {
  ok: true; template: string; files: Files; ticks: number; clock_hz: number; source: string; steps: string[]; limits: string[]; about: Record<string, string>; title: string;
  summary: string; tools: { version: string; digest: string }; lines: { name: string; pin: number | null; edges: [number, number][] }[];
  report: { build: { image_sha256: string; words: number }; admission: Check; target: { design: string; isa: string };
    timing: Check & { contexts: { context: number; status: string; min_lead_ticks?: number | null; reason?: string }[] };
    peer: { status: string; other_end: string; steps: Step[]; first_mismatch?: Mismatch; host_reads?: { offset: number; expected: string; read: string }[] } };
};
type Refused = { ok: false; problem: Problem };
// the files as the page edits them: JSON as objects, and the data apart from the zeros before it
type Draft = { project: any; peer: any; from: string; data: string; own?: { name: string; text: string } };

const DOCS = "https://github.com/parthDOOM/escapement/blob/master/docs/";
// every template of the package, from its own catalogue; the first is there before that has loaded
type Kind = { id: string; title: string; role: string; summary: string; boards: string[] };
const FIRST: Kind[] = [{ id: "i2c-eeprom", title: "I2C EEPROM", role: "answers", summary: "", boards: [] }];
const ROLES: [string, string][] = [["answers", "Answers someone's controller"], ["asks", "Asks a device"], ["sends", "Sends"], ["receives", "Receives"], ["listens", "Listens only"]];
// fields of a scenario that are not single values of the other end, and numbers that people read in hexadecimal
const APART = new Set(["schema", "peer", "steps", "memory_after", "registers_after"]), IN_HEX = new Set(["address", "watch"]);
const named = (k: string) => k.replace(/_/g, " ").replace(/\b(us|hz|khz|ns)\b/, (u) => `, ${({ us: "µs", hz: "Hz", khz: "kHz", ns: "ns" } as Record<string, string>)[u]}`).replace(" ,", ",");
const shownAs = (k: string, v: unknown) => (IN_HEX.has(k) ? hex2(v) : Array.isArray(v) ? v.join(", ") : String(v ?? ""));
/** What was typed, in the type that the field has: a number stays one if it can be read as one. */
const typed = (k: string, was: unknown, s: string) => (typeof was === "number" ? number(s, IN_HEX.has(k) ? 16 : 10) : Array.isArray(was) ? s.split(/[\s,]+/).filter(Boolean).map((x) => number(x)) : s);
const LIMIT_S = 60;
const ADMISSION: Record<string, string> = { ADMITTED: "admitted", UNSUPPORTED: "does not cover this program", NOT_PROVED: "found no proof", ERROR: "failed" };

const i2c = (s?: string) => s?.replace(/\bI2C\b/g, "I²C");
const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x));
const hex2 = (v: unknown) => (typeof v === "number" ? "0x" + v.toString(16).toUpperCase().padStart(2, "0") : String(v ?? ""));
/** What was typed, as a number if it is one; the package refuses the rest by the field's name. */
const number = (s: string, base = 10): number | string => {
  const t = s.trim(), h = /^0x/i.test(t);
  const body = h ? t.slice(2) : t, b = h ? 16 : base;
  return body && (b === 16 ? /^[0-9a-f]+$/i : /^\d+$/).test(body) ? parseInt(body, b) : s;
};
const bytes = (s: string) => s.trim().split(/\s+/).filter(Boolean);
const ascii = (s: string) => bytes(s).map((b) => { const v = parseInt(b, 16); return v > 31 && v < 127 ? String.fromCharCode(v) : "·"; }).join("");

function toDraft(files: Files): Draft {
  const all = bytes(files["contents.bin"] ?? "");
  let from = all.findIndex((b) => b !== "00");
  if (from < 8) from = 0;
  const own = Object.keys(files).find((n) => !["project.json", "peer.json", "contents.bin"].includes(n));      // a definition, kept as it is written
  return { project: JSON.parse(files["project.json"]), peer: JSON.parse(files["peer.json"]), from: String(from), data: all.slice(from).join(" "),
    ...(own && { own: { name: own, text: files[own] } }) };
}

function toFiles(d: Draft, sample: Files): Files {
  const out: Files = { "project.json": JSON.stringify(d.project), "peer.json": JSON.stringify(d.peer) };
  if (d.own) out[d.own.name] = d.own.text;
  if ("contents.bin" in sample) {
    const from = number(d.from);
    out["contents.bin"] = typeof from === "number" && from <= 256 ? "00 ".repeat(from) + d.data : `${d.from} ${d.data}?`;
  }
  return out;
}

const asksTarget = (s: any) => String(s?.expect?.acks ?? "").startsWith("A");

export default function TryPeripheral() {
  const [kind, setKind] = useState<string>(FIRST[0].id);
  const [all] = useJson<Kind[]>("data/try/index.json");
  const kinds = all ?? FIRST;
  const [stock, error, retry] = useJson<Result>(`data/try/${kind}.json`);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [shownBy, setShown] = useState<Record<string, { inputs: string; r: Result }>>({});
  const [refused, setRefused] = useState<{ inputs: string; p: Problem } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [note, setNote] = useState<{ bad: boolean; text: string } | null>(null);
  const [picked, setPicked] = useState<number | null>(null);
  const job = useRef<symbol | null>(null);
  const status = usePyStatus();
  const fileInput = useRef<HTMLInputElement>(null), dataInput = useRef<HTMLInputElement>(null);

  const draft = drafts[kind] ?? (stock ? toDraft(stock.files) : null);
  const files = useMemo(() => (draft && stock ? toFiles(draft, stock.files) : null), [draft, stock]);
  const inputs = files ? JSON.stringify(files) : "";
  const stockInputs = useMemo(() => (stock ? JSON.stringify(toFiles(toDraft(stock.files), stock.files)) : ""), [stock]);
  const live = shownBy[kind];
  const shown = live?.r ?? stock;
  const current = !!shown && (live ? live.inputs : stockInputs) === inputs;
  const problem = refused && refused.inputs === inputs ? refused.p : null;

  const edit = (f: (d: Draft) => void) => {
    if (!draft) return;
    const d = clone(draft);
    f(d);
    setDrafts((s) => ({ ...s, [kind]: d }));
    setNote(null);
    if (status === "idle") loadPython().catch(() => {});
  };
  const choose = (k: string) => {
    if (job.current) cancel();
    setKind(k); setPicked(null); setRefused(null); setNote(null);
  };
  const cancel = (why = "Stopped.") => {
    job.current = null;
    stopPython(why);
    setBusy(null);
    setNote({ bad: false, text: why });
  };

  /** One job at a time. What comes back after a cancel or for another template is dropped. */
  const work = async <T,>(what: string, f: () => Promise<T>): Promise<T | null> => {
    if (job.current) return null;
    const me = Symbol();
    job.current = me;
    setNote(null);
    setBusy("Loading Python…");
    let clock = 0;
    try {
      await loadPython();
      if (job.current !== me) return null;
      setBusy(what);
      clock = window.setTimeout(() => job.current === me && cancel(`Stopped after ${LIMIT_S} s.`), LIMIT_S * 1000);
      const r = await f();
      return job.current === me ? r : null;
    } catch (e) {
      if (job.current === me) setNote({ bad: true, text: e instanceof Error ? e.message : String(e) });
      return null;
    } finally {
      clearTimeout(clock);
      if (job.current === me) { job.current = null; setBusy(null); }
    }
  };

  const go = async () => {
    if (!files) return;
    const r = await work("Building, checking and running it…", () => py.tryRun(files)) as Result | Refused | null;
    if (!r) return;
    if (!r.ok) return setRefused({ inputs, p: r.problem });
    setRefused(null);
    setPicked(null);
    setShown((s) => ({ ...s, [kind]: { inputs, r } }));
  };
  const save = async () => {
    if (!files) return;
    const r = await work("Packing it…", () => py.tryPack(files));
    if (!r) return;
    if (!r.ok) return setRefused({ inputs, p: r.problem });
    const url = URL.createObjectURL(new Blob([Uint8Array.from(atob(r.data), (c) => c.charCodeAt(0))], { type: "application/octet-stream" }));
    const a = document.createElement("a");
    a.href = url; a.download = `my-${kind}.esc`; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
    setNote({ bad: false, text: `my-${kind}.esc: ${r.bytes.toLocaleString("en")} bytes. Test it on your machine with: esc verify my-${kind}.esc` });
  };
  const open = async (f: File) => {
    if (f.size > 4 * 1024 * 1024) return setNote({ bad: true, text: `${f.name} is too large to be a project.` });
    const raw = new Uint8Array(await f.arrayBuffer());
    let s = "";
    raw.forEach((b) => (s += String.fromCharCode(b)));
    const r = await work(`Opening ${f.name}…`, () => py.tryOpen(btoa(s)));
    if (!r) return;
    if (!r.ok) return setNote({ bad: true, text: `${f.name} was not opened: ${r.problem.field ? r.problem.field + ", " : ""}${r.problem.message}` });
    if (!("peer.json" in r.files)) return setNote({ bad: true, text: `${f.name} names its files in another way than this page does. The command opens it.` });
    setKind(r.template); setPicked(null); setRefused(null);
    setDrafts((d) => ({ ...d, [r.template]: toDraft(r.files) }));
    setNote({ bad: false, text: `${f.name} is open. Run it to see what it does.` });
  };
  const load = async (f: File) => {
    if (f.size > 256) return setNote({ bad: true, text: `${f.name} has ${f.size.toLocaleString("en")} bytes, and the memory holds 256.` });
    const raw = new Uint8Array(await f.arrayBuffer());
    edit((d) => { d.from = "0"; d.data = Array.from(raw, (b) => b.toString(16).toUpperCase().padStart(2, "0")).join(" "); });
  };

  const eeprom = kind === "i2c-eeprom", other = !eeprom && kind !== "uart-send";
  const steps: any[] = draft?.peer.steps ?? [];
  const asked = steps.find(asksTarget)?.address;
  const miss = current ? shown!.report.peer.first_mismatch : undefined;
  const words = (s: any) => s.do === "probe" ? "ask who is there" : s.do === "write" ? `write from ${s.offset}` : s.do === "read" ? `read ${s.count} from ${s.offset}` : `read ${s.count} more`;

  return (
    <div className="try">
      <div className="try-kind">
        <label><span>What the chip is</span>
          <select aria-label="What the chip is" value={kind} onChange={(e) => choose(e.target.value)}>
            {ROLES.map(([role, name]) => { const of = kinds.filter((k) => k.role === role); return of.length > 0 && <optgroup key={role} label={name}>{of.map((k) => <option key={k.id} value={k.id}>{i2c(k.title)}</option>)}</optgroup>; })}
          </select></label>
        <p className="dim small">{kinds.length > 1 && `${kinds.length} to choose from, each with its other end.`}</p>
      </div>
      {!draft ? <div className="panel loading">{error ? <>It did not load. <button type="button" className="icon-btn" onClick={retry}>Retry</button></> : "loading…"}</div> : <>
        <form key={kind} className="try-main" onSubmit={(e) => { e.preventDefault(); go(); }}>
          <div className="panel">
            <h4>The chip</h4>
            <p className="dim small">{i2c(shown?.summary)}</p>
            <div className="params">
              {other ? <>
                {Object.entries({ ...draft.project.settings }).map(([k, v]) => <Text key={k} label={named(k)} title={shown?.about[k]} value={shownAs(k, v)} onChange={(s) => edit((d) => { d.project.settings[k] = typed(k, v, s); })} />)}
                {Object.entries({ ...draft.project.pins }).map(([k, v]) => <Text key={k} label={`Pin of ${k}`} title={shown?.about[k]} value={String(v)} onChange={(s) => edit((d) => { d.project.pins[k] = number(s); })} />)}
                <Text label="Clock, in Hz" value={String(draft.project.clock_hz)} onChange={(v) => edit((d) => { d.project.clock_hz = number(v); })} />
                {files && "contents.bin" in files && <>
                  <Text label="Data from address" value={draft.from} onChange={(v) => edit((d) => { d.from = v; })} />
                  <label className="wide"><span>Its data, in hex</span>
                    <textarea aria-label="Its data, in hex" rows={draft.data.length > 150 ? 6 : 2} spellCheck={false} value={draft.data} onChange={(e) => edit((d) => { d.data = e.target.value; })} /></label>
                  <p className="wide small mono dim try-ascii">{ascii(draft.data) || "no data"}
                    <button type="button" className="icon-btn" onClick={() => dataInput.current?.click()}>Use a file…</button></p></>}
              </> : eeprom ? <>
                <Text label="Answers at address" value={hex2(draft.project.settings.address)} onChange={(v) => edit((d) => { d.project.settings.address = number(v, 16); })} />
                <Text label="Data from address" value={draft.from} onChange={(v) => edit((d) => { d.from = v; })} />
                <label className="wide"><span>Its data, in hex</span>
                  <textarea aria-label="Its data, in hex" rows={draft.data.length > 150 ? 6 : 2} spellCheck={false} value={draft.data} onChange={(e) => edit((d) => { d.data = e.target.value; })} /></label>
                <p className="wide small mono dim try-ascii">{ascii(draft.data) || "no data"}
                  <button type="button" className="icon-btn" onClick={() => dataInput.current?.click()}>Use a file…</button></p>
              </> : <>
                <Text label="Pin" value={String(draft.project.pins.tx)} onChange={(v) => edit((d) => { d.project.pins.tx = number(v); })} />
                <Text label="Clock, in Hz" value={String(draft.project.clock_hz)} onChange={(v) => edit((d) => { d.project.clock_hz = number(v); })} />
              </>}
            </div>
          </div>
          <div className="panel">
            <h4>The other end</h4>
            <p className="dim small">{other ? <span className="try-first-up">{i2c(shown?.report.peer.other_end)}</span> : eeprom ? "A controller on the bus. It asks at its own idea of the address." : "A receiver. The chip's host gives the program the bytes to send."}</p>
            <div className="params">
              {other ? Object.entries({ ...draft.peer }).filter(([k]) => !APART.has(k)).map(([k, v]) =>
                <Text key={k} label={named(k)} value={shownAs(k, v)} onChange={(s) => edit((d) => { d.peer[k] = typed(k, v, s); })} />)
              : eeprom ? <>
                <Text label="Asks at address" value={hex2(asked)} onChange={(v) => edit((d) => { d.peer.steps.forEach((s: any) => { if (asksTarget(s)) s.address = number(v, 16); }); })} />
                <label><span>Bus</span><select aria-label="Bus" value={draft.peer.mode} onChange={(e) => edit((d) => { d.peer.mode = e.target.value; })}>
                  <option value="fast">Fast mode, 400 kHz</option><option value="standard">Standard mode, 100 kHz</option></select></label>
              </> : <Text label="Receives at, baud" value={String(draft.peer.baud)} onChange={(v) => edit((d) => { d.peer.baud = number(v); })} />}
            </div>
          </div>
          {draft.own && <div className="panel try-own">
            <h4>{draft.own.name === "table.json" ? "The signal" : "The contract"}</h4>
            <p className="dim small">{draft.own.name === "table.json" ? <>Pulses, and the order in which a word becomes them. <a href={`${DOCS}18-PROTOCOLS-AS-DATA.md#what-a-table-can-say`}>What a table can say</a></>
              : <>What each side of the bus owes the other. <a href={`${DOCS}28-CONTRACTS.md`}>Contracts</a></>}</p>
            <textarea aria-label={`${draft.own.name}, the definition`} rows={16} spellCheck={false} value={draft.own.text} onChange={(e) => edit((d) => { d.own!.text = e.target.value; })} />
          </div>}
          <div className="try-steps">
            <TableBox label="What the other end does, expects and sees" stack>
              <table>
                <thead><tr><th>Step</th><th>{other ? "What happens" : eeprom ? "On the bus" : "Send"}</th><th>Has to see</th><th>Saw</th></tr></thead>
                <tbody>{other && steps.map((s, i) => {
                  const seen = current ? shown!.report.peer.steps[i] : undefined, obj = typeof s.expect === "object";
                  const put = (k: string, s2: string) => edit((d) => { const e = d.peer.steps[i]; if (k in e) e[k] = typed(k, e[k], s2); });
                  return (
                    <tr key={i} className={(seen?.mismatch ? "wrong " : "") + (picked === i ? "on" : "")}>
                      <td><button type="button" className="icon-btn" aria-pressed={picked === i} disabled={!seen} aria-label={`Show step ${i + 1} on the wire`}
                        onClick={() => setPicked(picked === i ? null : i)}>{i + 1}</button></td>
                      <td><div className="try-fields"><span className="mono">{String(s.do ?? "send").replace(/-/g, " ")}</span>
                        {Object.keys(s).filter((k) => k !== "do" && k !== "expect").map((k) => <label key={k}><span>{named(k)}</span>
                          <Plain label={`Step ${i + 1}, ${named(k)}`} value={shownAs(k, s[k])} onChange={(v) => put(k, v)} /></label>)}</div></td>
                      <td data-label="has to see">{"expect" in s && (obj ? <div className="try-fields">{Object.keys(s.expect).map((k) => <label key={k}><span>{k === "acks" ? "ACK or NACK" : named(k)}</span>
                          <Plain label={`Step ${i + 1}, expected ${named(k)}`} value={String(s.expect[k])} onChange={(v) => edit((d) => { d.peer.steps[i].expect[k] = v; })} /></label>)}</div>
                        : <Plain label={`Step ${i + 1}, expected`} empty="nothing" value={s.expect} onChange={(v) => put("expect", v)} />)}</td>
                      <td data-label="saw" className="mono">{!seen ? <span className="dim">–</span> : <>{seen.acks && <span className="dim">{acks(seen.acks)} </span>}
                        {seen.received || (!seen.acks && "expect" in s ? "nothing" : "")}</>}</td>
                    </tr>);
                })}{!other && steps.map((s, i) => {
                  const seen = current ? shown!.report.peer.steps[i] : undefined;
                  const sent = eeprom ? (s.do === "write" ? "data" : null) : "send";
                  return (
                    <tr key={i} className={(seen?.mismatch ? "wrong " : "") + (picked === i ? "on" : "")}>
                      <td><button type="button" className="icon-btn" aria-pressed={picked === i} disabled={!seen} aria-label={`Show step ${i + 1} on the wire`}
                        onClick={() => setPicked(picked === i ? null : i)}>{i + 1}</button></td>
                      <td>{eeprom && <span className="mono">{hex2(s.address)} {words(s)}</span>}
                        {sent && <input aria-label={`Step ${i + 1}, bytes to ${eeprom ? "write" : "send"}`} spellCheck={false} value={s[sent]}
                          onChange={(e) => edit((d) => { d.peer.steps[i][sent] = e.target.value; })} />}</td>
                      <td data-label="has to see">{eeprom && <span className="mono dim">{acks(s.expect.acks)}</span>}
                        {(!eeprom || "data" in s.expect) && <input aria-label={`Step ${i + 1}, expected bytes`} spellCheck={false} value={eeprom ? s.expect.data : s.expect}
                          onChange={(e) => edit((d) => { if (eeprom) d.peer.steps[i].expect.data = e.target.value; else d.peer.steps[i].expect = e.target.value; })} />}</td>
                      <td data-label="saw" className="mono">{!seen ? <span className="dim">–</span> : <>
                        {eeprom && <span className="dim">{acks(seen.acks ?? "")} </span>}{seen.received ?? ""}{!eeprom && !seen.received && "nothing"}</>}</td>
                    </tr>);
                })}{(draft.peer.memory_after ?? []).map((m: any, i: number) => {
                  const read = current ? shown!.report.peer.host_reads?.[i] : undefined;
                  return (
                    <tr key={"m" + i} className={read && read.read !== read.expected ? "wrong" : ""}>
                      <td className="dim small">after</td><td className="mono">the chip's memory from {m.offset}</td>
                      <td data-label="has to be"><input aria-label={`Expected memory from ${m.offset}`} spellCheck={false} value={m.data}
                        onChange={(e) => edit((d) => { d.peer.memory_after[i].data = e.target.value; })} /></td>
                      <td data-label="is" className="mono">{read?.read ?? <span className="dim">–</span>}</td>
                    </tr>);
                })}</tbody>
              </table>
            </TableBox>
          </div>
          <div className="try-do">
            {/* keys: one element made over from Stop to Run would submit the form with the click that stopped it */}
            {busy ? <button key="stop" type="button" className="run-btn" onClick={() => cancel()}>Stop</button> : <button key="run" type="submit" className="run-btn">Run it</button>}
            <button type="button" className="icon-btn" disabled={!!busy || !current} onClick={save}>Download the project</button>
            <button type="button" className="icon-btn" disabled={!!busy} onClick={() => fileInput.current?.click()}>Open a project…</button>
            {inputs !== stockInputs && <button type="button" className="icon-btn" disabled={!!busy} onClick={() => {
              setDrafts(({ [kind]: _, ...d }) => d); setShown(({ [kind]: _, ...d }) => d); setRefused(null); setPicked(null); setNote(null);
            }}>Reset</button>}
            <input ref={fileInput} type="file" accept=".esc" hidden aria-label="A project file" onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) open(f); }} />
            <input ref={dataInput} type="file" hidden aria-label="A file for the memory" onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) load(f); }} />
          </div>
        </form>

        <div className="panel try-result" aria-live="polite" aria-busy={!!busy}>
          {busy ? <p className="result">{busy === "Loading Python…" && status !== "ready" ? status : busy}</p>
            : problem ? <div className="fault"><b>{problem.field ?? problem.code}</b><p>{problem.message}
                {problem.expected !== undefined && <>. It has to be {String(problem.expected)}</>}{problem.actual !== undefined && <>, and it is {String(problem.actual)}</>}</p>
                {problem.next && <p>{problem.next}</p>}</div>
            : !current ? <p className="result">Changed. Run it to see what the other end sees now.</p>
            : miss ? <div className="fault"><b>{miss.step ? `Step ${miss.step}, ` : ""}{miss.what}: expected {ack(miss, miss.expected)}, found {ack(miss, miss.actual)}</b>
                {miss.us !== undefined && <span>{miss.us.toFixed(2)} µs</span>}{miss.next && <p>{miss.next.replace(/\s*\(esc .*\)$/, "").replace(/^t/, "T")}.</p>}</div>
            : <p className="result">{steps.length} of {steps.length} steps as expected.</p>}
          {note && !busy && <p className={"small" + (note.bad ? " bad" : "")}>{note.text}</p>}
          {current && !busy && <div className="try-pills">
            <span>Timing <b className={"pill " + (shown!.report.timing.status === "CHECKED" ? "ok" : "bad")}>{shown!.report.timing.status === "CHECKED" ? "on time for any input" : "not established"}</b></span>
            <span>Second checker <b className={"pill " + (shown!.report.admission.status === "ADMITTED" ? "ok" : "")}>{ADMISSION[shown!.report.admission.status]}</b></span>
            <span>Other end <b className={"pill " + (miss ? "bad" : "ok")}>{miss ? "saw something else" : "saw what it has to"}</b></span>
            <span>Board <b className="pill">not run</b></span>
          </div>}
          {shown && <Wire r={shown} step={picked} stale={!current} at={current ? miss?.us : undefined} />}
          {shown && <details>
            <summary>Details</summary>
            <dl className="try-dl">
              <dt>Other end</dt><dd>{shown.report.peer.other_end}</dd>
              <dt>Image</dt><dd className="mono">{shown.report.build.words} words, {shown.report.build.image_sha256.slice(0, 16)}</dd>
              <dt>Timing</dt><dd>{shown.report.timing.contexts.map((c) => `context ${c.context}: ${c.status}` + (c.min_lead_ticks != null ? `, every event ${c.min_lead_ticks} ticks ahead or more` : "") + (c.reason ? `, ${c.reason}` : "")).join("; ")}</dd>
              <dt>Second checker</dt><dd>{shown.report.admission.status}{shown.report.admission.reason && `: ${shown.report.admission.reason}`}</dd>
              {shown.report.peer.host_reads?.map((h) => [<dt key={h.offset}>Memory from {h.offset}</dt>, <dd key={h.offset + "d"} className="mono">{h.read}{h.read !== h.expected && `, expected ${h.expected}`}</dd>])}
              <dt>Made for</dt><dd>{shown.report.target.design}, instruction set {shown.report.target.isa}, at {shown.clock_hz / 1e6} MHz, by escapement {shown.tools.version}</dd>
              <dt>Limits</dt><dd>{shown.limits.join(" ")}</dd>
            </dl>
            <pre className="mono small">{shown.source.replace(/(\.tape .*\n?)+/, "; .tape: the 256 bytes of its data\n")}</pre>
          </details>}
          {shown && <Provenance of={live ? null : shown} live={!!live} />}
        </div>
      </>}
    </div>
  );
}

const ack = (m: Mismatch, v: unknown) => (m.what.startsWith("ack") ? { A: "ACK", N: "NACK" }[String(v)] : undefined) ?? String(v);
const acks = (s: string) => s.split("").map((c) => (c === "A" ? "ACK" : "NACK")).join(" ").replace(/(ACK )+ACK$/, (m) => `${m.split(" ").length} × ACK`);

const Plain = ({ label, value, empty, onChange }: { label: string; value: string; empty?: string; onChange: (v: string) => void }) => {
  const [text, setText] = useState(value);
  const means = [text, hex2(number(text, 16)), String(number(text))];
  return <input aria-label={label} placeholder={empty} spellCheck={false} value={means.includes(value) ? text : value} onBlur={() => setText(value)}
    onChange={(e) => { setText(e.target.value); onChange(e.target.value); }} />;
};

/** A field that keeps what was typed for as long as it means the value: 0x5 on the way to 0x52. */
function Text({ label, title, value, onChange }: { label: string; title?: string; value: string; onChange: (v: string) => void }) {
  const [text, setText] = useState(value);
  const means = [text, hex2(number(text, 16)), String(number(text))];
  return <label title={title}><span>{label}</span><input value={means.includes(value) ? text : value} spellCheck={false}
    onBlur={() => setText(value)} onChange={(e) => { setText(e.target.value); onChange(e.target.value); }} /></label>;
}

/** The levels on the wires: the whole run, or one step, with the place where the first difference is. */
function Wire({ r, step, stale, at }: { r: Result; step: number | null; stale: boolean; at?: number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const theme = useThemeTick();
  const ROW = 40, H = 14 + r.lines.length * ROW + 20, us = (t: number) => (t * 1e6) / r.clock_hz;
  const s = step !== null ? r.report.peer.steps[step] : undefined;
  const a = s ? s.from_us : 0, b = s ? s.to_us : us(r.ticks);
  const draw = () => {
    const cv = ref.current;
    if (!cv) return;
    const { g, w, h } = fit(cv, H);
    const L = 44, R = w - 8, x = (u: number) => L + ((u - a) / (b - a)) * (R - L), mono = css("--font-mono");
    g.clearRect(0, 0, w, h);
    g.globalAlpha = stale ? 0.4 : 1;
    r.lines.forEach((line, i) => {
      const hi = 14 + i * ROW + 5, lo = hi + ROW - 16;
      g.fillStyle = css("--fg-3"); g.font = "500 11px " + mono; g.textBaseline = "middle"; g.textAlign = "left";
      g.fillText(line.name.toUpperCase(), 0, (hi + lo) / 2);
      g.save(); g.beginPath(); g.rect(L, 0, R - L, h); g.clip();
      g.strokeStyle = css(i ? "--c1" : "--c0"); g.lineWidth = b - a > 400 ? 1 : 2; g.beginPath();
      let y = line.edges[0][1] ? hi : lo;
      g.moveTo(x(0), y);
      for (const [t, v] of line.edges) { g.lineTo(x(us(t)), y); y = v ? hi : lo; g.lineTo(x(us(t)), y); }
      g.lineTo(x(us(r.ticks)), y);
      g.stroke(); g.restore();
    });
    g.globalAlpha = 1;
    if (at !== undefined && at >= a && at <= b) {
      const X = Math.round(x(at)) + 0.5;
      g.strokeStyle = g.fillStyle = css("--bad"); g.lineWidth = 1.5;
      g.beginPath(); g.moveTo(X, 8); g.lineTo(X, h - 18); g.stroke();
      g.beginPath(); g.moveTo(X - 6, 0); g.lineTo(X + 6, 0); g.lineTo(X, 9); g.fill();
    }
    g.fillStyle = css("--fg-3"); g.font = "500 10px " + mono; g.textBaseline = "alphabetic";
    g.textAlign = "left"; g.fillText(`${a.toFixed(1)} µs`, L, h - 3);
    g.textAlign = "right"; g.fillText(`${b.toFixed(1)} µs`, R, h - 3);
  };
  useEffect(draw, [r, step, stale, at, theme]);
  useResize(draw, [r, step, stale, at]);
  return <canvas ref={ref} role="img" style={{ width: "100%", height: H }}
    aria-label={`The levels of ${r.lines.map((l) => l.name.toUpperCase()).join(" and ")}, ${step === null ? "the whole run" : `step ${step + 1}`}`
      + (at !== undefined ? `. The first difference is at ${at.toFixed(2)} microseconds` : "")} />;
}
