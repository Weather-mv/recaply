"""
The "clipping" edit, directed like a human editor would: the picture only moves when something happens.

What the reference reels actually do (frame by frame, 2026-11-29):

    * a framing is HELD for a whole sentence; it changes on a cut, not with a bounce-in-and-out
    * calm talk: wide, with a jump cut to a medium framing now and then on a sentence boundary
    * a strong line / shout: a hard cut to a tight framing on the face (sometimes a little tilted)
    * the one big moment: tighter still, white flash, speed lines, a short shake, a boom
    * a build-up ("wait for it", rising voice): a slow push in that ends on the big moment
    * after a hit: back out (a hard cut, or a quick pull-out with a reverse whoosh)
    * colour washes carry the emotion: red = violence / anger, yellow = shock, green = winning
    * nothing repeats on a timer: hits come from the voice and the words, and quiet parts stay quiet

So the pass works in three steps:

    sig  = fx.analyse(clean_video, words, emphasis, keywords, layout)   # energy, phrases, face, emotion
    plan = fx.direct(sig, style="hype", seed=clip_id)                   # shots + effects + sound cues
    fx.apply(clean_video, dst, plan)                                    # frame by frame (OpenCV) + SFX mix

`clean_video` is the reframed short WITHOUT text: captions and the title are laid on afterwards, so they stay
still while the picture zooms (as in CapCut). Sound effects come from `assets/sfx/<kind>/` (rotated), else
small generated ones. `cold_open()` puts the climax in front of the short (the hook), `loudness()` sets -14 LUFS.
"""

from __future__ import annotations

import math
import os
import random
import re
import subprocess
import wave
from dataclasses import dataclass, field

import numpy as np

from config import BASE_DIR
from recaply.log import get_logger

log = get_logger("render.fx")

SFX_KINDS = ("whoosh", "impact", "boom", "riser", "pullout", "rewind", "ding", "glitch")
SFX_EXTS = (".wav", ".mp3", ".ogg", ".m4a", ".flac")
TARGET_LUFS = -14.0
HOP = 0.05

STYLES: dict[str, dict] = {
    # med/tight/xtight: framing scales; hit_every: at most one hit per this many seconds; jump: seconds a calm
    # framing is held before a jump cut is allowed (0 = never); tilt: degrees on tight shots
    "hype": {"label": "Hype (gaming, reactions)", "med": 1.12, "tight": 1.30, "xtight": 1.46, "hit_every": 4.5,
             "jump": 4.5, "tilt": 2.2, "washes": True, "lines": True, "shake": True, "sfx": 1.0, "push": True},
    "punch": {"label": "Podcast punch", "med": 1.10, "tight": 1.22, "xtight": 1.32, "hit_every": 7.0,
              "jump": 5.5, "tilt": 0.0, "washes": False, "lines": False, "shake": False, "sfx": 0.7, "push": True},
    "music": {"label": "Music-led", "med": 1.06, "tight": 1.12, "xtight": 1.18, "hit_every": 10.0,
              "jump": 0.0, "tilt": 0.0, "washes": False, "lines": False, "shake": False, "sfx": 0.0, "push": True},
}
CAM_LAYOUTS = ("split", "split_bottom", "pip")

# words that carry an emotion -> the wash colour (BGR is made later)
RED = {"kill", "killed", "kills", "dead", "die", "died", "dies", "crash", "crashed", "punch", "punched", "shot", "shoot",
       "shooting", "blood", "fuck", "fucking", "f**king", "fu**ing", "damn", "hell", "cops", "police", "busted",
       "explode", "exploded", "boom", "wrecked", "destroyed", "hate", "mad", "angry", "rage", "stop", "run", "wasted"}
YELLOW = {"what", "wow", "insane", "crazy", "bro", "omg", "god", "huh", "unbelievable", "impossible", "wtf", "holy",
          "yo", "bruh", "nah", "no", "lol", "haha", "dude", "wait", "seriously", "really", "actually", "literally"}
GREEN = {"yes", "win", "won", "winner", "lets", "let's", "money", "rich", "free", "congratulations", "congrats", "gg",
         "clutch", "easy", "perfect", "finally", "love", "best", "gift", "dream", "goat", "w", "dub", "japan", "paid"}
BUILD = ("wait for it", "watch this", "guess what", "look at this", "hold on", "check this", "here we go",
         "ready", "watch", "three two one", "you won't believe", "and then")
COLORS = {"red": (40, 40, 235), "yellow": (40, 225, 255), "green": (80, 230, 60), "white": (255, 255, 255)}


def _norm_word(w: str) -> str:
    return re.sub(r"[^\w*']+", "", str(w or "").lower())


# ================================================================ analysis
@dataclass
class Phrase:
    t0: float
    t1: float
    text: str = ""
    punch: float = 0.0            # the strongest moment inside (where a cut lands)
    peak: float = 0.0             # loudest energy 0..1
    intensity: float = 0.0
    emotion: str = ""             # "red" | "yellow" | "green" | ""
    build: bool = False
    sentence_start: bool = True


@dataclass
class Signals:
    duration: float
    energy: np.ndarray
    phrases: list[Phrase]
    anchor: tuple[float, float] = (0.5, 0.42)   # the face (or centre of interest), fractions of the frame
    layout: str = "face"
    fps: float = 30.0


def db_curve(path: str, hop: float = HOP) -> np.ndarray:
    """Loudness in dBFS per `hop` seconds (lightly smoothed)."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", path, "-vn", "-ac", "1", "-ar", "8000",
                          "-f", "s16le", "pipe:1"], capture_output=True, timeout=300).stdout
    a = np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0
    n = int(8000 * hop)
    if len(a) < n * 4:
        return np.zeros(0, np.float32)
    frames = a[: len(a) // n * n].reshape(-1, n)
    db = 20 * np.log10(np.sqrt((frames ** 2).mean(axis=1) + 1e-10))
    return np.convolve(db, np.array([0.25, 0.5, 0.25]), mode="same").astype(np.float32)


def energy_curve(path: str, hop: float = HOP) -> np.ndarray:
    """Loudness per `hop` seconds, 0..1 (10th percentile -> 0, 99th -> 1), lightly smoothed."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", path, "-vn", "-ac", "1", "-ar", "8000",
                          "-f", "s16le", "pipe:1"], capture_output=True, timeout=300).stdout
    a = np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0
    n = int(8000 * hop)
    if len(a) < n * 4:
        return np.zeros(0, np.float32)
    frames = a[: len(a) // n * n].reshape(-1, n)
    db = 20 * np.log10(np.sqrt((frames ** 2).mean(axis=1) + 1e-10))
    lo, hi = np.percentile(db, 10), np.percentile(db, 99)
    if hi - lo < 3:
        return np.zeros(len(db), np.float32)
    e = np.clip((db - lo) / (hi - lo), 0, 1)
    k = np.array([0.25, 0.5, 0.25])
    return np.convolve(e, k, mode="same").astype(np.float32)


def audio_peaks(path: str, hop: float = 0.1) -> list[tuple[float, float]]:
    """(time, loudness 0..1) of local loudness peaks, loudest first (used by the teaser and the agent's checks)."""
    e = energy_curve(path, hop)
    out = [(round(i * hop, 2), float(e[i])) for i in range(2, len(e) - 2)
           if e[i] >= 0.72 and e[i] == e[i - 2:i + 3].max()]
    return sorted(out, key=lambda p: -p[1])


def _span(e: np.ndarray, t0: float, t1: float) -> np.ndarray:
    i0, i1 = int(t0 / HOP), max(int(t0 / HOP) + 1, int(math.ceil(t1 / HOP)))
    return e[i0:i1] if len(e) else e


def _phrases_from_words(words: list[dict], duration: float) -> list[list[dict]]:
    groups: list[list[dict]] = []
    cur: list[dict] = []
    for w in words:
        s, e = float(w.get("s", w.get("start", 0))), float(w.get("e", w.get("end", 0)))
        if s >= duration:
            break
        if cur:
            gap = s - float(cur[-1].get("e", cur[-1].get("end", 0)))
            text = str(cur[-1].get("w") or cur[-1].get("word") or "")
            span = e - float(cur[0].get("s", cur[0].get("start", 0)))
            if gap >= 0.3 or text.rstrip().endswith((".", "!", "?", ",")) or span > 3.2 or len(cur) >= 8:
                groups.append(cur)
                cur = []
        cur.append(w)
    if cur:
        groups.append(cur)
    return groups


def _phrases_from_energy(e: np.ndarray, duration: float) -> list[tuple[float, float]]:
    """No speech (pure gameplay): cut the short into ~2.5 s pieces at the quietest nearby moments."""
    out, t = [], 0.0
    while t < duration - 0.5:
        target = t + 2.5
        if target >= duration - 1.0:
            out.append((t, duration))
            break
        seg = _span(e, target - 0.6, target + 0.6)
        cut = target - 0.6 + (int(np.argmin(seg)) * HOP if len(seg) else 0.6)
        out.append((t, cut))
        t = cut
    return out or [(0.0, duration)]


def find_anchor(path: str, duration: float, layout: str, split_ratio: float = 0.42) -> tuple[float, float]:
    """Where to zoom: the cam pane's centre in cam layouts, else the main face (median over the short)."""
    if layout == "split":
        return 0.5, split_ratio * 0.5
    if layout == "split_bottom":
        return 0.5, 1 - split_ratio * 0.5
    if layout == "pip":
        return 0.5, 0.2
    try:
        from recaply.render import reframe
        samples = reframe.sample_frames(path, duration, fps=1.0, width=360)
        pts = []
        for fs in reframe.detect_faces(samples):
            if fs:
                f = max(fs, key=lambda f: f[2] * f[3] * f[4])
                pts.append((f[0], f[1]))
        if len(pts) >= max(2, len(samples.frames) // 4):
            xs, ys = zip(*pts)
            return float(np.median(xs)), float(np.median(ys))
    except Exception as e:  # noqa: BLE001 — no face model / no frames: zoom on the usual face spot
        log.warning("face anchor failed", error=str(e)[:160])
    return 0.5, 0.42


def _loud(db: np.ndarray, t0: float, t1: float) -> float:
    """A stretch's loudness: the mean of its 3 loudest hops (dB)."""
    seg = _span(db, t0, t1)
    if not len(seg):
        return -90.0
    return float(np.sort(seg)[-3:].mean())


def _onset(db: np.ndarray, t0: float, t1: float) -> float:
    """The biggest sudden jump in loudness inside a stretch (dB over 0.3 s): crashes, shots, a sudden shout."""
    i0, i1 = int(t0 / HOP), int(math.ceil(t1 / HOP))
    lag = int(0.3 / HOP)
    best = 0.0
    for i in range(max(lag, i0), min(len(db), i1)):
        best = max(best, float(db[i] - db[i - lag:i].min()))
    return best


def analyse(path: str, words: list[dict] | None, emphasis: tuple[str, ...] = (), keywords: tuple[str, ...] = (),
            layout: str = "face", split_ratio: float = 0.42) -> Signals:
    """
    The short's beats. Loudness is judged against the short itself (a streamer who shouts the whole time
    still has louder and quieter lines), sudden jumps count (crashes, gunshots), and stretches without
    speech (gameplay) become their own phrases.
    """
    import editor
    meta = editor.probe(path)
    dur = float(meta["duration"])
    db = db_curve(path) if meta["audio"] else np.zeros(0, np.float32)
    if len(db) == 0:
        db = np.full(int(dur / HOP) + 1, -60.0, np.float32)
    e = np.clip((db - np.percentile(db, 10)) / max(3.0, np.percentile(db, 99) - np.percentile(db, 10)), 0, 1)
    want = {_norm_word(w) for k in (*emphasis, *keywords) for w in str(k).split() if w}
    raw_phrases: list[dict] = []
    for g in _phrases_from_words(words or [], dur):
        t0 = float(g[0].get("s", g[0].get("start", 0)))
        t1 = min(dur, max(t0 + 0.15, float(g[-1].get("e", g[-1].get("end", t0 + 0.3)))))
        raw_phrases.append({"t0": t0, "t1": t1, "words": g})
    # gaps without speech (gameplay, action): energy phrases
    filled: list[dict] = []
    cursor = 0.0
    for rp in raw_phrases + [{"t0": dur, "t1": dur, "words": None}]:
        if rp["t0"] - cursor >= 2.0:
            for a, b in _phrases_from_energy(_span(e, cursor, rp["t0"]), rp["t0"] - cursor):
                filled.append({"t0": cursor + a, "t1": cursor + b, "words": []})
        if rp["words"] is not None:
            filled.append(rp)
            cursor = rp["t1"]
    louds = np.array([_loud(db, p["t0"], p["t1"]) for p in filled]) if filled else np.zeros(0)
    med = float(np.median(louds)) if len(louds) else -30.0
    spread = max(2.0, float(np.std(louds))) if len(louds) else 3.0
    phrases: list[Phrase] = []
    prev_text = "."
    for p, loud in zip(filled, louds):
        t0, t1, g = p["t0"], p["t1"], p["words"]
        rel = float(np.clip(0.5 + (loud - med) / spread * 0.28, 0, 1))      # 0.5 = this short's usual loudness
        jump = min(1.0, _onset(db, t0, t1) / 18.0)
        seg = _span(e, t0, t1)
        if g:
            raw = [str(w.get("w") or w.get("word") or "") for w in g]
            low = [_norm_word(w) for w in raw]
            text = " ".join(raw).strip()
            best_t, best_v = t0, -1.0
            for w, n in zip(g, low):
                s_, en = float(w.get("s", w.get("start", t0))), float(w.get("e", w.get("end", t0)))
                v = _loud(db, s_, max(en, s_ + 0.1)) / 10 + (1.5 if n in want else 0) \
                    + (0.8 if n in RED | YELLOW | GREEN else 0) + (0.5 if str(w.get("w", "")).endswith("!") else 0)
                if v > best_v:
                    best_t, best_v = s_, v
            emph = sum(1 for n in low if n in want) + sum(1 for r in raw if r.endswith("!"))
            emo = next((c for c, lex in (("red", RED), ("green", GREEN), ("yellow", YELLOW))
                        if any(n in lex for n in low)), "")
            ltext = " " + " ".join(low) + " "
            build = any(f" {b} " in ltext for b in BUILD)
            shout = sum(1 for r in raw if r.isupper() and len(r) > 1) >= max(1, len(raw) // 2)
            intensity = 0.5 * rel + 0.15 * jump + 0.2 * min(1.0, emph / 2) + 0.1 * (1.0 if emo else 0.0) \
                + 0.05 * (1.0 if ("!" in text or shout) else 0.0)
            sentence = prev_text.endswith((".", "!", "?")) or (phrases and t0 - phrases[-1].t1 > 0.45) or not phrases
            phrases.append(Phrase(t0, t1, text, best_t, rel, round(intensity, 3), emo, build, bool(sentence)))
            prev_text = text
        else:
            punch = t0 + (int(np.argmax(seg)) * HOP if len(seg) else 0.0)
            intensity = 0.5 * rel + 0.22 * jump          # game noise counts, a reaction counts more
            phrases.append(Phrase(t0, t1, "", punch, rel, round(intensity, 3), "", False, True))
            prev_text = "."
    anchor = find_anchor(path, dur, layout, split_ratio)
    return Signals(dur, e.astype(np.float32), phrases, anchor, layout, float(meta.get("fps") or 30))


# ================================================================ directing
@dataclass
class Shot:
    t: float                      # starts here
    scale: float = 1.0
    dx: float = 0.0               # extra horizontal offset, share of the width
    rot: float = 0.0              # degrees
    move: str = "cut"             # "cut" (instant) | "push" (eases over the whole shot) | "pull" (eases over 0.35 s)
    role: str = "calm"


@dataclass
class Event:
    t: float
    kind: str                     # "flash" | "wash" | "lines" | "shake"
    dur: float = 0.3
    color: str = "white"
    strength: float = 1.0


@dataclass
class Cue:
    t: float                      # when the sound's loudest moment should land
    kind: str                     # an SFX_KINDS folder
    gain: float = 0.5
    end: bool = False             # True: the sound should END here (risers)


@dataclass
class Plan:
    shots: list[Shot] = field(default_factory=lambda: [Shot(0.0)])
    events: list[Event] = field(default_factory=list)
    cues: list[Cue] = field(default_factory=list)
    anchor: tuple[float, float] = (0.5, 0.42)
    climax: float | None = None
    style: str = "hype"

    def of(self, kind: str) -> list[Event]:
        return [e for e in self.events if e.kind == kind]

    def as_list(self) -> list[dict]:
        out = [{"t": round(s.t, 2), "kind": f"{s.move}:{s.role}", "scale": round(s.scale, 2)} for s in self.shots[1:]]
        out += [{"t": round(e.t, 2), "kind": e.kind, "color": e.color} for e in self.events]
        return sorted(out, key=lambda d: d["t"])


def direct(sig: Signals, style: str = "hype", seed: int = 0) -> Plan:
    """Decide the shots, effects and sound cues for a short from its signals."""
    st = STYLES.get(style) or STYLES["hype"]
    rnd = random.Random(seed * 7919 + 17)
    cam = sig.layout in CAM_LAYOUTS
    med, tight, xtight = st["med"], st["tight"], st["xtight"]
    tilt_deg = st["tilt"]
    if cam:                     # a stacked cam + gameplay frame: small moves only, no jump cut, no tilted seam
        med, tight, xtight = 1.0, min(tight, 1.12), min(xtight, 1.2)
        tilt_deg = 0.0
    dur, ph = sig.duration, sig.phrases
    plan = Plan(shots=[Shot(0.0, 1.0)], anchor=sig.anchor, style=style)
    if not ph or dur < 3:
        return plan
    end_ok = dur - 0.5

    # 1. the climax and the hits
    ranked = sorted(range(len(ph)), key=lambda i: -ph[i].intensity)
    vals = np.array([p.intensity for p in ph])
    climax = ranked[0] if vals.max() >= 0.5 and (len(vals) < 3 or vals.max() >= np.median(vals) + 0.12) else None
    if climax is not None and not (0.8 <= ph[climax].punch <= end_ok):
        climax = None
    hit_floor = max(0.45, float(np.percentile(vals, 70)))
    max_hits = max(1, int(dur / st["hit_every"]))
    hits: list[int] = []
    for i in ranked:
        if len(hits) >= max_hits:
            break
        if i == climax or ph[i].intensity < hit_floor or not (0.6 <= ph[i].punch <= end_ok):
            continue
        anchors = [ph[j].punch for j in hits] + ([ph[climax].punch] if climax is not None else [])
        if all(abs(ph[i].punch - a) >= 2.2 for a in anchors):
            hits.append(i)
    hits_set = set(hits)
    build_i = None
    if climax is not None and st["push"] and climax > 0:
        prev = ph[climax - 1]
        rising = ph[climax].peak - prev.peak >= 0.15
        if (prev.build or rising) and ph[climax].punch - prev.t0 >= 1.2 and (climax - 1) not in hits_set:
            build_i = climax - 1
    if climax is not None and ph[climax].build and ph[climax].punch - ph[climax].t0 >= 1.2:
        build_i = climax                     # "wait for it ... NOW": the push runs inside the climax phrase

    # 2. shots, phrase by phrase
    shots = plan.shots
    cur = shots[0]
    held_since = 0.0
    last_return = "pull"
    side = rnd.choice((-1, 1))

    def add(s: Shot):
        nonlocal cur, held_since
        if s.t - shots[-1].t < 0.45 and len(shots) > 1:          # too soon after the last change: replace it
            shots[-1] = s
        else:
            shots.append(s)
        cur, held_since = s, s.t

    for i, p in enumerate(ph):
        if i == build_i:
            target = min(xtight - 0.12, cur.scale + 0.16)
            if target > cur.scale + 0.03:
                add(Shot(max(p.t0, 0.0), target, cur.dx, 0.0, "push", "build"))
                plan.cues.append(Cue(ph[climax].punch, "riser", 0.45 * st["sfx"], end=True))
        if i == climax:
            t = p.punch if p.punch - p.t0 >= 0.4 or i == build_i else p.t0
            tilt = rnd.choice((-1, 1)) * tilt_deg if tilt_deg else 0.0
            add(Shot(t, xtight, 0.0, tilt, "cut", "climax"))
            plan.climax = t
            plan.events.append(Event(t, "flash", 0.16, "white"))
            if st["lines"]:
                plan.events.append(Event(t, "lines", 0.55))
            if st["shake"]:
                plan.events.append(Event(t, "shake", 0.4, strength=min(1.0, 0.6 + p.peak * 0.5)))
            if st["washes"]:
                plan.events.append(Event(t + 0.05, "wash", 0.45, p.emotion or "yellow"))
            plan.cues.append(Cue(t, "boom", 0.75 * st["sfx"]))
            continue
        if i in hits_set:
            t = p.punch if p.punch - p.t0 >= 0.4 else p.t0
            tilt = rnd.choice((-1, 1)) * tilt_deg * 0.7 if tilt_deg and rnd.random() < 0.35 else 0.0
            dx = rnd.choice((-0.04, 0.0, 0.04)) if not cam else 0.0
            add(Shot(t, tight + rnd.uniform(-0.03, 0.03), dx, tilt, "cut", "hit"))
            plan.cues.append(Cue(t, "impact", 0.55 * st["sfx"]))
            if st["washes"] and p.emotion and all(abs(t - e.t) >= 4.0 for e in plan.of("wash")):
                plan.events.append(Event(t, "wash", 0.4, p.emotion))
                if p.emotion == "green":
                    plan.cues.append(Cue(t + 0.02, "ding", 0.3 * st["sfx"]))
            elif st["lines"] and p.peak >= 0.92 and not plan.of("lines"):
                plan.events.append(Event(t, "lines", 0.4))
                plan.cues.append(Cue(t, "whoosh", 0.35 * st["sfx"]))
            continue
        if i == build_i:
            continue
        # a calm phrase: come back out after a hit (held at least ~1 s), otherwise hold (jump-cut now and then)
        if cur.role in ("hit", "climax") and p.t0 - cur.t < (1.6 if cur.role == "climax" else 1.0):
            continue
        if cur.role in ("hit", "climax", "build"):
            if last_return == "cut" and cur.role != "build":
                add(Shot(p.t0, 1.0, 0.0, 0.0, "pull", "calm"))
                plan.cues.append(Cue(p.t0 + 0.3, "pullout", 0.3 * st["sfx"]))
                last_return = "pull"
            else:
                add(Shot(p.t0, 1.0, 0.0, 0.0, "cut", "calm"))
                last_return = "cut"
        elif st["jump"] and not cam and p.sentence_start and p.t0 - held_since >= st["jump"] \
                and p.t0 < end_ok - 1.5:
            if cur.scale > 1.01:
                add(Shot(p.t0, 1.0, 0.0, 0.0, "cut", "calm"))
            else:
                side = -side
                add(Shot(p.t0, med, 0.035 * side, 0.0, "cut", "calm"))
    plan.events.sort(key=lambda e: e.t)
    plan.cues = [c for c in plan.cues if 0 <= c.t <= dur]
    return plan


# Kept for old callers: the same plan from words + duration + peaks, without a video file.
def plan_events(words, duration, peaks, style="hype", emphasis=(), keywords=(), seed=0, layout="face") -> Plan:
    e = np.zeros(int(duration / HOP) + 2, np.float32)
    for t, v in peaks:
        i = int(t / HOP)
        e[max(0, i - 2): i + 3] = np.maximum(e[max(0, i - 2): i + 3], v)
    sig = Signals(duration, e, [], (0.5, 0.42), layout)
    want = {_norm_word(w) for k in (*emphasis, *keywords) for w in str(k).split() if w}
    for g in _phrases_from_words(words or [], duration):
        t0, t1 = float(g[0].get("s", 0)), float(g[-1].get("e", 0))
        seg = _span(e, t0, t1)
        raw = [str(w.get("w") or "") for w in g]
        emph = sum(1 for r in raw if _norm_word(r) in want)
        peak = float(seg.max()) if len(seg) else 0.0
        sig.phrases.append(Phrase(t0, t1, " ".join(raw), t0, peak, 0.55 * peak + 0.2 * min(1, emph / 2)))
    if not sig.phrases:
        sig.phrases = [Phrase(a, b, "", a + (int(np.argmax(_span(e, a, b))) * HOP), float(_span(e, a, b).max()),
                              float(_span(e, a, b).max()) * 0.8) for a, b in _phrases_from_energy(e, duration)]
    return direct(sig, style, seed)


# ================================================================ picture
def _ease(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def framing_at(plan: Plan, t: float) -> tuple[float, float, float]:
    """(scale, dx, rot) at time t."""
    shots = plan.shots
    k = 0
    for i, s in enumerate(shots):
        if s.t <= t:
            k = i
        else:
            break
    s = shots[k]
    if k == 0 or s.move == "cut":
        return s.scale, s.dx, s.rot
    p = shots[k - 1]
    if s.move == "pull":
        a = _ease((t - s.t) / 0.35)
    else:                                                    # push: across the whole shot
        nxt = shots[k + 1].t if k + 1 < len(shots) else s.t + 2.0
        a = _ease((t - s.t) / max(0.3, nxt - s.t)) if s.role != "build" else ((t - s.t) / max(0.3, nxt - s.t)) ** 1.6
        a = min(1.0, a)
    # the push starts from where the previous shot ended
    ps, pdx, prot = p.scale, p.dx, p.rot
    return ps + (s.scale - ps) * a, pdx + (s.dx - pdx) * a, prot + (s.rot - prot) * a


def _matrix(W: int, H: int, scale: float, dx: float, rot: float, anchor: tuple[float, float],
            shake: tuple[float, float] = (0.0, 0.0)) -> np.ndarray:
    """Affine output<-input: zoom `scale` towards the anchor, the subject pulled a little to the centre."""
    ax, ay = anchor[0] * W, anchor[1] * H
    # where the anchor ends up on screen: a third of the way to the frame centre, as zoom grows
    k = min(1.0, (scale - 1) / 0.5)
    px = ax + (W * 0.5 - ax) * 0.35 * k + dx * W
    py = ay + (H * 0.45 - ay) * 0.35 * k
    s = scale
    if rot:                         # a tilted frame needs a little more zoom so no corner shows

        s = scale * (math.cos(math.radians(abs(rot))) + math.sin(math.radians(abs(rot))) * max(W, H) / min(W, H))
    tx, ty = px - s * ax, py - s * ay
    # keep the picture covering the frame (no edges) when not rotated
    tx = min(0.0, max(W - s * W, tx))
    ty = min(0.0, max(H - s * H, ty))
    M = np.array([[s, 0, tx], [0, s, ty]], np.float64)
    if rot:
        import cv2
        R = cv2.getRotationMatrix2D((W / 2, H / 2), rot, 1.0)
        M = R @ np.vstack([M, [0, 0, 1]])
    M[0, 2] += shake[0]
    M[1, 2] += shake[1]
    return M


def speed_lines(W: int, H: int, variant: int = 0) -> np.ndarray:
    """An alpha mask (float32 0..1) of anime speed lines around a clear centre."""
    import cv2
    rng = np.random.default_rng(100 + variant)
    m = np.zeros((H, W), np.float32)
    cx, cy = W / 2, H * 0.45
    R = math.hypot(W, H)
    for _ in range(90):
        a = rng.uniform(0, 2 * math.pi)
        k = rng.uniform(0.92, 1.12)                       # the lines start on an ellipse around the subject
        x0, y0 = cx + math.cos(a) * W * 0.40 * k, cy + math.sin(a) * H * 0.36 * k
        x1, y1 = cx + math.cos(a) * R, cy + math.sin(a) * R
        cv2.line(m, (int(x0), int(y0)), (int(x1), int(y1)), float(rng.uniform(0.5, 1.0)),
                 int(rng.integers(2, max(3, W // 160))), cv2.LINE_AA)
    m = cv2.GaussianBlur(m, (0, 0), max(1.0, W / 900))
    return np.clip(m, 0, 1)


def _blend(frame: np.ndarray, color: tuple[int, int, int], alpha: float, mask: np.ndarray | None = None) -> np.ndarray:
    import cv2
    if alpha <= 0.004:
        return frame
    if mask is None:
        solid = np.empty_like(frame)
        solid[:] = color
        return cv2.addWeighted(frame, 1 - alpha, solid, alpha, 0)
    a = (mask * alpha)[..., None]
    return (frame.astype(np.float32) * (1 - a) + np.array(color, np.float32) * a).astype(np.uint8)


def _env(t: float, start: float, dur: float, attack: float = 0.03) -> float:
    """0..1: quick in, eased out over `dur`."""
    x = t - start
    if x < 0 or x > dur:
        return 0.0
    if x < attack:
        return x / attack
    return (1 - (x - attack) / max(1e-3, dur - attack)) ** 1.5


def render_frame(frame: np.ndarray, plan: Plan, t: float, W: int, H: int, lines: list[np.ndarray]) -> np.ndarray:
    import cv2
    scale, dx, rot = framing_at(plan, t)
    sx = sy = 0.0
    for e in plan.of("shake"):
        a = _env(t, e.t, e.dur, 0.01)
        if a:
            amp = 0.016 * min(W, H) * e.strength * a
            sx += amp * math.sin((t - e.t) * 71)
            sy += amp * math.sin((t - e.t) * 53 + 1.3)
    if abs(scale - 1) > 1e-3 or rot or sx or sy or dx:
        if sx or sy:
            scale = max(scale, 1.04)                                 # room for the shake
        M = _matrix(W, H, scale, dx, rot, plan.anchor, (sx, sy))
        frame = cv2.warpAffine(frame, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT101)
    for e in plan.events:
        if e.kind == "wash":
            frame = _blend(frame, COLORS.get(e.color, COLORS["yellow"]), 0.42 * _env(t, e.t, e.dur, 0.02))
        elif e.kind == "flash":
            frame = _blend(frame, COLORS["white"], 0.85 * _env(t, e.t, e.dur, 0.01))
        elif e.kind == "lines" and lines:
            a = _env(t, e.t, e.dur, 0.02)
            if a:
                frame = _blend(frame, COLORS["white"], 0.9 * a, lines[int(t * 15) % len(lines)])
    return frame


# ================================================================ sound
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
    for i, v in enumerate(noise):
        a = 1 - math.exp(-2 * math.pi * cut[i] / sr)
        y += a * (v - y)
        out[i] = y
    return out


def generated(kind: str) -> str:
    """A small generated sound effect (made once, kept in the data folder) for when assets/sfx has none."""
    from recaply.settings import settings
    path = os.path.join(settings.data_dir, "sfx_generated", f"{kind}.wav")
    if os.path.exists(path):
        return path
    sr = 48000
    rng = np.random.default_rng(7)
    if kind in ("whoosh", "pullout", "rewind", "glitch"):
        n = int(sr * 0.45)
        t = np.linspace(0, 1, n)
        env = np.sin(np.pi * t) ** 2
        x = _lowpass_sweep(rng.uniform(-1, 1, n), 300 + 5200 * np.sin(np.pi * t) ** 2, sr) * env * 2.2
        if kind in ("pullout", "rewind"):
            x = x[::-1].copy()
    elif kind in ("impact", "boom"):
        n = int(sr * (0.7 if kind == "impact" else 1.2))
        t = np.arange(n) / sr
        body = np.sin(2 * np.pi * (48 + 60 * np.exp(-t * 18)) * t) * np.exp(-t * (6 if kind == "impact" else 3))
        crack = _lowpass_sweep(rng.uniform(-1, 1, n), np.full(n, 2500.0), sr) * np.exp(-t * 30) * 1.5
        x = (body + crack) * 0.9
    elif kind == "ding":
        n = int(sr * 0.4)
        t = np.arange(n) / sr
        x = np.sin(2 * np.pi * 2093 * t) * np.exp(-t * 9)
    else:                                                    # riser
        n = int(sr * 1.4)
        t = np.linspace(0, 1, n)
        x = (_lowpass_sweep(rng.uniform(-1, 1, n), 200 + 7000 * t ** 2, sr) * 1.5
             + 0.25 * np.sin(2 * np.pi * (200 + 600 * t ** 2) * t * 1.4)) * t ** 1.5
    _write_wav(path, x / (np.abs(x).max() or 1) * 0.9, sr)
    return path


def sfx(kind: str, n: int = 0) -> str:
    """A sound effect of this kind: one of the files in assets/sfx/<kind>/ (rotated), else a generated one."""
    d = os.path.join(sfx_dir(), kind)
    try:
        own = sorted(f for f in os.listdir(d) if f.lower().endswith(SFX_EXTS))
    except OSError:
        own = []
    return os.path.join(d, own[n % len(own)]) if own else generated(kind)


_PEAKS: dict[str, tuple[float, float]] = {}


def sfx_timing(path: str) -> tuple[float, float]:
    """(seconds to the loudest moment, length) of a sound file."""
    if path in _PEAKS:
        return _PEAKS[path]
    raw = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", path, "-ac", "1", "-ar", "8000", "-f", "s16le",
                          "pipe:1"], capture_output=True, timeout=60).stdout
    a = np.abs(np.frombuffer(raw, np.int16).astype(np.float32))
    if not len(a):
        return 0.0, 0.0
    n = 80
    env = a[: len(a) // n * n].reshape(-1, n).max(axis=1) if len(a) >= n else a
    _PEAKS[path] = (float(np.argmax(env)) * n / 8000, len(a) / 8000)
    return _PEAKS[path]


def sound_cues(plan: Plan) -> list[tuple[str, float, float]]:
    """(file, start seconds, gain) for each cue, sounds of a kind rotated through the pack."""
    out, count = [], {}
    for c in sorted(plan.cues, key=lambda c: c.t):
        if c.gain <= 0:
            continue
        n = count.get(c.kind, 0)
        count[c.kind] = n + 1
        path = sfx(c.kind, n)
        peak, length = sfx_timing(path)
        start = c.t - length if c.end else c.t - peak
        if start < -0.05:
            if c.end:
                continue                                    # a riser with no room before the hit
            start = 0.0
        out.append((path, max(0.0, start), c.gain))
    return out


def _audio_graph(cues: list[tuple[str, float, float]], first_input: int, has_audio: bool, duration: float,
                 src_index: int) -> tuple[str, list[str]]:
    inputs: list[str] = []
    parts, mixes = [], []
    for k, (path, start, gain) in enumerate(cues):
        idx = first_input + k
        inputs += ["-i", path]
        ms = int(start * 1000)
        parts.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume={gain:.3f},"
                     f"adelay={ms}|{ms}[s{k}]")
        mixes.append(f"[s{k}]")
    base = (f"[{src_index}:a]aresample=48000,aformat=channel_layouts=stereo[base]" if has_audio
            else f"anullsrc=r=48000:cl=stereo,atrim=0:{duration:.3f}[base]")
    graph = ";".join([base, *parts])
    graph += f";[base]{''.join(mixes)}amix=inputs={len(mixes) + 1}:duration=first:normalize=0,alimiter=limit=0.97[a]"
    return graph, inputs


# ================================================================ the pass
HQ_ARGS = {"h264_nvenc": ["-preset", "p5", "-rc", "vbr", "-cq", "19", "-b:v", "12M", "-maxrate", "20M",
                          "-bufsize", "40M", "-pix_fmt", "yuv420p"],
           "libx264": ["-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p"]}


def apply(src: str, dst: str, plan: Plan, style: str = "hype", sound: bool = True) -> None:
    """Write `dst`: `src` with the plan's framing, effects and sound effects (frame by frame with OpenCV)."""
    import editor
    meta = editor.probe(src)
    W, H, fps, dur = meta["w"], meta["h"], float(meta.get("fps") or 30), float(meta["duration"])
    cues = sound_cues(plan) if sound and (STYLES.get(style) or STYLES["hype"])["sfx"] > 0 else []
    lines = [speed_lines(W, H, v) for v in range(3)] if plan.of("lines") else []
    graph, sfx_inputs = _audio_graph(cues, 2, bool(meta["audio"]), dur, 1) if (cues or meta["audio"]) else ("", [])
    encoders = [editor.h264_encoder()]
    if encoders[0] not in HQ_ARGS:
        encoders = ["libx264"]
    elif encoders[0] != "libx264":
        encoders.append("libx264")
    tmp = dst + ".part.mp4"
    err = ""
    for enc in encoders:
        reader = subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", "-i", src, "-an", "-f", "rawvideo",
                                   "-pix_fmt", "bgr24", "-r", f"{fps:.5f}", "pipe:1"],
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        amap = ["-filter_complex", graph, "-map", "0:v", "-map", "[a]", "-c:a", "aac", "-b:a", "192k"] if graph \
            else ["-map", "0:v"]
        cmd = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}",
               "-r", f"{fps:.5f}", "-i", "pipe:0", "-i", src, *sfx_inputs, *amap,
               "-c:v", enc, *HQ_ARGS[enc], "-t", f"{dur:.3f}", "-movflags", "+faststart", tmp]
        errf = open(dst + ".err.txt", "w+", encoding="utf-8", errors="replace")
        # stdout to DEVNULL: inheriting it fails when the app has no console (WinError 50)
        writer = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errf)
        size = W * H * 3
        i = 0
        try:
            while True:
                buf = reader.stdout.read(size)
                if len(buf) < size:
                    break
                frame = np.frombuffer(buf, np.uint8).reshape(H, W, 3)
                out = render_frame(frame, plan, i / fps, W, H, lines)
                writer.stdin.write(np.ascontiguousarray(out).tobytes())
                i += 1
            writer.stdin.close()
        except (BrokenPipeError, OSError):
            pass
        reader.stdout.close()
        reader.wait()
        code = writer.wait()
        errf.seek(0)
        err = errf.read()
        errf.close()
        try:
            os.remove(dst + ".err.txt")
        except OSError:
            pass
        if code == 0 and os.path.exists(tmp) and i > 0:
            os.replace(tmp, dst)
            return
    raise RuntimeError(f"Effects pass failed: {err.strip()[-300:]}")


def cold_open(src: str, dst: str, t: float, pre: float = 1.0, post: float = 1.2) -> float:
    """
    The hook: the big moment (t-pre .. t+post) played first, a white flash and a rewind whoosh, then the
    whole short. Returns the seconds added.
    """
    import editor
    meta = editor.probe(src)
    dur = float(meta["duration"])
    a, b = max(0.0, t - pre), min(dur, t + post)
    seg = b - a
    if seg < 1.2:
        raise ValueError("no room for a cold open")
    rew = sfx("rewind")
    peak, _ = sfx_timing(rew)
    at = max(0.0, seg - peak)
    ms = int(at * 1000)
    v = (f"[0:v]split=2[v0][v1];[v0]trim={a:.3f}:{b:.3f},setpts=PTS-STARTPTS[va];[v1]setpts=PTS-STARTPTS[vb];"
         f"[va][vb]concat=n=2:v=1:a=0,"
         f"drawbox=x=0:y=0:w=iw:h=ih:color=white@0.85:t=fill:enable='between(t,{seg - 0.04:.3f},{seg + 0.06:.3f})',"
         f"drawbox=x=0:y=0:w=iw:h=ih:color=white@0.35:t=fill:enable='between(t,{seg + 0.06:.3f},{seg + 0.18:.3f})'[v]")
    if meta["audio"]:
        au = (f";[0:a]asplit=2[a0][a1];[a0]atrim={a:.3f}:{b:.3f},asetpts=PTS-STARTPTS,"
              f"afade=t=out:st={max(0.0, seg - 0.12):.3f}:d=0.12[aa];[a1]asetpts=PTS-STARTPTS[ab];"
              f"[aa][ab]concat=n=2:v=0:a=1[ac];"
              f"[1:a]aresample=48000,aformat=channel_layouts=stereo,volume=0.6,adelay={ms}|{ms}[rw];"
              f"[ac]aresample=48000,aformat=channel_layouts=stereo[acs];"
              f"[acs][rw]amix=inputs=2:duration=first:normalize=0[a]")
        amap = ["-map", "[a]", "-c:a", "aac", "-b:a", "192k"]
    else:
        au, amap = "", []
    enc = editor.h264_encoder()
    enc = enc if enc in HQ_ARGS else "libx264"
    tmp = dst + ".part.mp4"
    for e in dict.fromkeys((enc, "libx264")):
        r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", src, "-i", rew,
                            "-filter_complex", v + au, "-map", "[v]", *amap, "-c:v", e, *HQ_ARGS[e],
                            "-movflags", "+faststart", tmp], capture_output=True, text=True)
        if r.returncode == 0 and os.path.exists(tmp):
            os.replace(tmp, dst)
            return seg
    raise RuntimeError(f"Cold open failed: {r.stderr.strip()[-300:]}")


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
