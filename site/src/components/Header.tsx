import { useEffect, useRef, useState } from "react";
import { asset, isDark, scrollToSection, setTheme, useThemeTick } from "../lib/util";

export const SECTIONS = [
  ["try", "Try it"],
  ["time", "On time"],
  ["stop", "Takeover"],
  ["inside", "Inside"],
  ["play", "Playground"],
  ["proof", "Proof"],
  ["silicon", "Silicon"],
  ["use", "Use it"],
] as const;

type Sections = readonly (readonly [string, string])[];
export type Page = "chip" | "isa" | "silicon" | "fpga" | "watch";

// the site's pages, relative to its root (each page's esc-root meta says where that is)
const PAGES: readonly (readonly [Page, string, string])[] = [
  ["chip", "", "The chip"],
  ["isa", "isa/", "Instructions"],
  ["silicon", "silicon/", "Layout"],
  ["fpga", "fpga/", "On hardware"],
];

/** The sticky bar: the site's pages, and under them this page's own sections (tracked while
 *  scrolling). The wordmark goes to the chip's page. */
export default function Header({ sections = SECTIONS, page = "chip" }: { sections?: Sections; page?: Page } = {}) {
  useThemeTick();
  const [cur, setCur] = useState("");
  const strip = useRef<HTMLElement>(null);
  useEffect(() => {
    const followFragment = () => scrollToSection(location.hash.slice(1));
    followFragment();
    addEventListener("hashchange", followFragment);
    return () => removeEventListener("hashchange", followFragment);
  }, []);
  // The current section is the last one whose top has passed a line a third of the way
  // down the screen (below the sticky bar); at the very bottom it is the last section.
  useEffect(() => {
    let raf = 0;
    const update = () => {
      raf = 0;
      const line = Math.min(window.innerHeight * 0.33, 260);
      let id = "";
      for (const [sid] of sections) {
        const el = document.getElementById(sid);
        if (el && el.getBoundingClientRect().top <= line) id = sid;
      }
      const last = sections[sections.length - 1]?.[0];
      const atEnd = window.scrollY > 4 &&
        window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4;
      if (last && atEnd && document.getElementById(last)) id = last;
      setCur(id);
    };
    const onScroll = () => { if (!raf) raf = requestAnimationFrame(update); };
    update();
    addEventListener("scroll", onScroll, { passive: true });
    addEventListener("resize", onScroll);
    // sections below load lazily and change height; re-check when they do
    const ro = new ResizeObserver(onScroll);
    ro.observe(document.body);
    return () => {
      removeEventListener("scroll", onScroll);
      removeEventListener("resize", onScroll);
      ro.disconnect();
      cancelAnimationFrame(raf);
    };
  }, [sections]);
  // keep the current link visible in the scrolling nav on narrow screens. Only the nav
  // strip moves: scrollIntoView would also cancel a smooth scroll of the page under way.
  useEffect(() => {
    const nav = strip.current;
    if (!nav) return;
    if (!cur && window.scrollY <= 4) {
      nav.scrollLeft = 0;
      return;
    }
    const a = nav.querySelector<HTMLElement>(`a[href="#${cur}"]`);
    if (!a) return;
    const link = a.getBoundingClientRect(), bounds = nav.getBoundingClientRect();
    if (link.left < bounds.left) nav.scrollLeft += link.left - bounds.left - 8;
    else if (link.right > bounds.right) nav.scrollLeft += link.right - bounds.right + 8;
  }, [cur]);
  const dark = isDark();
  return (
    <header className="bar">
      <a className="skip" href="#top" onClick={(e) => {
        e.preventDefault();
        const m = document.getElementById("top");
        m?.setAttribute("tabindex", "-1");
        m?.focus();
      }}>Skip to content</a>
      <div className="wrap">
        <a className="mark" href={page === "chip" ? "#top" : asset("")}>
          Escapement
        </a>
        <nav className="pages" aria-label="Pages">
          {PAGES.map(([p, href, label]) => (
            <a key={p} aria-current={p === page ? "page" : undefined} href={p === page ? "#top" : asset(href) || "./"}>{label}</a>
          ))}
        </nav>
        <a className="icon-btn gh" href="https://github.com/parthDOOM/escapement" aria-label="Source on GitHub">
          GitHub
        </a>
        <button className="icon-btn" type="button" onClick={() => setTheme(dark ? "light" : "dark")}
          aria-label="Switch colour theme">
          {dark ? "Light" : "Dark"}
        </button>
      </div>
      {sections.length > 1 && <div className="wrap sections">
        <nav ref={strip} aria-label="Sections">
          {sections.map(([id, label]) => (
            <a key={id} href={"#" + id} aria-current={cur === id ? "true" : undefined}
              onClick={(e) => {
                if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || !document.getElementById(id)) return;
                e.preventDefault();
                scrollToSection(id, true);
              }}>
              {label}
            </a>
          ))}
        </nav>
      </div>}
    </header>
  );
}
