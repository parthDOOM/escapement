import { useEffect, useRef, useState } from "react";
import { css, CTX_VARS, fit, useJson, useResize, useThemeTick } from "../lib/util";

/** test/microscope/figure.py --site: the die, the two memories, and one row per flip-flop or
 * latch: [x, y, key, control], x and y in um from the die's corner; key "0".."3" for the one
 * context that reached it, "s" for two or more, "-" for none; control 1 for a cell context 0
 * reached only through the control's tape write. */
type Data = {
  die_um: [number, number];
  macros: { ref: string; box: [number, number, number, number] }[];
  cycles: number; lanes: number; per_ctx: number;
  counts: Record<string, number>;
  cells: [number, number, string, number][];
};
type View = "scope" | "control";
const ROW = 3.78;

/** Which contexts can reach each flip-flop and latch, measured on the layout's own netlist. */
export default function Microscope() {
  const [d] = useJson<Data>("data/microscope.json");
  const ref = useRef<HTMLCanvasElement>(null);
  const [view, setView] = useState<View>("scope");
  const [only, setOnly] = useState<string | null>(null);
  const theme = useThemeTick();

  const draw = () => {
    const c = ref.current;
    if (!c || !d) return;
    const [W, H] = d.die_um;
    const width = c.parentElement!.clientWidth;
    c.style.width = width + "px";
    c.style.display = "block";
    const { g, w, h } = fit(c, Math.round((width * H) / W));
    const s = Math.min(w / W, h / H);
    const X = (x: number) => x * s, Y = (y: number) => h - y * s;
    g.clearRect(0, 0, w, h);
    const line = css("--line"), fg3 = css("--fg-3"), none = css("--bg-3"), shared = css("--fg-2");
    g.strokeStyle = line; g.lineWidth = 1;
    g.strokeRect(0.5, 0.5, w - 1, h - 1);
    g.font = "500 11px " + css("--font-mono"); g.textAlign = "center"; g.textBaseline = "middle";
    for (const m of d.macros) {
      const [x, y, mw, mh] = m.box;
      g.fillStyle = none; g.fillRect(X(x), Y(y + mh), mw * s, mh * s);
      g.strokeRect(X(x) + 0.5, Y(y + mh) + 0.5, mw * s - 1, mh * s - 1);
      g.fillStyle = fg3;
      g.fillText(m.ref.includes("1024") ? "program store" : "tape", X(x + mw / 2), Y(y + mh / 2));
    }
    const colour = (k: string) => (k === "s" ? shared : k === "-" ? none : css(CTX_VARS[+k]));
    const px = Math.max(1.5, 2.2 * s);
    const paint = (keep: (r: [number, number, string, number]) => boolean, col: string) => {
      g.fillStyle = col;
      for (const r of d.cells) if (keep(r)) g.fillRect(X(r[0] + 1) - px / 2, Y(r[1] + ROW / 2) - px / 2, px, px);
    };
    if (view === "scope") {
      for (const k of ["-", "s", "0", "1", "2", "3"]) {
        const dim = only != null && k !== only;
        paint((r) => r[2] === k, dim ? none : colour(k));
      }
    } else {
      paint((r) => !r[3], none);
      paint((r) => !!r[3], css(CTX_VARS[0]));
    }
  };
  useEffect(draw, [d, view, only, theme]);
  useResize(draw, [d, view, only]);

  const n = (k: string) => (d?.counts[k] ?? 0).toLocaleString("en");
  const ctl = d ? d.cells.filter((r) => r[3]).length : 0;
  return (
    <figure className="panel">
      <div className="tabs small-tabs" role="tablist" aria-label="Which run">
        <button type="button" role="tab" className="tab" aria-selected={view === "scope"} onClick={() => setView("scope")}>
          inside the proof's scope</button>
        <button type="button" role="tab" className="tab" aria-selected={view === "control"} onClick={() => setView("control")}>
          the control</button>
      </div>
      <canvas ref={ref} aria-label="The die with every flip-flop and latch coloured by the contexts that reached it" />
      {view === "scope" ? (
        <div className="controls">
          {[0, 1, 2, 3].map((k) => (
            <button key={k} type="button" className="icon-btn" aria-pressed={only === String(k)}
              onClick={() => setOnly(only === String(k) ? null : String(k))}>
              <span style={{ color: `var(${CTX_VARS[k]})` }}>■</span> context {k} only ({n(String(k))})</button>
          ))}
          <span className="mono readout">■ two or more: {n("s")} · not reached: {n("-")}</span>
        </div>
      ) : (
        <div className="controls">
          <span className="mono readout"><span style={{ color: `var(${CTX_VARS[0]})` }}>■</span> reached by context 0
            only through its tape write: {ctl.toLocaleString("en")}</span>
        </div>
      )}
      <figcaption>
        {d ? <>{d.lanes} copies of the chip at once, simulated gate by gate on the netlist read back from the
          layout, for {d.cycles.toLocaleString("en")} clock cycles, every one of its {d.cells.length.toLocaleString("en")} flip-flops
          and latches compared with the first copy's. {4 * d.per_ctx} of the copies each change one bit of one
          context's program ({d.per_ctx} copies a context), and only where the host's reload rules allow, which is
          the non-interference proof's scope. A cell takes the colour of the context whose changes reached it, or
          grey if two or more contexts' changes did. The cells a context keeps to itself are scattered across the die among everyone else's: the four
          contexts are kept apart by the logic, not by where their cells are. The control breaks the scope on
          purpose, context 0 writing a tape word that contexts 1 and 2 read, and its colour appears in their
          cells.</> : "loading…"}
      </figcaption>
    </figure>
  );
}
