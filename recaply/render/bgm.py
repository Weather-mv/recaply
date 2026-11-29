"""
Background music with sidechain ducking.

Put music files in `assets/bgm/` (mp3, wav, m4a, ogg, flac or aac; use tracks you may use, e.g. royalty-free).
A short can use one by name, or "auto" to pick one per clip. The track is looped under the whole short and
ffmpeg's `sidechaincompress` lowers it while somebody is talking (the voice drives the compressor), then
brings it back up in the pauses, so the voice always stays on top.

Tracks can be sorted by mood in sub-folders (`assets/bgm/hype/`, `assets/bgm/phonk/`, ...): the clip
agent picks "mood:hype" for gaming clips. Pixabay Music is a good free source (its licence allows use in
social videos); TikTok / Reels "trending sounds" ripped from the apps are not, they get muted or claimed.

    tracks()                                   # [{"name", "size_mb", "mood"}], for the UI
    path = pick("auto", clip_id)               # a track path or None ("mood:hype" = one from that folder)
    mix(video, dst, path, level=0.3)           # video copied untouched, audio = voice + ducked music
"""

from __future__ import annotations

import os
import subprocess

from config import BASE_DIR

EXTS = (".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac")
DEFAULT_LEVEL = 0.32          # music level before ducking (1.0 = as recorded)
DUCK = {"threshold": 0.01, "ratio": 20, "attack": 15, "release": 450}


def bgm_dir() -> str:
    return os.environ.get("RECAPLY_BGM_DIR") or os.path.join(BASE_DIR, "assets", "bgm")


MOODS = ("hype", "phonk", "funny", "chill", "dramatic", "sad")


def _files(d: str) -> list[str]:
    try:
        return sorted(n for n in os.listdir(d) if n.lower().endswith(EXTS) and os.path.isfile(os.path.join(d, n)))
    except OSError:
        return []


def tracks() -> list[dict]:
    """Every track: the top folder's as "name.mp3", a mood folder's as "hype/name.mp3"."""
    d = bgm_dir()
    out = [{"name": n, "mood": "", "size_mb": round(os.path.getsize(os.path.join(d, n)) / 1e6, 1)} for n in _files(d)]
    try:
        subs = sorted(x for x in os.listdir(d) if os.path.isdir(os.path.join(d, x)))
    except OSError:
        subs = []
    for m in subs:
        for n in _files(os.path.join(d, m)):
            out.append({"name": f"{m}/{n}", "mood": m, "size_mb": round(os.path.getsize(os.path.join(d, m, n)) / 1e6, 1)})
    return out


def moods() -> dict[str, int]:
    """Mood folder -> number of tracks in it."""
    out: dict[str, int] = {}
    for t in tracks():
        if t["mood"]:
            out[t["mood"]] = out.get(t["mood"], 0) + 1
    return out


def pick(choice: str, clip_id: int = 0) -> str | None:
    """The track file for a choice: "" / "none" -> None, "auto" -> one per clip, else that file name (never a path)."""
    choice = (choice or "").strip()
    if not choice or choice.lower() == "none":
        return None
    all_tracks = tracks()
    names = [t["name"] for t in all_tracks]
    if not names:
        return None
    if choice.lower().startswith("mood:"):
        mood = choice.split(":", 1)[1].strip().lower()
        pool = [t["name"] for t in all_tracks if t["mood"].lower() == mood] or names    # no such mood: any track
        return _path(pool[int(clip_id) % len(pool)])
    if choice.lower() == "auto":
        return _path(names[int(clip_id) % len(names)])
    return _path(choice) if choice in names else None


def _path(name: str) -> str:
    return os.path.join(bgm_dir(), *name.split("/"))


def drop_offset(track: str, need: float, hit: float | None = None) -> float:
    """Where to start the track so the short gets its energetic part (the loudest stretch), not a slow intro.
    With `hit` (seconds into the short), the start is moved so the track's drop lands on that moment."""
    import numpy as np
    raw = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", track, "-vn", "-ac", "1", "-ar", "4000",
                          "-t", "240", "-f", "s16le", "pipe:1"], capture_output=True, timeout=120).stdout
    a = np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0
    sr = 4000
    total = len(a) / sr
    if total < need + 4:
        return 0.0
    sec = np.sqrt((a[: int(total) * sr].reshape(-1, sr) ** 2).mean(axis=1) + 1e-12)
    win = max(1, int(min(need, 20)))
    run = np.convolve(sec, np.ones(win) / win, mode="valid")
    last = max(0, int(total - need) - 1)
    best = int(np.argmax(run[: last + 1])) if last > 0 else 0
    if hit is not None and hit > 0:
        # the drop: the biggest one-second jump in loudness near the start of the loud stretch
        lo = max(1, best - 4)
        rise = np.diff(sec[lo - 1: best + 3]) if best + 3 <= len(sec) else np.array([])
        drop = lo + int(np.argmax(rise)) if len(rise) else best
        if drop - hit >= 0 and drop - hit + need <= total:
            return float(drop - hit)
    return float(max(0, best - 1))                      # a second of lead-in before the drop


def mix(video: str, dst: str, track: str, level: float = DEFAULT_LEVEL, has_audio: bool = True,
        start: float = 0.0, hit: float | None = None) -> None:
    """Write `dst`: the video's picture copied as is and its sound mixed with `track` looped and ducked under speech.
    `hit`: the short's big moment; the music drops out for a beat just before it and comes back on it."""
    from recaply.ingest.audio import media_duration
    dur = media_duration(video)
    fade = max(0.1, min(1.2, dur / 4))
    lvl = max(0.02, min(1.0, float(level)))
    music = f"[1:a]aresample=48000,aformat=channel_layouts=stereo,volume={lvl:.3f}"
    if hit is not None and hit > 0.6:
        music += f",volume='if(between(t,{hit - 0.45:.3f},{hit - 0.02:.3f}),0.12,1)':eval=frame"
    if has_audio:
        d = DUCK
        graph = (f"[0:a]aresample=48000,aformat=channel_layouts=stereo,asplit=2[voice][key];{music}[m];"
                 f"[m][key]sidechaincompress=threshold={d['threshold']}:ratio={d['ratio']}:attack={d['attack']}:"
                 f"release={d['release']}:makeup=1[duck];"
                 f"[voice][duck]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,"
                 f"afade=t=out:st={max(0.0, dur - fade):.2f}:d={fade:.2f},alimiter=limit=0.95[a]")
    else:                                  # nothing to duck for: the music alone, a little quieter
        graph = f"{music},volume=0.8,afade=t=in:d=0.5,afade=t=out:st={max(0.0, dur - fade):.2f}:d={fade:.2f}[a]"
    tmp = dst + ".part.mp4"
    seek = ["-ss", f"{start:.2f}"] if start > 0 else []
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", video, "-stream_loop", "-1", *seek, "-i", track,
           "-filter_complex", graph, "-map", "0:v:0", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
           "-t", f"{dur:.3f}", "-movflags", "+faststart", tmp]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(tmp):
        raise RuntimeError(f"Adding the music failed: {r.stderr.strip()[-300:]}")
    os.replace(tmp, dst)
