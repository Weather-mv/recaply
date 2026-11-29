"""
Automatic checks on a rendered short, before anyone sees it.

Each check returns {"key", "ok", "text", "fix"}; "fix" names the change the agent makes when it re-plans
(once). A check that can't run (no ffmpeg output, say) passes with a note rather than blocking the clip.
"""

from __future__ import annotations

import os
import subprocess

import numpy as np

MIN_LEN, MAX_LEN = 15.0, 40.0
LUFS_RANGE = (-17.0, -11.0)


def _check(key: str, ok: bool, text: str, fix: str = "") -> dict:
    return {"key": key, "ok": bool(ok), "text": text, "fix": "" if ok else fix}


def black_share(path: str, duration: float) -> float:
    """Share of the short that is (nearly) black."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-i", path, "-vf", "blackdetect=d=0.3:pix_th=0.08",
                        "-an", "-f", "null", "-"], capture_output=True, text=True, timeout=600)
    total = 0.0
    for line in r.stderr.splitlines():
        if "black_duration:" in line:
            try:
                total += float(line.split("black_duration:")[1].split()[0])
            except (IndexError, ValueError):
                pass
    return total / max(0.1, duration)


def silence_share(path: str) -> float:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", path, "-vn", "-ac", "1", "-ar", "8000",
                          "-f", "s16le", "pipe:1"], capture_output=True, timeout=300).stdout
    a = np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0
    if not len(a):
        return 1.0
    n = 800
    frames = a[: len(a) // n * n].reshape(-1, n)
    db = 20 * np.log10(np.sqrt((frames ** 2).mean(axis=1) + 1e-12))
    return float((db < -45).mean())


def run(path: str, info: dict, min_len: float = MIN_LEN, max_len: float = MAX_LEN, want_captions: bool = True) -> list[dict]:
    """Check one rendered short. `info` is render_short's result (duration, lufs, notes, fx...)."""
    import editor
    from recaply.render import fx
    out: list[dict] = []
    if not os.path.exists(path):
        return [_check("file", False, "The short file is missing.", "rerender")]
    meta = editor.probe(path)
    dur = float(meta.get("duration") or info.get("duration") or 0)
    if dur < min_len - 0.5:
        out.append(_check("length", False, f"{dur:.0f} s is shorter than {min_len:.0f} s.", "longer"))
    elif dur > max_len + 0.5:
        out.append(_check("length", False, f"{dur:.0f} s is longer than {max_len:.0f} s.", "shorter"))
    else:
        out.append(_check("length", True, f"{dur:.0f} s, inside {min_len:.0f}-{max_len:.0f} s."))
    if meta.get("h", 0) <= meta.get("w", 0):
        out.append(_check("vertical", False, f"The picture is {meta.get('w')}x{meta.get('h')}, not vertical.", "rerender"))
    if not meta.get("audio"):
        out.append(_check("audio", False, "The short has no sound.", "rerender"))
    else:
        lufs = info.get("lufs")
        if lufs is None:
            lufs = fx.measure_lufs(path)
        if lufs is not None:
            ok = LUFS_RANGE[0] <= lufs <= LUFS_RANGE[1]
            out.append(_check("loudness", ok, f"{lufs:.1f} LUFS" + ("" if ok else f" (aim for {fx.TARGET_LUFS:.0f})"),
                              "loudness"))
        quiet = silence_share(path)
        out.append(_check("dead_air", quiet < 0.25, f"{quiet * 100:.0f}% silent", "tighten"))
    black = black_share(path, dur)
    out.append(_check("black", black < 0.05, f"{black * 100:.0f}% black frames", "layout"))
    notes = " ".join(info.get("notes") or [])
    if want_captions:
        ok = "no speech found" not in notes
        out.append(_check("captions", ok, "Captions present." if ok else "No speech, so no captions.", ""))
    for n in info.get("notes") or []:
        if "skipped" in n:
            out.append(_check("render_note", True, n))
    return out


def passed(results: list[dict]) -> bool:
    """A short passes when every check with a fix passes (a check without a fix is only information)."""
    return all(c["ok"] or not c["fix"] for c in results)


def fixes(results: list[dict]) -> list[str]:
    return [c["fix"] for c in results if not c["ok"] and c["fix"]]
