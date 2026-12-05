import { useEffect, useRef, useState } from "react";
import { asset, useJson } from "../lib/util";

// data/film.json, written in CI by site/tools/film_hls.py from the latest release's video
export type FilmInfo = {
  dir: string; master: string; poster: string; duration: number; width: number; height: number;
  renditions: string[]; tag: string; url: string;
};

export const filmTime = (s: number) => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`;

// hls.js is fetched only when someone is about to play (pointer over or focus on the button)
type HlsMod = typeof import("hls.js");
let hlsMod: Promise<HlsMod> | null = null;
const loadHls = () => (hlsMod ??= import("hls.js"));

/** The film: its poster and a play button; nothing loads or plays until the button is pressed. */
export default function Film() {
  const [info] = useJson<FilmInfo>("data/film.json");
  const video = useRef<HTMLVideoElement>(null);
  const hls = useRef<{ destroy(): void } | null>(null);
  const [state, setState] = useState<"idle" | "loading" | "playing" | "error">("idle");

  useEffect(() => () => hls.current?.destroy(), []);
  if (!info) return null;

  const src = asset(info.dir + info.master);
  const time = filmTime(info.duration);

  async function play() {
    const v = video.current;
    if (!v || state === "loading") return;
    setState("loading");
    try {
      const { default: Hls } = await loadHls();
      if (Hls.isSupported()) {
        // fetch at most 30 s ahead: hls.js otherwise sizes its buffer by bytes (60 MB), which
        // is the whole film, so a viewer who stops early would still download all of it
        const h = new Hls({ capLevelToPlayerSize: true, maxBufferLength: 20, maxMaxBufferLength: 30 });
        hls.current = h;
        h.on(Hls.Events.ERROR, (_e, d) => { if (d.fatal) { h.destroy(); setState("error"); } });
        h.loadSource(src);
        h.attachMedia(v);
      } else if (v.canPlayType("application/vnd.apple.mpegurl")) {
        v.src = src;                       // Safari on iOS without Media Source: its own HLS
      } else {
        throw new Error("no HLS playback in this browser");
      }
      v.controls = true;
      await v.play().catch((e: Error) => {
        // if the browser still wants a gesture, its own controls take over from here
        if (e.name !== "NotAllowedError") throw e;
      });
      setState("playing");
    } catch {
      setState("error");
    }
  }

  return (
    <section id="film" className="film-sec" aria-label="The film">
      <div className="wrap">
        <div className="film" style={{ aspectRatio: `${info.width} / ${info.height}` }}>
          <video ref={video} poster={asset(info.dir + info.poster)} preload="none" playsInline
                 onEnded={() => setState("playing")} />
          {state !== "playing" && (
            <div className="film-cover">
              {state === "error" ? (
                <p className="film-err">The film could not be played here.{" "}
                  {info.url && <a href={info.url}>Download it ({time}, MP4)</a>}</p>
              ) : (
                <button type="button" className="film-play" onClick={play}
                        onPointerEnter={loadHls} onFocus={loadHls}
                        aria-label={`Play the film, ${time}`} aria-busy={state === "loading"}>
                  <svg viewBox="0 0 64 64" aria-hidden="true"><path d="M24 17 L50 32 L24 47 Z" /></svg>
                </button>
              )}
            </div>
          )}
        </div>
        <p className="film-cap"><span className="eyebrow">The film · {time}</span></p>
      </div>
    </section>
  );
}
