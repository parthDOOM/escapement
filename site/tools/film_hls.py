"""The film (the release's video asset) as HLS for the site, and its poster.

    python site/tools/film_hls.py VIDEO.mp4 site/public [--tag TAG] [--url URL] [--poster-at S]

Writes site/public/film/<hash>/ (master.m3u8, one playlist and fMP4 segments per rendition,
poster.jpg) and site/public/data/film.json, which tells the page where they are. <hash> is
the first 12 hex digits of the video's SHA-256, so the files can be cached for good: a new
film gets a new directory. Three renditions, 1080p, 720p and 480p (none above the source),
H.264 + AAC in 4-second segments with a keyframe at every segment start, so the player can
switch between them at any segment. The video's own audio is kept in every rendition.
Needs ffmpeg and ffprobe on the PATH. CI runs it in site.yaml; the outputs are not in git.
"""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

# height, video bitrate, peak, audio bitrate
LADDER = [(1080, "4500k", "5000k", "128k"), (720, "2500k", "2800k", "128k"), (480, "1000k", "1200k", "96k")]
SEG = 4            # seconds per segment


def probe(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams",
                          "-show_format", str(path)], capture_output=True, check=True, text=True).stdout
    j = json.loads(out)
    v = next(s for s in j["streams"] if s["codec_type"] == "video")
    num, den = (int(x) for x in v["r_frame_rate"].split("/"))
    return {"w": int(v["width"]), "h": int(v["height"]), "fps": num / den,
            "duration": float(j["format"]["duration"]),
            "audio": any(s["codec_type"] == "audio" for s in j["streams"])}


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
    a = ap.parse_args()

    digest = hashlib.sha256(a.video.read_bytes()).hexdigest()[:12]
    info = probe(a.video)
    rungs = [r for r in LADDER if r[0] <= info["h"]] or [LADDER[-1]]
    out = a.public / "film" / digest
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    gop = round(info["fps"] * SEG)
    n = len(rungs)
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(a.video),
           "-filter_complex",
           f"[0:v]split={n}" + "".join(f"[s{i}]" for i in range(n)) + ";"
           + ";".join(f"[s{i}]scale=-2:{h}:flags=lanczos[v{i}]" for i, (h, *_x) in enumerate(rungs))]
    for i, (h, vb, peak, ab) in enumerate(rungs):
        cmd += ["-map", f"[v{i}]"]
        if info["audio"]:
            cmd += ["-map", "0:a:0"]
        cmd += [f"-c:v:{i}", "libx264", f"-b:v:{i}", vb, f"-maxrate:v:{i}", peak,
                f"-bufsize:v:{i}", f"{2 * int(peak[:-1])}k"]
        if info["audio"]:
            cmd += [f"-c:a:{i}", "aac", f"-b:a:{i}", ab, f"-ac:a:{i}", "2"]
    vsm = " ".join(f"v:{i},a:{i},name:{h}p" if info["audio"] else f"v:{i},name:{h}p"
                   for i, (h, *_x) in enumerate(rungs))
    cmd += ["-preset", "slow", "-profile:v", "high", "-pix_fmt", "yuv420p",
            "-g", str(gop), "-keyint_min", str(gop), "-sc_threshold", "0",
            "-f", "hls", "-hls_time", str(SEG), "-hls_playlist_type", "vod",
            "-hls_segment_type", "fmp4", "-hls_flags", "independent_segments",
            "-hls_fmp4_init_filename", "init.mp4",
            "-hls_segment_filename", (out / "%v" / "seg%03d.m4s").as_posix(),
            "-master_pl_name", "master.m3u8", "-var_stream_map", vsm,
            (out / "%v" / "index.m3u8").as_posix()]   # "/": ffmpeg copies the separator into the URIs
    subprocess.run(cmd, check=True)

    t = min(max(a.poster_at, 0.0), max(info["duration"] - 0.1, 0.0))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.3f}", "-i", str(a.video), "-frames:v", "1",
                    "-vf", "scale=1280:-2:flags=lanczos", "-q:v", "3", str(out / "poster.jpg")], check=True)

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
    data = a.public / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / "film.json").write_text(json.dumps(film, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"film {a.video.name}: {', '.join(film['renditions'])}, {info['duration']:.1f} s, "
          f"{size / 1e6:.1f} MB in {out}")


if __name__ == "__main__":
    main()
