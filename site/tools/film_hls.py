"""A film (one of the release's two video assets) as HLS for the site, and its poster.

    python site/tools/film_hls.py VIDEO.mp4 site/public [--tag TAG] [--url URL] [--poster-at S] [--data NAME]

Writes site/public/film/<hash>/ (master.m3u8, one playlist and fMP4 segments per rendition,
poster.jpg) and site/public/data/NAME.json, which tells the page where they are: film for the
home page's short film, watch for the long one of /watch/. A video with chapters in it, as the
long film has, also gets them in the JSON, and previews.jpg, a sheet of small pictures one
every two seconds for the player's bar. The
directory name is derived from the video's SHA-256. The rendition ladder is 1080p, 720p
and 480p. It stops at the source height, with one rung at source size for a smaller input.
Video uses H.264 and starts each roughly four-second segment with a keyframe. When the
source has audio, each rendition carries it as AAC.
Needs ffmpeg and ffprobe on the PATH. CI runs it in site.yaml; the outputs are not in git.
"""
import argparse
import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path

# height, video bitrate at most, audio bitrate
LADDER = [(1080, "5000k", "128k"), (720, "2800k", "128k"), (480, "1200k", "96k")]
CRF = 20           # quality: a still picture takes far less than the peak
SEG = 4            # seconds per segment


def probe(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams",
                          "-show_format", "-show_chapters", str(path)], capture_output=True, check=True, text=True).stdout
    j = json.loads(out)
    v = next(s for s in j["streams"] if s["codec_type"] == "video")
    num, den = (int(x) for x in v["r_frame_rate"].split("/"))
    return {"w": int(v["width"]), "h": int(v["height"]), "fps": num / den,
            "duration": float(j["format"]["duration"]),
            "audio": any(s["codec_type"] == "audio" for s in j["streams"]),
            "chapters": [{"title": c["tags"]["title"], "start": round(float(c["start_time"]), 2)} for c in j["chapters"]]}


def previews(video: Path, out: Path, info: dict) -> dict:
    """Small pictures, one every two seconds and each from the middle of its two, on one sheet."""
    every, cols, w = 2, 10, 240
    h = round(w * info["h"] / info["w"] / 2) * 2
    count = math.ceil(info["duration"] / every)
    rows = math.ceil(count / cols)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(every / 2), "-i", str(video), "-frames:v", "1", "-an",
                    "-vf", f"fps=1/{every}:round=up,scale={w}:{h}:flags=lanczos,tile={cols}x{rows}",
                    "-q:v", "5", str(out / "previews.jpg")], check=True)
    return {"file": "previews.jpg", "every": every, "cols": cols, "rows": rows, "count": count, "w": w, "h": h}


def check_playlists(out: Path) -> str:
    """Every URI a playlist names must be a file beside it, reached by "/" alone (a browser
    fetches "1080p\\index.m3u8" as one name). Returns what is wrong, or ""."""
    for pl in [out / "master.m3u8", *sorted(out.glob("*/index.m3u8"))]:
        text = pl.read_text(encoding="utf-8")
        uris = [ln for ln in text.splitlines() if ln and not ln.startswith("#")]
        uris += re.findall(r'URI="([^"]+)"', text)
        bad = [u for u in uris if "\\" in u or not (pl.parent / u).is_file()]
        if not uris or bad:
            return f"{pl.relative_to(out)}: " + ("names nothing" if not uris else "bad URIs " + ", ".join(bad[:3]))
    return ""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("video", type=Path)
    ap.add_argument("public", type=Path, help="the site's public/ folder")
    ap.add_argument("--tag", default="", help="the release the video comes from")
    ap.add_argument("--url", default="", help="where the video itself can be downloaded")
    ap.add_argument("--poster-at", type=float, default=2.0, help="the poster's time in seconds")
    ap.add_argument("--data", default="film", choices=("film", "watch"), help="the JSON's name in public/data/")
    a = ap.parse_args()

    sha = hashlib.sha256()
    with a.video.open("rb") as video:
        for chunk in iter(lambda: video.read(1024 * 1024), b""):
            sha.update(chunk)
    digest = sha.hexdigest()[:12]
    info = probe(a.video)
    height = info["h"] // 2 * 2
    rungs = [r for r in LADDER if r[0] <= height] or [(height, *LADDER[-1][1:])]
    out = a.public / "film" / digest
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    gop = max(1, round(info["fps"] * SEG))
    n = len(rungs)
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(a.video), "-map_chapters", "-1",
           "-filter_complex",
           f"[0:v]split={n}" + "".join(f"[s{i}]" for i in range(n)) + ";"
           + ";".join(f"[s{i}]scale=-2:{h}:flags=lanczos[v{i}]" for i, (h, *_x) in enumerate(rungs))]
    for i, (h, peak, ab) in enumerate(rungs):
        cmd += ["-map", f"[v{i}]"]
        if info["audio"]:
            cmd += ["-map", "0:a:0"]
        cmd += [f"-c:v:{i}", "libx264", f"-crf:v:{i}", str(CRF), f"-maxrate:v:{i}", peak,
                f"-bufsize:v:{i}", f"{2 * int(peak[:-1])}k"]
        if info["audio"]:
            cmd += [f"-c:a:{i}", "aac", f"-b:a:{i}", ab, f"-ac:a:{i}", "2"]
    vsm = " ".join(f"v:{i},a:{i},name:{h}p" if info["audio"] else f"v:{i},name:{h}p"
                   for i, (h, *_x) in enumerate(rungs))
    cmd += ["-preset", "slow", "-profile:v", "high", "-pix_fmt", "yuv420p",
            "-g", str(gop), "-keyint_min", str(gop), "-sc_threshold", "0",
            "-force_key_frames", f"expr:gte(t,n_forced*{SEG})",
            "-f", "hls", "-hls_time", str(SEG), "-hls_playlist_type", "vod",
            "-hls_segment_type", "fmp4", "-hls_flags", "independent_segments",
            "-hls_fmp4_init_filename", "init.mp4",
            "-hls_segment_filename", (out / "%v" / "seg%03d.m4s").as_posix(),
            "-master_pl_name", "master.m3u8", "-var_stream_map", vsm,
            (out / "%v" / "index.m3u8").as_posix()]   # "/": ffmpeg copies the separator into the URIs
    subprocess.run(cmd, check=True)

    t = min(max(a.poster_at, 0.0), max(info["duration"] - 0.1, 0.0))
    poster = out / "poster.jpg"
    for seek in dict.fromkeys((t, 0.0)):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{seek:.3f}", "-i", str(a.video), "-frames:v", "1",
                        "-vf", f"scale={min(1280, info['w'] // 2 * 2)}:-2:flags=lanczos",
                        "-q:v", "3", str(poster)], check=True)
        if poster.is_file() and poster.stat().st_size:
            break
    else:
        sys.exit("ffmpeg did not write a poster")

    master = (out / "master.m3u8").read_text(encoding="utf-8")
    if master.count("#EXT-X-STREAM-INF") != len(rungs):
        sys.exit(f"master.m3u8 lists {master.count('#EXT-X-STREAM-INF')} renditions, expected {len(rungs)}")
    problem = check_playlists(out)
    if problem:
        sys.exit(problem)
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    film = {"dir": f"film/{digest}/", "master": "master.m3u8", "poster": "poster.jpg",
            "duration": round(info["duration"], 2), "width": info["w"], "height": info["h"],
            "renditions": [f"{h}p" for h, *_x in rungs], "tag": a.tag, "url": a.url,
            "sha256": digest}
    if info["chapters"]:
        film |= {"chapters": info["chapters"], "previews": previews(a.video, out, info)}
    data = a.public / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / f"{a.data}.json").write_text(json.dumps(film, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"film {a.video.name}: {', '.join(film['renditions'])}, {info['duration']:.1f} s, "
          f"{size / 1e6:.1f} MB in {out}")


if __name__ == "__main__":
    main()
