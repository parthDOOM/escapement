import { useEffect, useRef, useState } from "react";
import { asset, scrollToSection } from "../lib/util";

// data/film.json, written in CI by site/tools/film_hls.py from the latest release's video
export type FilmInfo = {
  dir: string; master: string; poster: string; duration: number; width: number; height: number;
  renditions: string[]; tag: string; url: string;
};

export function filmTime(seconds: number) {
  const total = Math.round(seconds);
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

const HLS_MIME = "application/vnd.apple.mpegurl";
type HlsMod = typeof import("hls.js");
let hlsMod: Promise<HlsMod> | null = null;
const loadHls = () => (hlsMod ??= import("hls.js").catch((error) => {
  hlsMod = null;
  throw error;
}));

/** Show the poster and wait for an explicit play request before loading the stream. */
export default function Film({ info }: { info: FilmInfo }) {
  const video = useRef<HTMLVideoElement>(null);
  const stop = useRef<(() => void) | null>(null);
  const [state, setState] = useState<"idle" | "loading" | "playing" | "error">("idle");

  useEffect(() => {
    if (location.hash === "#film") scrollToSection("film");
    return () => stop.current?.();
  }, []);

  const src = asset(info.dir + info.master);
  const time = filmTime(info.duration);

  function prefetchPlayer() {
    if (!video.current?.canPlayType(HLS_MIME)) void loadHls().catch(() => {});
  }

  async function play() {
    if (!video.current || stop.current) return;
    const v: HTMLVideoElement = video.current;
    setState("loading");
    let hls: { destroy(): void } | undefined;

    function teardown() {
      stop.current = null;
      v.removeEventListener("error", fail);
      hls?.destroy();
      v.controls = false;
      v.removeAttribute("src");
      v.load();
    }

    function fail() {
      if (stop.current !== teardown) return;
      teardown();
      setState("error");
    }

    async function start() {
      if (stop.current !== teardown) return;
      v.controls = true;
      try {
        await v.play();
      } catch (error) {
        // A browser may require another gesture after the asynchronous manifest load.
        if (!(error instanceof DOMException) || error.name !== "NotAllowedError") {
          fail();
          return;
        }
      }
      if (stop.current === teardown) setState("playing");
    }

    stop.current = teardown;
    v.addEventListener("error", fail);
    if (v.canPlayType(HLS_MIME)) {
      v.src = src;
      void start();
      return;
    }
    try {
      const { default: Hls } = await loadHls();
      if (stop.current !== teardown) return;
      if (!Hls.isSupported()) {
        fail();
        return;
      }
      // Keep the forward buffer small when a viewer stops early.
      const player = new Hls({ capLevelToPlayerSize: true, maxBufferLength: 20, maxMaxBufferLength: 30 });
      hls = player;
      player.on(Hls.Events.ERROR, (_event, data) => { if (data.fatal) fail(); });
      player.on(Hls.Events.MANIFEST_PARSED, () => { void start(); });
      player.loadSource(src);
      player.attachMedia(v);
    } catch {
      fail();
    }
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
                        onPointerEnter={prefetchPlayer} onFocus={prefetchPlayer}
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
