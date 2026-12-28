import { useCallback, useEffect, useImperativeHandle, useMemo, useRef, useState, forwardRef } from "react";
import { filmTime, type FilmInfo } from "../components/Film";
import { attachStream } from "../lib/hls";
import { asset } from "../lib/util";

export type PlayerHandle = { seek(t: number, play?: boolean): void };
type Part = { title: string; start: number; end: number };

const SPEEDS = [1, 1.25, 1.5, 2];
const clamp = (v: number, a: number, b: number) => Math.min(b, Math.max(a, v));

/** One frame of the preview sheet, as a background. */
export function preview(info: FilmInfo, t: number): React.CSSProperties | undefined {
  const p = info.previews;
  if (!p) return undefined;
  const i = clamp(Math.floor(t / p.every), 0, p.count - 1);
  return {
    backgroundImage: `url(${asset(info.dir + p.file)})`,
    backgroundSize: `${p.cols * 100}% ${p.rows * 100}%`,
    backgroundPosition: `${p.cols > 1 ? ((i % p.cols) * 100) / (p.cols - 1) : 0}% ${p.rows > 1 ? (Math.floor(i / p.cols) * 100) / (p.rows - 1) : 0}%`,
    aspectRatio: `${p.w} / ${p.h}`,
  };
}

const ICONS = {
  play: "M7 4.5 L20 12 L7 19.5 Z",
  pause: "M6 5 H10 V19 H6 Z M14 5 H18 V19 H14 Z",
  again: "M12 5 A7 7 0 1 1 5.4 9.7 L7.2 10.4 A5 5 0 1 0 12 7 V10 L7.5 6 L12 2 Z",
  loud: "M3 9.5 H7 L12 5 V19 L7 14.5 H3 Z M14.5 8.2 A5 5 0 0 1 14.5 15.8 L13.6 14.4 A3.4 3.4 0 0 0 13.6 9.6 Z M16.6 5.4 A8.4 8.4 0 0 1 16.6 18.6 L15.7 17.2 A6.8 6.8 0 0 0 15.7 6.8 Z",
  mute: "M3 9.5 H7 L12 5 V19 L7 14.5 H3 Z M14.6 9.3 L16 7.9 L18.3 10.2 L20.6 7.9 L22 9.3 L19.7 11.6 L22 13.9 L20.6 15.3 L18.3 13 L16 15.3 L14.6 13.9 L16.9 11.6 Z",
  full: "M4 4 H10 V6 H6 V10 H4 Z M14 4 H20 V10 H18 V6 H14 Z M4 14 H6 V18 H10 V20 H4 Z M18 14 H20 V20 H14 V18 H18 Z",
  small: "M8 4 H10 V10 H4 V8 H8 Z M14 4 H16 V8 H20 V10 H14 Z M4 14 H10 V20 H8 V16 H4 Z M14 14 H20 V16 H16 V20 H14 Z",
};
const Icon = ({ d }: { d: string }) => <svg viewBox="0 0 24 24" aria-hidden="true"><path d={d} fillRule="evenodd" /></svg>;

/** The film's player: a bar in as many parts as the film has chapters, with the chapter's name, a
 *  picture and the time under the pointer. */
const Player = forwardRef<PlayerHandle, { info: FilmInfo; startAt: number; autoplay: boolean; onTime(t: number): void }>(
  function Player({ info, startAt, autoplay, onTime }, handle) {
    const box = useRef<HTMLDivElement>(null);
    const video = useRef<HTMLVideoElement>(null);
    const bar = useRef<HTMLDivElement>(null);
    const parts = useRef<(HTMLDivElement | null)[]>([]);
    const detach = useRef<(() => void) | null>(null);
    const wanted = useRef(startAt);          // where to start once the stream is ready
    const idle = useRef(0);
    const [state, setState] = useState<"cover" | "loading" | "on" | "error">("cover");
    const [playing, setPlaying] = useState(false);
    const [waiting, setWaiting] = useState(false);
    const [time, setTime] = useState(startAt);
    const [loaded, setLoaded] = useState(0);
    const [volume, setVolume] = useState(1);
    const [muted, setMuted] = useState(false);
    const [speed, setSpeed] = useState(1);
    const [full, setFull] = useState(false);
    const [shown, setShown] = useState(true);
    const [tip, setTip] = useState<{ x: number; t: number } | null>(null);
    const drag = useRef(false);

    const length = info.duration;
    const chapters = useMemo<Part[]>(() => {
      const c = info.chapters?.length ? info.chapters : [{ title: "", start: 0 }];
      return c.map((x, i) => ({ ...x, end: c[i + 1]?.start ?? length }));
    }, [info, length]);
    const partAt = useCallback((t: number) => {
      let k = 0;
      chapters.forEach((c, i) => { if (t >= c.start - 0.05) k = i; });
      return k;
    }, [chapters]);
    const here = chapters[partAt(time)];

    const wake = useCallback(() => {
      setShown(true);
      clearTimeout(idle.current);
      idle.current = window.setTimeout(() => setShown(false), 2600);
    }, []);

    const start = useCallback((quiet = false) => {
      const v = video.current;
      if (!v || detach.current) return;
      setState("loading");
      const begin = async () => {
        if (wanted.current > 0) v.currentTime = wanted.current;
        try {
          await v.play();
          setState("on");
        } catch {
          if (!detach.current) return;
          // the browser wants a press first: the first picture stays, with the play button on it
          setState(quiet ? "cover" : "on");
        }
      };
      detach.current = attachStream(v, asset(info.dir + info.master), () => queueMicrotask(begin), () => {
        detach.current = null;
        setState("error");
      });
    }, [info]);

    const toggle = useCallback(() => {
      const v = video.current;
      if (!v) return;
      wake();
      if (!detach.current) start();
      else if (v.paused) void v.play().then(() => setState("on"), () => {});
      else v.pause();
    }, [start, wake]);

    const seek = useCallback((t: number, play = false) => {
      const v = video.current;
      if (!v) return;
      const to = clamp(t, 0, length - 0.1);
      wanted.current = to;
      setTime(to);
      onTime(to);
      wake();
      if (!detach.current) { if (play) start(); return; }
      v.currentTime = to;
      if (play && v.paused) void v.play().then(() => setState("on"), () => {});
    }, [length, onTime, start, wake]);
    useImperativeHandle(handle, () => ({ seek }), [seek]);

    const step = useCallback((by: 1 | -1) => {
      const t = video.current?.currentTime ?? time;
      const k = partAt(t);
      // back goes to this chapter's start first, as a second press within it goes one further
      if (by < 0) seek(chapters[t - chapters[k].start > 3 ? k : Math.max(0, k - 1)].start);
      else if (chapters[k + 1]) seek(chapters[k + 1].start);
    }, [chapters, partAt, seek, time]);

    const fullscreen = useCallback(() => {
      const el = box.current as (HTMLDivElement & { webkitRequestFullscreen?(): void }) | null;
      const v = video.current as (HTMLVideoElement & { webkitEnterFullscreen?(): void }) | null;
      if (document.fullscreenElement) void document.exitFullscreen();
      else if (el?.requestFullscreen) void el.requestFullscreen().catch(() => {});
      else v?.webkitEnterFullscreen?.();            // an iPhone gives only the video the whole screen
    }, []);

    const loudness = useCallback((x: number) => {
      const v = video.current;
      if (!v) return;
      v.volume = clamp(x, 0, 1);
      v.muted = v.volume === 0;
    }, []);

    useEffect(() => {
      if (autoplay) start(true);
      const f = () => setFull(!!document.fullscreenElement);
      document.addEventListener("fullscreenchange", f);
      return () => {
        document.removeEventListener("fullscreenchange", f);
        clearTimeout(idle.current);
        detach.current?.();
        detach.current = null;
      };
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    // the bar follows the picture and not the four events a second that the browser sends
    useEffect(() => {
      if (!playing) return;
      let raf = 0;
      const f = () => {
        const v = video.current;
        if (v && !drag.current) { setTime(v.currentTime); onTime(v.currentTime); }
        raf = requestAnimationFrame(f);
      };
      raf = requestAnimationFrame(f);
      return () => cancelAnimationFrame(raf);
    }, [playing, onTime]);

    useEffect(() => {
      const f = (e: KeyboardEvent) => {
        const el = e.target as HTMLElement;
        if (e.altKey || e.metaKey || el.closest("input, select, textarea")) return;
        const v = video.current;
        if (!v) return;
        const on = el.closest("button, a");
        const k = e.key.toLowerCase();
        const t = detach.current ? v.currentTime : wanted.current;
        if (e.ctrlKey) {
          if (k === "arrowright") step(1);
          else if (k === "arrowleft") step(-1);
          else return;
        } else if (k === " " || k === "k") {
          if (k === " " && on) return;            // the focused button's own key
          toggle();
        } else if (k === "arrowright" || k === "arrowleft") seek(t + (k === "arrowright" ? 5 : -5));
        else if (k === "l" || k === "j") seek(t + (k === "l" ? 10 : -10));
        else if ((k === "arrowup" || k === "arrowdown") && (full || box.current?.contains(el))) loudness(v.volume + (k === "arrowup" ? 0.05 : -0.05));
        else if (k === "m") v.muted = !v.muted;
        else if (k === "f") fullscreen();
        else if (k === "home" && box.current?.contains(el)) seek(0);
        else if (/^[0-9]$/.test(k)) seek((length * Number(k)) / 10);
        else return;
        e.preventDefault();
        wake();
      };
      addEventListener("keydown", f);
      return () => removeEventListener("keydown", f);
    }, [full, fullscreen, length, loudness, seek, step, toggle, wake]);

    /** The time under a point of the bar, through the gaps between its parts. */
    const timeAt = (x: number) => {
      for (let i = 0; i < chapters.length; i++) {
        const r = parts.current[i]?.getBoundingClientRect();
        const next = parts.current[i + 1]?.getBoundingClientRect();
        if (r && (!next || x < next.left)) return chapters[i].start + clamp((x - r.left) / r.width, 0, 1) * (chapters[i].end - chapters[i].start);
      }
      return length;
    };
    const point = (e: React.PointerEvent) => {
      const r = bar.current!.getBoundingClientRect();
      const t = timeAt(e.clientX);
      setTip({ x: clamp(e.clientX - r.left, 0, r.width), t });
      return t;
    };

    const ended = state === "on" && time >= length - 0.3 && !playing;
    const open = shown || !playing || tip !== null;
    const tipPart = tip ? chapters[partAt(tip.t)] : null;
    return (
      <div ref={box} className="player" data-open={open} data-state={state} onPointerMove={wake} onPointerLeave={() => playing && setShown(false)}
        style={{ "--ar": `${info.width} / ${info.height}` } as React.CSSProperties}>
        <video ref={video} poster={asset(info.dir + info.poster)} preload="none" playsInline onClick={toggle} onDoubleClick={fullscreen}
          onPlay={() => { setPlaying(true); wake(); }} onPause={() => setPlaying(false)} onEnded={() => setPlaying(false)}
          onWaiting={() => setWaiting(true)} onPlaying={() => setWaiting(false)} onSeeked={() => setWaiting(false)}
          onRateChange={() => setSpeed(video.current!.playbackRate)}
          onVolumeChange={() => { setVolume(video.current!.volume); setMuted(video.current!.muted); }}
          onProgress={() => {
            const b = video.current!.buffered;
            const t = video.current!.currentTime;
            for (let i = 0; i < b.length; i++) if (b.start(i) <= t + 0.5 && t <= b.end(i)) setLoaded(b.end(i));
          }}
          aria-label={`The full film, ${filmTime(length)}`} />
        {state === "error" ? (
          <div className="film-cover">
            <div className="film-err">
              <p role="status">The film could not be played here.</p>
              <button type="button" className="icon-btn" onClick={() => start()}>Try again</button>
              {info.url && <>{" "}<a href={info.url}>Download it ({filmTime(length)}, MP4)</a></>}
            </div>
          </div>
        ) : state !== "on" ? (
          <div className="film-cover">
            <button type="button" className="film-play" onClick={toggle} aria-label={`Play the film, ${filmTime(length)}`} aria-busy={state === "loading"}>
              <svg viewBox="0 0 64 64" aria-hidden="true"><path d="M24 17 L50 32 L24 47 Z" /></svg>
            </button>
          </div>
        ) : waiting ? <div className="player-wait" role="status" aria-label="Loading" /> : null}

        <div className="player-ui">
          <div ref={bar} className="player-bar" role="slider" tabIndex={0} aria-label="Seek" aria-valuemin={0} aria-valuemax={Math.round(length)}
            aria-valuenow={Math.round(time)} aria-valuetext={`${filmTime(time)} of ${filmTime(length)}${here.title ? `, ${here.title}` : ""}`}
            onPointerDown={(e) => {
              if (e.button) return;
              e.currentTarget.setPointerCapture(e.pointerId);
              drag.current = true;
              setTime(point(e));
            }}
            onPointerMove={(e) => { const t = point(e); if (drag.current) setTime(t); }}
            onPointerUp={(e) => {
              if (!drag.current) return;
              drag.current = false;
              seek(point(e));
              if (e.pointerType !== "mouse") setTip(null);
            }}
            onPointerCancel={() => { drag.current = false; setTip(null); }}
            onPointerLeave={() => { if (!drag.current) setTip(null); }}>
            {chapters.map((c, i) => {
              const at = (t: number) => clamp((t - c.start) / (c.end - c.start), 0, 1);
              return (
                <div key={c.start} ref={(el) => { parts.current[i] = el; }} className="player-part" data-under={tipPart === c} style={{ flexGrow: c.end - c.start }}>
                  <i className="ahead" style={{ transform: `scaleX(${tip ? at(tip.t) : 0})` }} />
                  <i className="loaded" style={{ transform: `scaleX(${at(loaded)})` }} />
                  <i className="played" style={{ transform: `scaleX(${at(time)})` }} />
                  {here === c && <b style={{ left: `${at(time) * 100}%` }} />}
                </div>
              );
            })}
            {tip && tipPart && (
              <div className="player-tip" style={{ left: `clamp(var(--tip) / 2, ${tip.x}px, 100% - var(--tip) / 2)` }}>
                {info.previews && <div className="player-shot" style={preview(info, tip.t)} />}
                {tipPart.title && <strong>{tipPart.title}</strong>}
                <span>{filmTime(tip.t)}</span>
              </div>
            )}
          </div>
          <div className="player-row">
            <button type="button" onClick={toggle} aria-label={ended ? "Play again" : playing ? "Pause" : "Play"}>
              <Icon d={ended ? ICONS.again : playing ? ICONS.pause : ICONS.play} />
            </button>
            <button type="button" onClick={() => { const v = video.current; if (v) v.muted = !v.muted; }} aria-label={muted ? "Sound on" : "Mute"}>
              <Icon d={muted || volume === 0 ? ICONS.mute : ICONS.loud} />
            </button>
            <input className="player-vol" type="range" min={0} max={1} step={0.05} value={muted ? 0 : volume} onChange={(e) => loudness(Number(e.target.value))} aria-label="Volume"
              style={{ "--v": `${(muted ? 0 : volume) * 100}%` } as React.CSSProperties} />
            <span className="player-time">{filmTime(time)} / {filmTime(length)}</span>
            {here.title && <span className="player-here">{here.title}</span>}
            <span className="player-gap" />
            <button type="button" className="player-speed" aria-label={`Speed, ${speed} times`}
              onClick={() => { const v = video.current; if (v) v.playbackRate = SPEEDS[(SPEEDS.indexOf(speed) + 1) % SPEEDS.length]; }}>
              {speed}×
            </button>
            <button type="button" onClick={fullscreen} aria-label={full ? "Leave full screen" : "Full screen"}>
              <Icon d={full ? ICONS.small : ICONS.full} />
            </button>
          </div>
        </div>
      </div>
    );
  },
);
export default Player;
