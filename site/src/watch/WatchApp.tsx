import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { filmTime, type FilmInfo } from "../components/Film";
import Footer from "../components/Footer";
import Header from "../components/Header";
import { reduced, useJson } from "../lib/util";
import Player, { preview, type PlayerHandle } from "./Player";

const NONE = [] as const;
/** The time a link asks for: /watch/#t=138 */
const asked = () => Number(/[#?&]t=(\d+(?:\.\d+)?)/.exec(location.hash + location.search)?.[1] ?? 0);

export default function WatchApp() {
  const [info, error, again] = useJson<FilmInfo>("data/watch.json");
  const player = useRef<PlayerHandle>(null);
  const [at, setAt] = useState(0);
  const chapters = useMemo(() => info?.chapters ?? [], [info]);
  const onTime = useCallback((t: number) => {
    let k = 0;
    chapters.forEach((c, i) => { if (t >= c.start - 0.05) k = i; });
    setAt(k);
  }, [chapters]);
  useEffect(() => { if (info) onTime(asked()); }, [info, onTime]);
  useEffect(() => {
    const f = () => {
      const t = asked();
      if (t || /[#&]t=0/.test(location.hash)) player.current?.seek(t, true);
    };
    addEventListener("hashchange", f);
    return () => removeEventListener("hashchange", f);
  }, []);
  // opened by the home page's button: play at once, if the browser lets it
  const fromSite = (() => {
    try { return !!document.referrer && new URL(document.referrer).origin === location.origin; } catch { return false; }
  })();
  return (
    <>
      <Header sections={NONE} page="watch" />
      <main id="top" className="watch">
        <div className="wrap">
          <h1 className="visually-hidden">Escapement, the film</h1>
          {info ? (
            <>
              <Player ref={player} info={info} startAt={Math.min(asked(), info.duration - 1)} autoplay={fromSite} onTime={onTime} />
              {chapters.length > 0 && (
                <ol className="chapters">
                  {chapters.map((c, i) => (
                    <li key={c.start}>
                      <a href={`#t=${c.start}`} aria-current={at === i ? "true" : undefined}
                        onClick={(e) => {
                          if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
                          e.preventDefault();
                          player.current?.seek(c.start, true);
                          document.querySelector(".player")?.scrollIntoView({ block: "nearest", behavior: reduced() ? "auto" : "smooth" });
                        }}>
                        {info.previews && <span className="chapter-shot" style={preview(info, c.start + 7)} />}
                        <span className="chapter-name">{c.title}</span>
                        <time>{filmTime(c.start)}</time>
                      </a>
                    </li>
                  ))}
                </ol>
              )}
              {info.url && <p className="watch-get"><a href={info.url}>Download</a> (MP4, {info.height}p)</p>}
            </>
          ) : error ? (
            <div className="film-err" role="status">
              <p>The film could not be loaded.</p>
              <button type="button" className="icon-btn" onClick={again}>Try again</button>
            </div>
          ) : <div className="player player-empty" aria-busy="true" />}
        </div>
      </main>
      <Footer />
    </>
  );
}
