// "Show me how": a walk through a tool that works the real controls. Each step rings one part
// of the tool and says what it is for; some steps offer to press the button for you. The page
// stays live underneath, so a reader can also do the step by hand.
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { reduced } from "../lib/util";

export type Step = {
  /** the part of the tool to ring: its data-tour name */
  at: string;
  title: string;
  text: React.ReactNode;
  /** a step the tour can do for the reader */
  act?: { label: string; run: () => void };
};

const CARD_W = 340, GAP = 14, EDGE = 12, NARROW = 760;

export default function Tour({ about, steps, onStart }: { about: string; steps: Step[]; onStart?: () => void }) {
  const [k, setK] = useState<number | null>(null);
  const [acted, setActed] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const card = useRef<HTMLDivElement>(null);
  const ring = useRef<HTMLDivElement>(null);
  const step = k === null ? null : steps[k];

  const part = useCallback((name: string) =>
    button.current?.closest("[data-tour-root]")?.querySelector<HTMLElement>(`[data-tour="${name}"]`) ?? null, []);
  const close = useCallback(() => {
    setK(null);
    button.current?.focus({ preventScroll: true });
  }, []);
  const go = (n: number) => { setActed(false); setK(n); };

  // put the ring round the part and the card beside it, where there is room
  const place = useCallback(() => {
    const c = card.current, r = ring.current, el = step && part(step.at);
    if (!c || !r) return;
    r.hidden = !el;
    const vw = document.documentElement.clientWidth, vh = window.innerHeight;
    const narrow = vw < NARROW;
    c.classList.toggle("docked", narrow || !el);
    if (!el) return;
    const b = el.getBoundingClientRect();
    Object.assign(r.style, { left: `${b.left - 6}px`, top: `${b.top - 6}px`, width: `${b.width + 12}px`, height: `${b.height + 12}px` });
    if (narrow) { c.style.left = c.style.top = ""; return; }
    const h = c.offsetHeight, clampY = (y: number) => Math.max(EDGE, Math.min(y, vh - h - EDGE));
    const clampX = (x: number) => Math.max(EDGE, Math.min(x, vw - CARD_W - EDGE));
    let x: number, y: number;
    if (b.right + GAP + CARD_W + EDGE <= vw) { x = b.right + GAP; y = clampY(b.top); }
    else if (b.left - GAP - CARD_W >= EDGE) { x = b.left - GAP - CARD_W; y = clampY(b.top); }
    else if (b.bottom + GAP + h + EDGE <= vh) { x = clampX(b.left); y = b.bottom + GAP; }
    else if (b.top - GAP - h >= EDGE) { x = clampX(b.left); y = b.top - GAP - h; }
    else { x = clampX(b.right - CARD_W - GAP); y = clampY(vh); }
    c.style.left = `${x}px`;
    c.style.top = `${y}px`;
  }, [step, part]);

  // a new step: bring its part into view, then hand the keyboard and screen reader the card
  useEffect(() => {
    if (!step) return;
    const el = part(step.at);
    if (el) {
      const b = el.getBoundingClientRect(), vh = window.innerHeight;
      const room = document.documentElement.clientWidth < NARROW ? 100 : Math.max(110, (vh - b.height) / 2);
      window.scrollTo({ top: b.top + window.scrollY - room, behavior: reduced() ? "auto" : "smooth" });
    }
    card.current?.focus({ preventScroll: true });
  }, [step, part]);
  useLayoutEffect(() => {
    if (!step) return;
    place();
    const ro = new ResizeObserver(place);
    ro.observe(document.body);
    if (card.current) ro.observe(card.current);
    const el = part(step.at);
    if (el) ro.observe(el);
    addEventListener("scroll", place, { passive: true, capture: true });
    addEventListener("resize", place);
    return () => {
      ro.disconnect();
      removeEventListener("scroll", place, { capture: true });
      removeEventListener("resize", place);
    };
  }, [step, place, part]);
  const open = k !== null;
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") close(); };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [open, close]);

  const last = k === steps.length - 1;
  return (
    <>
      <button ref={button} type="button" className="tour-btn" aria-label={`Show me how to use ${about}`}
        onClick={() => { onStart?.(); go(0); }}>
        <span aria-hidden="true">i</span>Show me how
      </button>
      {step && k !== null && createPortal(
        <>
          <div ref={ring} className="tour-ring" aria-hidden="true" />
          <div ref={card} className="tour-card" role="dialog" aria-labelledby="tour-title" aria-describedby="tour-text" tabIndex={-1}
            onKeyDown={(e) => {
              if (e.key === "ArrowRight" && !last) go(k + 1);
              if (e.key === "ArrowLeft" && k > 0) go(k - 1);
            }}>
            <div className="tour-head">
              <h3 id="tour-title">{step.title}</h3>
              <button type="button" className="tour-x" onClick={close} aria-label="Close the guide">×</button>
            </div>
            <div id="tour-text" className="tour-text">{step.text}</div>
            {step.act && (
              <button type="button" className="run-btn" disabled={acted}
                onClick={() => { step.act!.run(); setActed(true); card.current?.focus({ preventScroll: true }); }}>
                {acted ? "Done, press Next" : step.act.label}
              </button>
            )}
            <div className="tour-foot">
              <span>{k + 1} of {steps.length}</span>
              {k > 0 && <button type="button" className="icon-btn" onClick={() => go(k - 1)}>Back</button>}
              <button type="button" className="icon-btn next" onClick={() => (last ? close() : go(k + 1))}>{last ? "Finish" : "Next"}</button>
            </div>
          </div>
        </>, document.body)}
    </>
  );
}
