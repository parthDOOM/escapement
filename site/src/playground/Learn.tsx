// Record it, speak it: a recording in, its protocol learned (sw/esclearn), firmware out
// that escert certifies and that sends a new message. The samples' results load from
// JSON; a dropped file or new words start the real tools in the Python worker.
import { useMemo, useRef, useState } from "react";
import { fmtTime, useJson } from "../lib/util";
import { loadPython, py, usePyStatus } from "../lib/py";
import Tour, { type Step } from "../components/Tour";

type Sample = { id: string; title: string; blurb: string; pin: number; send: string };
type Pair = [number, number | null];
type Result =
  | { ok: true; summary: string[]; channels: string[]; pin: number; coding: string; frames: number;
      other: number; words: string[]; filled: boolean; carrier: boolean; table: string; asm: string;
      image_words: number; cert: { status: string; min_lead: number | null }; rec: Pair[];
      gen: Pair[] | null; decoded: string[]; sent_ok: boolean; clk_khz: number;
      check?: { ok: boolean; worst_rel: number; fails: string[] } }
  | { ok: false; error: string; channels?: string[]; pin?: number };

const MINE = "file";

function b64(buf: ArrayBuffer): string {
  const bytes = new Uint8Array(buf);
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

// One frame as the model sees it: marks (away from idle; with a carrier, bursts) and spaces.
function Lane({ frame, span, carrier, label }: { frame: Pair[]; span: number; carrier: boolean; label: string }) {
  const W = 1000, H = 34, hi = 6, lo = 28;
  let t = 0, d = `M0 ${lo}`;
  const marks: [number, number][] = [];
  for (const [m, s] of frame) {
    const a = (t / span) * W, b = ((t + m) / span) * W;
    d += ` L${a.toFixed(1)} ${lo} L${a.toFixed(1)} ${hi} L${b.toFixed(1)} ${hi} L${b.toFixed(1)} ${lo}`;
    marks.push([a, b]);
    t += m + (s ?? 0);
  }
  d += ` L${W} ${lo}`;
  return (
    <div className="lane">
      <span className="lane-label mono">{label}</span>
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label={label}>
        {marks.map(([a, b], i) => (
          <rect key={i} x={a} y={hi} width={Math.max(0.5, b - a)} height={lo - hi}
            className={carrier ? "burst carrier" : "burst"} />
        ))}
        <path d={d} className="trace" vectorEffect="non-scaling-stroke" />
      </svg>
    </div>
  );
}

const total = (f: Pair[]) => f.reduce((a, [m, s]) => a + m + (s ?? 0), 0);

export default function Learn() {
  const [samples, indexError, retryIndex] = useJson<Sample[]>("data/learn/index.json");
  const [sid, setSid] = useState("nec");
  const sample = samples?.find((s) => s.id === sid);
  const [stock, stockError, retryStock] = useJson<Result>(sid === MINE ? null : `data/learn/${sid}.json`);
  const [live, setLive] = useState<Result | null>(null);
  const [send, setSend] = useState<Record<string, string>>({});
  const [file, setFile] = useState<File | null>(null);
  const [pin, setPin] = useState(0);
  const [busy, setBusy] = useState(false);
  const request = useRef(0);
  const status = usePyStatus();
  const ready = status === "ready";

  const res = live ?? stock;
  const words = send[sid] ?? (sample?.send || "");

  const select = (id: string) => {
    if (id === sid) return;
    request.current++;
    setSid(id);
    setLive(null);
    setBusy(false);
    if (id === MINE) setFile(null);
  };
  const go = async (source: string | File, p: number, w: string) => {
    const id = ++request.current;
    setBusy(true);
    try {
      if (typeof source !== "string" && !/\.(sr|vcd|json)$/.test(source.name)) {
        throw new Error("Choose a .sr, .vcd or .json recording.");
      }
      if (typeof source !== "string" && source.size > 4 * 1024 * 1024) {
        throw new Error("Choose a recording of at most 4 MB.");
      }
      const data = typeof source === "string" ? "" : b64(await source.arrayBuffer());
      if (id !== request.current) return;
      await loadPython();
      if (id !== request.current) return;
      const r: Result = await py.learn(typeof source === "string" ? source : source.name, p, w, data);
      if (id !== request.current) return;
      setLive(r);
      if (typeof source !== "string" && r.pin != null) setPin(r.pin);
    } catch (e) {
      if (id === request.current) setLive({ ok: false, error: String(e) });
    } finally {
      if (id === request.current) setBusy(false);
    }
  };
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (busy) return;
    if (sid === MINE) { if (file) go(file, pin, words); }
    else if (sample) go(sid, sample.pin, words);
  };
  const pick = (f: File | undefined) => {
    if (!f) return;
    setFile(f);
    setLive(null);
    setPin(-1);
    setSend((s) => ({ ...s, [MINE]: "" }));
    go(f, -1, "");                           // the channel with the most edges
  };

  const ok = res && res.ok ? res : null;
  const span = useMemo(() => (ok ? Math.max(total(ok.rec), ok.gen ? total(ok.gen) : 0) : 1), [ok]);
  const frames = ok ? ok.summary.filter((l) => l.startsWith("frame ")) : [];
  const found = ok ? ok.summary.filter((l) => !l.startsWith("frame ")) : [];

  // the guided walk (components/Tour.tsx), on the NEC remote
  const TOUR: Step[] = [
    { at: "pick", title: "Start from a recording",
      text: <p>Each of these is a real transmitter, recorded by other people with a logic analyser. The last one takes
        a recording of your own. This walk uses the NEC remote.</p> },
    { at: "found", title: "What the tools worked out",
      text: <p>Nobody told them the protocol. They found that a message opens with a long mark, that the length of the
        gap after a mark tells a 0 from a 1, and that byte 3 is byte 2 inverted.</p> },
    { at: "table", title: "The protocol as a table",
      text: <p>From this table comes firmware that makes the chip speak the protocol. The label is its timing
        certificate. Open the last line to read the program.</p> },
    { at: "send", title: "Say something new",
      text: <p>Type a message in hex. 42ff00 is a command that no button on this remote sends, and the check byte is
        filled in for you. The first run has to download the tools, so give it a moment.</p>,
      act: { label: "Build and send", run: () => { if (sample) go(sid, sample.pin, words); } } },
    { at: "wave", title: "Compare the two",
      text: <p>The recorded signal is above, and what the chip sends is below. The page decodes the second one again to
        check that it says what you typed.</p> },
  ];

  return (
    <div className="learn" data-tour-root>
      <Tour about="protocols from a recording" steps={TOUR} onStart={() => select("nec")} />
      <div className="tabs" role="tablist" aria-label="Recording" data-tour="pick">
        {(samples || []).map((s) => (
          <button key={s.id} type="button" role="tab" className="tab" aria-selected={s.id === sid}
            onClick={() => select(s.id)}>{s.title}</button>
        ))}
        <button type="button" role="tab" className="tab" aria-selected={sid === MINE}
          onClick={() => select(MINE)}>Your recording</button>
        {indexError && <button type="button" className="icon-btn" onClick={retryIndex}>{indexError}. Retry</button>}
      </div>

      <div className="learn-grid">
        <div className="panel learn-side">
          {sid === MINE ? (
            <>
              <h3>Your recording</h3>
              <p className="dim small">A sigrok session (.sr, saved from PulseView), a VCD, or a capture from the
                chip. It stays in your browser: the tools run here.</p>
              <label className="drop">
                <input type="file" accept=".sr,.vcd,.json" onChange={(e) => pick(e.target.files?.[0])} />
                <span>{file ? file.name : "Choose a file"}</span>
              </label>
              {res?.channels && res.channels.length > 1 && (
                <label className="chan small">
                  <span className="dim">channel</span>
                  <select value={pin} onChange={(e) => { const p = +e.target.value; setPin(p); if (file) go(file, p, words); }}>
                    {res.channels.map((c, i) => <option key={i} value={i}>{i}: {c}</option>)}
                  </select>
                </label>
              )}
            </>
          ) : (
            <>
              <h3>{sample?.title}</h3>
              <p className="dim small">{sample?.blurb}</p>
            </>
          )}

          {ok && (
            <div data-tour="found">
              <h4>What it found</h4>
              <ul className="found mono">
                {found.map((l, i) => <li key={i}>{l}</li>)}
                {frames.slice(0, 4).map((l, i) => <li key={"f" + i}>{l}</li>)}
                {frames.length > 4 && <li className="dim">… {ok.frames} frames read{ok.other ? `, ${ok.other} of another shape` : ""}</li>}
              </ul>
            </div>
          )}

          {(sid !== MINE || file) && (
            <form className="send" data-tour="send" onSubmit={submit}>
              <label>
                <span>send (hex words, as printed)</span>
                <input value={words} spellCheck={false} placeholder="the first recorded frame"
                  onChange={(e) => { setSend((s) => ({ ...s, [sid]: e.target.value })); if (status === "idle") loadPython().catch(() => {}); }} />
              </label>
              <button type="submit" className="run-btn" disabled={busy || (sid !== MINE && !sample)}>
                {busy ? (ready ? "working…" : "loading…") : "Build and send"}
              </button>
            </form>
          )}

          <div className="pg-status mono" aria-live="polite">
            {busy ? <span>{ready ? "Learning, building, certifying, simulating…" : "Preparing the recording and tools…"}</span>
              : res && !res.ok ? <span className="bad">{res.error}</span>
              : ok ? <span className={ok.sent_ok ? "ok" : "bad"}>
                  Sent {ok.words.map((w) => "0x" + w).join(" ")}{ok.filled ? " (check fields filled in)" : ""}:{" "}
                  {ok.sent_ok ? "the simulator's output decodes back to it." : "the output did not decode back."}
                </span>
              : <span className="dim">Pick a recording.</span>}
          </div>
        </div>

        <div className="panel learn-table" data-tour="table">
          <div className="learn-head">
            <h4>Timing table</h4>
            {ok && <span className={"pill " + (ok.cert.status === "CHECKED" ? "ok" : "bad")}
              title="escert's certificate for the simulated image at this clock">
              {ok.cert.status} at {ok.clk_khz / 1000} MHz{ok.cert.min_lead === null ? "" : `, lead ≥ ${ok.cert.min_lead}`}</span>}
          </div>
          {ok ? <pre className="yaml mono">{ok.table}</pre> : <div className="loading" style={{ minHeight: 240 }}>{stockError
            ? <button type="button" className="icon-btn" onClick={retryStock}>{stockError}. Retry</button>
            : busy || (!res && sid !== MINE) ? "loading…" : ""}</div>}
          {ok && (
            <details>
              <summary className="small">Generated firmware, {ok.image_words} of 256 words</summary>
              {ok.clk_khz !== 25000 && <p className="dim small">This run assembled with <code>CLK_KHZ={ok.clk_khz}</code>.</p>}
              <pre className="yaml mono">{ok.asm}</pre>
            </details>
          )}
        </div>
      </div>

      {ok && (
        <div className="panel learn-wave" data-tour="wave">
          <Lane frame={ok.rec} span={span} carrier={ok.carrier} label="recorded" />
          {ok.gen && <Lane frame={ok.gen} span={span} carrier={ok.carrier} label="sent" />}
          <p className="dim small">
            One frame, {fmtTime(span)}: the first the model reads in the recording, and the frame the generated
            firmware sends on the simulator ({ok.clk_khz === 25000 ? "at 25 MHz" : `at ${ok.clk_khz / 1000} MHz, rescaled`}).
            {ok.carrier ? " Each mark is a burst of carrier pulses." : ""}
            {ok.check ? (ok.check.ok ? " Every mark and space it sends lies within the lengths the recording shows for that symbol."
              : " " + ok.check.fails.join("; ")) : ""}
          </p>
        </div>
      )}
    </div>
  );
}
