import { useEffect, useRef, useState } from "react";
import { attachStream, prefetchHls } from "../lib/hls";
import { asset, scrollToSection } from "../lib/util";

// data/film.json (the short film) and data/watch.json (the long one, with its chapters and preview
// pictures), written in CI by site/tools/film_hls.py from the latest release's videos
export type Chapter = { title: string; start: number };
export type FilmInfo = {
  dir: string; master: string; poster: string; duration: number; width: number; height: number;
  renditions: string[]; tag: string; url: string;
  chapters?: Chapter[];
  previews?: { file: string; every: number; cols: number; rows: number; count: number; w: number; h: number };
};

export function filmTime(seconds: number) {
  const total = Math.max(0, Math.floor(seconds + 0.01));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

/** Show the poster and wait for an explicit play request before loading the stream. */
export default function Film({ info, long }: { info: FilmInfo; long: FilmInfo | null }) {
  const video = useRef<HTMLVideoElement>(null);
  const stop = useRef<(() => void) | null>(null);
  const [state, setState] = useState<"idle" | "loading" | "playing" | "error">("idle");

  useEffect(() => {
    if (location.hash === "#film") scrollToSection("film");
    return () => stop.current?.();
  }, []);

  const time = filmTime(info.duration);

  function play() {
    const v = video.current;
    if (!v || stop.current) return;
    setState("loading");
    const fail = () => {
      stop.current = null;
      v.controls = false;
      setState("error");
    };
    const start = async () => {
      v.controls = true;
      try {
        await v.play();
      } catch (error) {
        // A browser may require another gesture after the asynchronous manifest load.
        if (!(error instanceof DOMException) || error.name !== "NotAllowedError") {
          stop.current?.();
          if (stop.current) fail();
          return;
        }
      }
      if (stop.current) setState("playing");
    };
    stop.current = attachStream(v, asset(info.dir + info.master), () => queueMicrotask(start), fail);
  }

  return (
    <section id="film" className="film-sec" aria-label="The film">
      <div className="wrap">
        <div className="film" style={{ aspectRatio: `${info.width} / ${info.height}` }}>
          <video ref={video} poster={asset(info.dir + info.poster)} preload="none" playsInline
            aria-label={`The film, ${time}`} />
          {state !== "playing" && (
            <div className="film-cover">
              {state === "error" ? (
                <div className="film-err">
                  <p role="status">The film could not be played here.</p>
                  <button type="button" className="icon-btn" onClick={play}>Try again</button>
                  {info.url && <>{" "}<a href={info.url}>Download it ({time}, MP4)</a></>}
                </div>
              ) : (
                <button type="button" className="film-play" onClick={play}
                        onPointerEnter={() => prefetchHls(video.current)} onFocus={() => prefetchHls(video.current)}
                        aria-label={`Play the film, ${time}`} aria-busy={state === "loading"}>
                  <svg viewBox="0 0 64 64" aria-hidden="true"><path d="M24 17 L50 32 L24 47 Z" /></svg>
                </button>
              )}
            </div>
          )}
        </div>
        <div className="film-cap">
          <span>The film, {time}</span>
          {long && (
            <a className="run-btn" href={asset("watch/")} target="_blank" rel="noopener">
              Watch the full film, {filmTime(long.duration)}
            </a>
          )}
        </div>
      </div>
    </section>
  );
}
