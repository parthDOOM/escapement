import { useEffect, useRef, useState } from "react";

/** A table wider than the screen scrolls inside its box: focusable, labelled, and saying so
 *  only while there is something to scroll to. `stack`: on a phone each row becomes a block,
 *  its cells one under the other (the head is then read out, not shown). */
export default function TableBox({ label, stack = false, panel = true, children }: {
  label: string; stack?: boolean; panel?: boolean; children: React.ReactNode;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [wide, setWide] = useState(false);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const look = () => setWide(el.scrollWidth > el.clientWidth + 1);
    look();
    const ro = new ResizeObserver(look);
    ro.observe(el);
    if (el.firstElementChild) ro.observe(el.firstElementChild);
    return () => ro.disconnect();
  }, []);
  return (
    <>
      <div ref={box} className={"table-box" + (panel ? " panel" : "") + (stack ? " stack" : "")}
        role="region" aria-label={label} tabIndex={wide ? 0 : undefined}>
        {children}
      </div>
      {wide && <p className="note scroll-hint" aria-hidden="true">Scroll sideways for the rest of the table.</p>}
    </>
  );
}
