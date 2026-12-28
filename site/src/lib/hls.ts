// Streams made by site/tools/film_hls.py: played by Safari itself and by hls.js elsewhere.
// Chromium can play them too by now, but starts at the lowest quality.
const own = (video: HTMLVideoElement) =>
  /Apple/.test(navigator.vendor) && !!video.canPlayType("application/vnd.apple.mpegurl");
type HlsMod = typeof import("hls.js");
let hlsMod: Promise<HlsMod> | null = null;
const loadHls = () => (hlsMod ??= import("hls.js").catch((error) => {
  hlsMod = null;
  throw error;
}));

/** Fetch the player's code ahead of a press on play. */
export function prefetchHls(video: HTMLVideoElement | null) {
  if (video && !own(video)) void loadHls().catch(() => {});
}

/** Attach a stream to a video element. `ready` is called when it can be played, `fail` once if it
 *  cannot. Returns a function that lets the stream go. */
export function attachStream(video: HTMLVideoElement, src: string, ready: () => void, fail: () => void): () => void {
  let live = true;
  let hls: { destroy(): void } | undefined;
  const detach = () => {
    if (!live) return;
    live = false;
    video.removeEventListener("error", failed);
    hls?.destroy();
    video.removeAttribute("src");
    video.load();
  };
  function failed() {
    if (!live) return;
    detach();
    fail();
  }
  video.addEventListener("error", failed);
  if (own(video)) {
    video.src = src;
    ready();
    return detach;
  }
  loadHls().then(({ default: Hls }) => {
    if (!live) return;
    if (!Hls.isSupported()) {
      failed();
      return;
    }
    // Keep the forward buffer small when a viewer stops early.
    const player = new Hls({ autoStartLoad: false, maxBufferLength: 20, maxMaxBufferLength: 30 });
    hls = player;
    player.on(Hls.Events.ERROR, (_event, data) => { if (data.fatal) failed(); });
    player.on(Hls.Events.MANIFEST_PARSED, (_event, data) => {
      if (!live) return;
      // The films are mostly small text, so they start at full quality; hls.js steps down from there
      // when the connection cannot keep up.
      player.startLevel = data.levels.length - 1;
      player.startLoad();
      ready();
    });
    player.loadSource(src);
    player.attachMedia(video);
  }, failed);
  return detach;
}
