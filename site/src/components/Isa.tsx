// Every instruction, with its encoding drawn bit by bit. Click bits to change the word and
// watch it decode; type an instruction to get its word (lib/encode.ts, or the Python assembler
// for a line with an expression in it).
import { Fragment, useMemo, useState } from "react";
import { asset, hex, useJson } from "../lib/util";
import { encode } from "../lib/encode";
import { loadPython, py, usePyStatus } from "../lib/py";
import SmoothHeight from "../lib/SmoothHeight";
import Tour, { type Step } from "./Tour";

type Op = { name: string; op: number; format: string; wait: boolean; fields: Record<string, [number, number]>;
  group: string; syntax: string; operands: string[]; effect: string; flags: string };
type IsaData = { version: string; opcodes: Op[] };

const REG = new Set(["rd", "rs", "ra", "rb"]);
const FIELD_COL: Record<string, string> = {
  rd: "--c0", rs: "--c1", ra: "--c0", rb: "--c1", imm: "--c2", code: "--c2", n: "--c2", target: "--c3",
  mask: "--c3", value: "--c1", oe: "--c2", level: "--c1", mode: "--c0", window: "--c2", pin: "--c3", dir: "--c0",
};
const GROUP_ORDER = ["Data", "Control", "Time and input", "Events", "Tape and capture", "Host mailboxes",
  "Line unit", "Bus timing monitor"];

function reservedMask(o: Op) {
  let used = 0;
  for (const [m, l] of Object.values(o.fields)) used |= ((2 ** (m - l + 1) - 1) * 2 ** l);
  return (0x00ffffff & ~used) >>> 0;
}
function field(w: number, [m, l]: [number, number]) {
  return Math.floor(w / 2 ** l) % 2 ** (m - l + 1);
}
function disasm(w: number, byOp: Map<number, Op>): [string, boolean] {
  const o = byOp.get(w >>> 24);
  if (!o || (w & reservedMask(o)) >>> 0) return [`.word 0x${hex(w)}  ; ILLEGAL`, false];
  const parts = o.operands.map((n) => {
    const v = field(w, o.fields[n]);
    if (REG.has(n)) return "r" + v;
    if (n === "dir") return v ? "MSB" : "LSB";
    if (n === "mode") return v ? "ARRIVE" : "HOLD";
    if (["mask", "value", "oe", "level"].includes(n)) return "0x" + v.toString(16).padStart(2, "0");
    return String(v);
  });
  return [(o.name + " " + parts.join(", ")).trim(), true];
}
const code = (s: string) =>
  s.split(/(`[^`]+`)/).map((x, i) => (x.startsWith("`") ? <code key={i}>{x.slice(1, -1)}</code> : <Fragment key={i}>{x}</Fragment>));

export default function Isa() {
  const [isa, tableError] = useJson<IsaData>("data/isa.json");
  const [word, setWord] = useState<number>(0x28010101);
  const [line, setLine] = useState("EMIT 0x01, 0x01, 0x01");
  const [msg, setMsg] = useState("");
  const [made, setMade] = useState<{ word: number; n: number } | null>(null);
  const [busy, setBusy] = useState(false);
  const status = usePyStatus();
  const byOp = useMemo(() => new Map((isa?.opcodes || []).map((o) => [o.op, o])), [isa]);
  const groups = useMemo(() => {
    const g = new Map<string, Op[]>();
    GROUP_ORDER.forEach((k) => g.set(k, []));
    (isa?.opcodes || []).forEach((o) => { if (!g.has(o.group)) g.set(o.group, []); g.get(o.group)!.push(o); });
    return [...g.entries()].filter(([, v]) => v.length);
  }, [isa]);
  if (!isa) return <div className="panel">{tableError ? "The instruction table could not be loaded." : "Loading the instruction table…"}</div>;

  const cur = byOp.get(word >>> 24);
  const [dis, validEncoding] = disasm(word, byOp);
  const needsSpan = validEncoding && cur?.format === "B" && field(word, cur.fields.target) >= 256;
  const res = cur ? reservedMask(cur) : 0x00ffffff;
  const owner = (b: number): [string, string] | null => {
    if (b >= 24) return ["opcode", "--brass"];
    if (!cur) return null;
    for (const [n, [m, l]] of Object.entries(cur.fields)) if (b <= m && b >= l) return [n, FIELD_COL[n] || "--m1"];
    return null;
  };
  const pick = (o: Op) => {
    const next = (o.op * 2 ** 24) >>> 0;
    setWord(next);
    setLine(disasm(next, byOp)[0]);
    setMsg("");
  };
  const done = (w: number) => {
    setWord(w);
    setMsg("");
    setMade((m) => ({ word: w, n: (m?.n ?? 0) + 1 }));
  };
  const assemble = async (text = line) => {
    setMade(null);
    const here = encode(text, isa.opcodes);
    if (here) {
      if ("word" in here) done(here.word); else setMsg(here.error);
      return;
    }
    setMsg("");
    setBusy(true);
    try {
      await loadPython();
      const r = await py.encode(text);
      if (r.ok) done(parseInt(r.word, 16) >>> 0);
      else setMsg(r.error);
    } catch (e) {
      setMsg(String(e).replace(/^(Error: )+/i, ""));
    } finally {
      setBusy(false);
    }
  };

  // the guided walk (components/Tour.tsx): one EMIT word, a bit of it changed, then a word written by hand
  const show = (w: number) => { setWord(w); setLine(disasm(w, byOp)[0]); setMsg(""); };
  const TOUR: Step[] = [
    { at: "list", title: "Pick an instruction",
      text: <p>All {isa.opcodes.length} are here, grouped by what they work on. The underlined ones can wait: they
        hold their place in the program until they can finish. This walk uses <code>EMIT</code>, which asks for a pin
        to change at the deadline.</p> },
    { at: "head", title: "What it does",
      text: <p>The name comes first, then the operands it takes. Under it is what the instruction does, and any flags
        it sets.</p> },
    { at: "bits", title: "The word itself",
      text: <><p>Every instruction is 32 bits. The first eight are the opcode, which says which instruction it is.
        Each other colour is one operand.</p><p>For <code>EMIT</code>, the mask picks the pins, the value sets their
        level, and oe says which of them the chip drives. Here pin 0 goes high.</p></> },
    { at: "bits", title: "Change a bit",
      text: <p>Every bit is a button. Bit 9 is the value for pin 1, bit 1 drives it and bit 17 adds it to the mask, so
        turning those three on makes pin 1 go high as well.</p>,
      act: { label: "Add pin 1", run: () => show(0x28030303) } },
    { at: "word", title: "Read it back",
      text: <p>The same word in hexadecimal, with the instruction it stands for. You can type a word from a program
        image here to see what it says.</p> },
    { at: "word", title: "Words that mean nothing",
      text: <p>Not every word is an instruction. All zeros and all ones are left out on purpose, and the chip stops the
        program with a fault if it meets one.</p>,
      act: { label: "Clear every bit", run: () => setWord(0) } },
    { at: "assemble", title: "Write your own",
      text: <p>Type an instruction and press assemble. A tick and the word appear beside the button, and the bits above
        change to match.</p>,
      act: { label: "Assemble MOVI r0, 0x4948", run: () => { setLine("MOVI r0, 0x4948"); assemble("MOVI r0, 0x4948"); } } },
    { at: "bits", title: "Your word",
      text: <><p>The word ends in 4948: the codes of the letters H and I.</p><p>To run whole
        programs, go to the <a href={asset("#play")}>playground</a>. The guide there sends these two letters down a wire.</p></> },
  ];

  return (
    <div className="isa-tool" data-tour-root>
    <Tour about="the instruction explorer" steps={TOUR} onStart={() => show(0x28010101)} />
    <div className="isa">
      <div className="isa-list panel" data-tour="list">
        {groups.map(([g, ops]) => (
          <div key={g} className="isa-group">
            <h3 className="isa-group">{g}</h3>
            <div className="chips">
              {ops.map((o) => (
                <button key={o.name} type="button" className={"chip" + (o === cur ? " on" : "") + (o.wait ? " wait" : "")}
                  aria-pressed={o === cur} onClick={() => pick(o)} title={o.syntax}>
                  {o.name}
                </button>
              ))}
            </div>
          </div>
        ))}
        <p className="dim small">Underlined: wait-class. A stalled instruction keeps its PC and retries every
          four ticks. Paired HALT retries every two.</p>
      </div>
      <SmoothHeight>
      <div className="isa-detail panel">
        <div className="isa-what" data-tour="head">
        <div className="isa-head">
          <h3 className="mono">{cur?.syntax ?? "Unlisted opcode"}</h3>
          <span className="pill">op 0x{hex(word >>> 24, 2)}</span>
          {cur && <span className="pill">format {cur.format}</span>}
          {cur?.wait && <span className="pill warn">wait-class</span>}
        </div>
        {cur && <p>{code(cur.effect)}</p>}
        {cur?.flags && <p className="dim small">Flags: {cur.flags}</p>}
        </div>

        <div className="isa-word" data-tour="bits">
        <div className="bits" role="group" aria-label="Instruction word, bit 31 to bit 0">
          {Array.from({ length: 32 }, (_, i) => 31 - i).map((b) => {
            const v = field(word, [b, b]);
            const own = owner(b);
            const reserved = b < 24 && ((res >>> b) & 1) === 1;
            return (
              <button key={b} type="button" className={"bit" + (reserved ? " res" : "") + (b % 8 === 0 ? " byte" : "")}
                style={own ? { ["--f" as string]: `var(${own[1]})` } : undefined}
                aria-label={`bit ${b}${own ? ", " + own[0] : reserved ? ", reserved" : ""}: ${v}`}
                onClick={() => setWord((previous) => (previous ^ 2 ** b) >>> 0)}>
                <span className="bn">{b}</span>
                <span className="bv">{v}</span>
              </button>
            );
          })}
        </div>
        <div className="bit-key">
          <span><i style={{ background: "var(--brass)" }} />opcode [31:24]</span>
          {cur && Object.entries(cur.fields).map(([n, [m, l]]) => (
            <span key={n}><i style={{ background: `var(${FIELD_COL[n] || "--m1"})` }} />{n} [{m}{m !== l ? ":" + l : ""}] = {field(word, [m, l])}</span>
          ))}
          <span><i className="hatch" />reserved, must be 0</span>
        </div>
        </div>
        <div className="decode" data-tour="word">
          <label>
            <span>word</span>
            <input className="mono" value={hex(word)} spellCheck={false} aria-label="Instruction word in hexadecimal"
              onChange={(e) => {
                const v = parseInt(e.target.value.replace(/[^0-9a-f]/gi, "").slice(-8) || "0", 16);
                setWord(v >>> 0);
              }} />
          </label>
          <p className={"mono decoded " + (validEncoding ? "" : "bad")}>{dis}</p>
        </div>
        {needsSpan && <p className="dim small">Branch targets 256–511 require a spanning context.</p>}
        <form className="encode" data-tour="assemble" onSubmit={(e) => { e.preventDefault(); assemble(); }}>
          <label>
            <span>assemble</span>
            <input className="mono" value={line} onChange={(e) => { setLine(e.target.value); setMsg(""); setMade(null); }} spellCheck={false}
              aria-label="One instruction to assemble" />
          </label>
          <button className="icon-btn" type="submit" disabled={busy}>{busy ? "assembling…" : "assemble"}</button>
          <span className="encode-say small" role="status">
            {busy ? <span className="dim">{status === "ready" ? "Working…" : status}</span>
              : msg ? <span className="bad">{msg}</span>
              : made && made.word === word ? <span className="made" key={made.n}>✓ Assembled: {hex(made.word)}</span> : null}
          </span>
        </form>
      </div>
      </SmoothHeight>
    </div>
    </div>
  );
}
