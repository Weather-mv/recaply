"""
The "clipping" edit on top of a rendered short: punch-in zooms, colour flashes, a little camera
shake on the biggest peaks, sound effects on each hit, and loudness set for the platforms.

The beats come from the short itself, so the effects land on what the viewer hears:

    the emphasised words (the rerank's "emphasis" and the profile's keywords) -> punch-in + whoosh
    the loudest moments of the audio (shouts, explosions)                     -> flash + impact
    the hardest of those (style "hype")                                       -> shake

Everything is one ffmpeg pass on the finished picture, so captions and the title banner move with
the punch exactly like a hand edit in CapCut. Sound effects come from `assets/sfx/<kind>/` (your own
packs) or, when that folder is empty, from small sounds generated here (no licence needed).

    plan = fx.plan_events(words, duration, peaks, style="hype", emphasis=("insane",))
    fx.apply(src, dst, plan, style="hype")
    fx.loudness(path)                        # -14 LUFS integrated, -1 dBTP: what TikTok / Reels / Shorts play at
"""

from __future__ import annotations

import math
import os
import random
import subprocess
import wave
from dataclasses import dataclass, field

import numpy as np

from config import BASE_DIR
from recaply.log import get_logger

log = get_logger("render.fx")

SFX_KINDS = ("whoosh", "impact", "riser")
SFX_EXTS = (".wav", ".mp3", ".ogg", ".m4a", ".flac")
TARGET_LUFS = -14.0

# measured on the reference reels: a punch every ~2.5 s, flashes on the 2-4 biggest moments
STYLES: dict[str, dict] = {
    "hype": {"label": "Hype (gaming, reactions)", "zoom": 1.16, "gap": 2.0, "flashes": 4, "shake": 3,
             "sfx": 0.55, "flash_colors": ("#ffffff", "#ffe14d", "#ff2d2d")},
    "punch": {"label": "Podcast punch", "zoom": 1.10, "gap": 3.0, "flashes": 1, "shake": 0,
              "sfx": 0.35, "flash_colors": ("#ffffff",)},
    "music": {"label": "Music-led", "zoom": 1.06, "gap": 4.0, "flashes": 0, "shake": 0,
              "sfx": 0.0, "flash_colors": ()},
}


@dataclass
class Event:
    t: float                    # seconds into the short
    kind: str                   # "punch" | "flash" | "shake"
    color: str = "#ffffff"
    strength: float = 1.0


@dataclass
class Plan:
    events: list[Event] = field(default_factory=list)

    def of(self, kind: str) -> list[Event]:
        return [e for e in self.events if e.kind == kind]

    def as_list(self) -> list[dict]:
        return [{"t": round(e.t, 2), "kind": e.kind, "color": e.color} for e in self.events]


# ---------------------------------------------------------------- where the hits go
def audio_peaks(path: str, hop: float = 0.1) -> list[tuple[float, float]]:
    """(time, loudness 0..1) of local loudness peaks in the file's audio, loudest first."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", path, "-vn", "-ac", "1", "-ar", "8000",
                          "-f", "s16le", "pipe:1"], capture_output=True, timeout=300).stdout
    a = np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0
    n = int(8000 * hop)
    if len(a) < n * 5:
        return []
    frames = a[: len(a) // n * n].reshape(-1, n)
    rms = np.sqrt((frames ** 2).mean(axis=1) + 1e-12)
    db = 20 * np.log10(rms)
    floor, top = np.percentile(db, 20), db.max()
    if top - floor < 3:                         # flat audio: nothing stands out
        return []
    norm = np.clip((db - floor) / (top - floor), 0, 1)
    out = []
    for i in range(2, len(norm) - 2):
        if norm[i] >= 0.72 and norm[i] == norm[i - 2:i + 3].max():
            out.append((round(i * hop, 2), float(norm[i])))
    return sorted(out, key=lambda p: -p[1])


def plan_events(words: list[dict], duration: float, peaks: list[tuple[float, float]], style: str = "hype",
                emphasis: tuple[str, ...] = (), keywords: tuple[str, ...] = (), seed: int = 0) -> Plan:
    """Pick the moments to hit. Words are short-relative ({"w", "s", "e"}); nothing lands in the last 0.6 s."""
    st = STYLES.get(style) or STYLES["hype"]
    rnd = random.Random(seed)
    want = {w.lower().strip(".,!?\"'") for w in (*emphasis, *keywords) if w}
    end = duration - 0.6
    marks: list[float] = []

    def free(t: float, gap: float) -> bool:
        return 0.25 <= t <= end and all(abs(t - m) >= gap for m in marks)

    # 1. emphasised words, in order of appearance
    for w in words or []:
        text = str(w.get("w") or w.get("word") or "").lower().strip(".,!?\"'")
        t = float(w.get("s", w.get("start", 0)))
        if text and any(k == text or (" " in k and k in text) for k in want) and free(t, st["gap"]):
            marks.append(t)
    # 2. the loudest moments fill the gaps
    for t, _ in peaks:
        if free(t, st["gap"]):
            marks.append(t)
    # 3. a steady pace where nothing stands out (the references never go 5 s without a hit)
    t = 0.4
    while t < end:
        if free(t, st["gap"] * 1.6):
            marks.append(t)
        t += st["gap"] * 1.6 + rnd.uniform(0, 0.6)
    plan = Plan([Event(m, "punch") for m in sorted(marks)])
    loud = [p for p in peaks if 0.25 <= p[0] <= end][: st["flashes"]]
    colors = st["flash_colors"] or ("#ffffff",)
    for i, (t, s) in enumerate(sorted(loud)):
        plan.events.append(Event(t, "flash", colors[i % len(colors)], s))
    for t, s in loud[: st["shake"]]:
        if s >= 0.85:
            plan.events.append(Event(t, "shake", strength=s))
    plan.events.sort(key=lambda e: e.t)
    return plan


# ---------------------------------------------------------------- picture
def _zoom_expr(punches: list[Event], zoom: float) -> str:
    """Scale factor over time: snap in over 0.08 s, hold 0.25 s, ease back over 0.4 s."""
    if not punches:
        return "1"
    a = zoom - 1
    parts = []
    for e in punches:
        t0, t1, t2, t3 = e.t, e.t + 0.08, e.t + 0.33, e.t + 0.73
        parts.append(f"if(between(t,{t0:.3f},{t1:.3f}),(t-{t0:.3f})/0.08,"
                     f"if(between(t,{t1:.3f},{t2:.3f}),1,"
                     f"if(between(t,{t2:.3f},{t3:.3f}),1-(t-{t2:.3f})/0.4,0)))")
    return f"1+{a:.4f}*min(1,{'+'.join(parts)})"


def _shake_expr(shakes: list[Event], axis: int) -> str:
    if not shakes:
        return "0"
    f = 47 if axis == 0 else 53
    parts = [f"between(t,{e.t:.3f},{e.t + 0.35:.3f})*{14 * e.strength:.1f}*sin({f}*t)" for e in shakes]
    return "+".join(parts)


def video_filter(plan: Plan, W: int, H: int, style: str = "hype") -> str:
    st = STYLES.get(style) or STYLES["hype"]
    z = _zoom_expr(plan.of("punch"), st["zoom"])
    sx, sy = _shake_expr(plan.of("shake"), 0), _shake_expr(plan.of("shake"), 1)
    pad = 1.04 if plan.of("shake") else 1.0          # a little extra so the shake never shows an edge
    chain = [f"scale=w='trunc({W}*{pad}*({z})/2)*2':h='trunc({H}*{pad}*({z})/2)*2':eval=frame:flags=bicubic",
             f"crop={W}:{H}:x='(iw-{W})/2+({sx})':y='(ih-{H})/2+({sy})'"]
    for e in plan.of("flash"):
        c = e.color.lstrip("#")
        chain.append(f"drawbox=x=0:y=0:w=iw:h=ih:color=0x{c}@0.50:t=fill:enable='between(t,{e.t:.3f},{e.t + 0.06:.3f})'")
        chain.append(f"drawbox=x=0:y=0:w=iw:h=ih:color=0x{c}@0.22:t=fill:enable='between(t,{e.t + 0.06:.3f},{e.t + 0.16:.3f})'")
    chain.append("setsar=1")
    return ",".join(chain)


# ---------------------------------------------------------------- sound
def sfx_dir() -> str:
    return os.environ.get("RECAPLY_SFX_DIR") or os.path.join(BASE_DIR, "assets", "sfx")


def _write_wav(path: str, x: np.ndarray, sr: int = 48000) -> None:
    x = np.clip(x, -1, 1)
    data = (np.stack([x, x], axis=1) * 32767).astype(np.int16)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(data.tobytes())


def _lowpass_sweep(noise: np.ndarray, cut: np.ndarray, sr: int) -> np.ndarray:
    out = np.empty_like(noise)
    y = 0.0
    for i, v in enumerate(noise):                      # one-pole low-pass, cutoff moving per sample
        a = 1 - math.exp(-2 * math.pi * cut[i] / sr)
        y += a * (v - y)
        out[i] = y
    return out


def generated(kind: str) -> str:
    """A small generated sound effect (made once, kept in the data folder)."""
    from recaply.settings import settings
    path = os.path.join(settings.data_dir, "sfx_generated", f"{kind}.wav")
    if os.path.exists(path):
        return path
    sr = 48000
    rng = np.random.default_rng(7)
    if kind == "whoosh":
        n = int(sr * 0.45)
        t = np.linspace(0, 1, n)
        env = np.sin(np.pi * t) ** 2
        x = _lowpass_sweep(rng.uniform(-1, 1, n), 300 + 5200 * np.sin(np.pi * t) ** 2, sr) * env * 2.2
    elif kind == "impact":
        n = int(sr * 0.7)
        t = np.arange(n) / sr
        body = np.sin(2 * np.pi * (48 + 60 * np.exp(-t * 18)) * t) * np.exp(-t * 6)
        crack = _lowpass_sweep(rng.uniform(-1, 1, n), np.full(n, 2500.0), sr) * np.exp(-t * 30) * 1.5
        x = (body + crack) * 0.9
    else:                                                 # riser
        n = int(sr * 1.4)
        t = np.linspace(0, 1, n)
        x = (_lowpass_sweep(rng.uniform(-1, 1, n), 200 + 7000 * t ** 2, sr) * 1.5
             + 0.25 * np.sin(2 * np.pi * (200 + 600 * t ** 2) * t * 1.4)) * t ** 1.5
    _write_wav(path, x / (np.abs(x).max() or 1) * 0.9, sr)
    return path


def sfx(kind: str, n: int = 0) -> str:
    """A sound effect of this kind: one of your files in assets/sfx/<kind>/ (rotated), else a generated one."""
    d = os.path.join(sfx_dir(), kind)
    try:
        own = sorted(f for f in os.listdir(d) if f.lower().endswith(SFX_EXTS))
    except OSError:
        own = []
    return os.path.join(d, own[n % len(own)]) if own else generated(kind)


# ---------------------------------------------------------------- the pass
def apply(src: str, dst: str, plan: Plan, style: str = "hype", sound: bool = True) -> None:
    """Write `dst`: `src` with the planned zooms / flashes / shakes and their sound effects."""
    import editor
    st = STYLES.get(style) or STYLES["hype"]
    meta = editor.probe(src)
    W, H = meta["w"], meta["h"]
    vf = video_filter(plan, W, H, style)
    cues: list[tuple[str, float]] = []
    if sound and st["sfx"] > 0:
        for i, e in enumerate(plan.of("punch")):
            cues.append((sfx("whoosh", i), max(0.0, e.t - 0.18)))
        for i, e in enumerate(plan.of("flash")):
            cues.append((sfx("impact", i), e.t))
    inputs = ["-i", src]
    for path, _ in cues:
        inputs += ["-i", path]
    graph = f"[0:v]{vf}[v]"
    amap: list[str] = []
    if cues:
        mixes = []
        for k, (_, t) in enumerate(cues, 1):
            ms = int(t * 1000)
            graph += (f";[{k}:a]aresample=48000,aformat=channel_layouts=stereo,"
                      f"volume={st['sfx']:.2f},adelay={ms}|{ms}[s{k}]")
            mixes.append(f"[s{k}]")
        base = "[0:a]aresample=48000,aformat=channel_layouts=stereo[base];" if meta["audio"] else \
            f"anullsrc=r=48000:cl=stereo,atrim=0:{meta['duration']:.3f}[base];"
        graph += f";{base}[base]{''.join(mixes)}amix=inputs={len(mixes) + 1}:duration=first:normalize=0[a]"
        amap = ["-map", "[a]", "-c:a", "aac", "-b:a", "192k"]
    elif meta["audio"]:
        amap = ["-map", "0:a:0", "-c:a", "copy"]
    encoders = [editor.h264_encoder()]
    if encoders[0] != "libx264":
        encoders.append("libx264")
    tmp = dst + ".part.mp4"
    err = ""
    for enc in encoders:
        cmd = ["ffmpeg", "-v", "error", "-nostdin", "-y", *inputs, "-filter_complex", graph, "-map", "[v]",
               *amap, "-c:v", enc, *editor.ENCODER_ARGS[enc], "-r", str(meta.get("fps") or 30),
               "-t", f"{meta['duration']:.3f}", "-movflags", "+faststart", tmp]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode == 0 and os.path.exists(tmp):
            os.replace(tmp, dst)
            return
        err = r.stderr
    raise RuntimeError(f"Effects pass failed: {err.strip()[-300:]}")


def measure_lufs(path: str) -> float | None:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-i", path, "-vn", "-af", "ebur128", "-f", "null", "-"],
                       capture_output=True, text=True)
    val = None
    for line in r.stderr.splitlines():
        s = line.strip()
        if s.startswith("I:") and "LUFS" in s:
            try:
                val = float(s.split()[1])
            except (IndexError, ValueError):
                pass
    return val


def loudness(path: str, target: float = TARGET_LUFS) -> float | None:
    """Normalise the file's audio in place to `target` LUFS (picture copied), two-pass so short clips land on
    target too. Returns the measured result."""
    import json

    import editor
    if not editor.probe(path)["audio"]:
        return None
    first = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-i", path, "-vn",
                            "-af", f"loudnorm=I={target}:TP=-1.0:LRA=11:print_format=json", "-f", "null", "-"],
                           capture_output=True, text=True)
    filt = f"loudnorm=I={target}:TP=-1.0:LRA=11"
    try:
        m = json.loads(first.stderr[first.stderr.rindex("{"):first.stderr.rindex("}") + 1])
        if float(m["input_i"]) > -70:
            filt += (f":measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}"
                     f":measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true")
    except (ValueError, KeyError):
        pass
    tmp = path + ".loud.mp4"
    r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", path, "-map", "0:v:0", "-map", "0:a:0",
                        "-c:v", "copy", "-af", f"{filt},aresample=48000",
                        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", tmp], capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(tmp):
        log.warning("loudness pass failed", error=r.stderr.strip()[-200:])
        return None
    os.replace(tmp, path)
    return measure_lufs(path)
