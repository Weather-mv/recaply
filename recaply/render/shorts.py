"""
Turn a cut clip into a finished short:

    clip.mp4 -> [tighten: drop fillers / long pauses] -> reframe plan ->
    editor document (video layers + karaoke captions + hook + logo) ->
    editor.render (one ffmpeg pass, GPU encode) -> [+ intro / outro]

The document is saved next to the short with the source it was rendered
from, so the short can be opened in the editor and adjusted by hand.
"""

from __future__ import annotations

import json
import os
import shutil
import time
from dataclasses import asdict, dataclass, field
from typing import Callable

import editor
from recaply.render import brand as brandkit
from recaply.render import reframe, subtitles, tighten
from recaply.render.presets import export_preset, length_note, ratio


@dataclass
class ShortOptions:
    export: str = "shorts"            # recaply.render.presets.EXPORTS key
    layout: str = "auto"              # a reframe.STRATEGIES key
    split_ratio: float = 0.42         # the cam pane's share of the height (split layouts); its size in "pip"
    cam_box: list | None = None       # the facecam box drawn by hand, [x, y, w, h] fractions; None = detect it
    captions: str = "bold"            # a subtitles.PRESETS key, or "none"
    hook: bool = True
    context: bool = True              # a clip that starts mid-action gets its stakes on screen for the first second
    context_text: str = ""            # the stakes line as edited in the studio ("" = the one the hook check wrote)
    emoji: bool = False
    tighten: bool = False             # remove fillers and long pauses
    use_brand: bool = True
    broll: bool = False               # lay stock cut-aways over the clip (Phase 5)
    translate: str = ""               # translate the captions to this language code ("" = no)
    teaser: bool = False              # a 3 s cinematic cold open in front of the short (the studio turns it on)
    bgm: str = ""                     # "" none | "auto" | a file name in assets/bgm
    bgm_level: float = 0.32           # music level before ducking under speech
    fx: str = ""                      # "" none | a recaply.render.fx.STYLES key: punch zooms, flashes, shake, SFX
    sfx: bool = True                  # sound effects on the fx hits
    banner: bool = False              # the hook as a title banner held for the whole short (white box)
    loudness: bool = False            # normalise to -14 LUFS (what TikTok / Reels / Shorts play at)
    cold_open: bool = False           # the hook: the short's big moment played first, then the whole short
    max_len: float = 0.0              # the longest the finished short may be (0 = no limit); the cold open respects it
    caption_edits: list = field(default_factory=list)
    caption_style: dict = field(default_factory=dict)  # the Captions panel's overrides (subtitles.clean_style)  # [{"t": source seconds of the word's start, "w": new text}]

    @classmethod
    def from_dict(cls, raw: dict | None) -> "ShortOptions":
        from recaply.render.presets import EXPORTS
        raw = raw or {}
        o = cls()
        if raw.get("export") in EXPORTS:
            o.export = raw["export"]
        if raw.get("layout") in reframe.STRATEGIES:
            o.layout = raw["layout"]
        try:
            o.split_ratio = min(0.6, max(0.25, float(raw.get("split_ratio", o.split_ratio))))
        except (TypeError, ValueError):
            pass
        o.context_text = " ".join(str(raw.get("context_text") or "").split())[:40]
        cam = reframe.manual_cam(raw.get("cam_box")) if raw.get("cam_box") else None
        o.cam_box = cam["cam"] if cam else None
        if raw.get("captions") in (*subtitles.PRESETS, "none", "brand"):
            o.captions = raw["captions"]
        from recaply.render import fx as fx_mod
        o.fx = raw.get("fx") if raw.get("fx") in fx_mod.STYLES else ""
        for k in ("hook", "context", "emoji", "tighten", "use_brand", "broll", "teaser", "banner", "loudness", "sfx",
                  "cold_open"):
            if k in raw:
                setattr(o, k, bool(raw[k]))
        from recaply.render import bgm as bgm_mod
        choice = str(raw.get("bgm") or "").strip()
        if choice.lower() in ("auto", "none", "") or choice.lower().startswith("mood:")                 or choice in {t["name"] for t in bgm_mod.tracks()}:
            o.bgm = "" if choice.lower() == "none" else choice
        try:
            o.bgm_level = min(0.8, max(0.05, float(raw.get("bgm_level", o.bgm_level))))
        except (TypeError, ValueError):
            pass
        try:
            o.max_len = min(600.0, max(0.0, float(raw.get("max_len", o.max_len) or 0)))
        except (TypeError, ValueError):
            pass
        from recaply.edit.translate import LANGUAGES
        if raw.get("translate") in LANGUAGES:
            o.translate = raw["translate"]
        o.caption_edits = clean_caption_edits(raw.get("caption_edits"))
        o.caption_style = subtitles.clean_style(raw.get("caption_style"))
        return o


MAX_CAPTION_EDITS = 3000
CAPTION_WORD_MAX = 40
EDIT_MATCH_SEC = 0.06


def clean_caption_edits(raw) -> list[dict]:
    """The caption edits sent by the studio, checked: [{"t": seconds >= 0, "w": text (may be "" to hide the word)}]."""
    out: list[dict] = []
    if not isinstance(raw, list):
        return out
    for e in raw[:MAX_CAPTION_EDITS]:
        if not isinstance(e, dict):
            continue
        try:
            t = float(e.get("t"))
        except (TypeError, ValueError):
            continue
        if not (t >= 0 and t < 1e7):
            continue
        out.append({"t": round(t, 3), "w": " ".join(str(e.get("w") or "").split())[:CAPTION_WORD_MAX]})
    return out


def apply_caption_edits(words: list[dict], edits: list[dict], clip_start: float) -> list[dict]:
    """
    Put the studio's caption text in place of the transcribed words. A word is found by where it starts in
    the source video (its "o" when an edit retimed it, else clip start + its clip time); an empty text hides
    the word from the captions. Timing never changes.
    """
    if not edits:
        return words
    times = sorted((e["t"], e["w"]) for e in edits)
    keys = [t for t, _ in times]
    import bisect
    out = []
    for w in words:
        o = float(w.get("o", clip_start + w["s"]))
        k = bisect.bisect_left(keys, o - EDIT_MATCH_SEC)
        hit = None
        while k < len(keys) and keys[k] <= o + EDIT_MATCH_SEC:
            if hit is None or abs(keys[k] - o) < abs(hit[0] - o):
                hit = times[k]
            k += 1
        if hit is None:
            out.append(w)
        elif hit[1]:
            out.append({**w, "w": hit[1]})
    return out


def _caption_font(style: dict, assets: str) -> str | None:
    """The font picked in the Captions panel, copied into the edit's assets; None = the brand / default font."""
    key = (style or {}).get("font")
    if not key:
        return None
    from recaply.render.brand import choice_path
    path = choice_path(key)
    if not path:
        return None
    import uuid
    name = uuid.uuid4().hex[:12] + os.path.splitext(path)[1].lower()
    shutil.copyfile(path, os.path.join(assets, name))
    return name


def teaser_seconds() -> float:
    from recaply.render.teaser import TEASER_SEC
    return TEASER_SEC


def _add_teaser(source: str, body: str, doc: dict, video_only: list, meta: dict, assets: str, edit_dir: str,
                clip: dict, accent: str = "#ff6a00", font: str | None = None) -> str:
    """Put the 3 s cinematic teaser in front of `body`. Returns the new file (body is replaced by it)."""
    import subprocess

    from recaply.render import teaser
    t = teaser.pick_time(source, meta["duration"])
    # the still is the reframed picture (same crop as the short) at that moment, without captions or hook text
    still_doc = dict(doc, trim=[t, min(meta["duration"], t + 0.25)], speed=1, fade_in=0, fade_out=0,
                     layers=[L for L in doc["layers"] if L["type"] == "video"] or video_only)
    still_mp4 = os.path.join(edit_dir, "teaser_still.mp4")
    editor.render(source, still_mp4, still_doc, meta, assets)
    still = os.path.join(edit_dir, "teaser_still.png")
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", still_mp4, "-frames:v", "1", still],
                   check=True, capture_output=True)
    ow, oh = editor.output_size(doc)
    text = clip.get("hook") or clip.get("title") or ""
    overlay = teaser.overlay_png(os.path.join(edit_dir, "teaser_overlay.png"), ow, oh, text, accent, font, assets)
    info = editor.probe(body)
    out = body + ".teaser.mp4"
    teaser.build(still, overlay, source, t, body, out, ow, oh, info["fps"], has_audio=bool(meta["audio"]),
                 body_has_audio=bool(info["audio"]))
    os.replace(out, body)
    return body


def render_short(clip: dict, src: str, words: list[dict], out_dir: str, opts: ShortOptions,
                 profile_reframe: str = "center", keywords: tuple[str, ...] = (), owner=None,
                 watermark: bool = False, progress: Callable[[float, str], None] | None = None,
                 telemetry=None, tag: str = "") -> dict:
    """
    Render one short from `src` (the cut clip) with clip-relative `words`.
    `tag` prefixes the file and work-folder names (previews use "preview_", so they never touch the real short).
    Returns {"file", "edit_dir", "layout", "reason", "removed_sec", "duration", "encoder", "sec", "notes"}.
    """
    t_start = time.time()
    report = progress or (lambda f, s: None)
    preset = export_preset(opts.export)
    fmt = preset["format"]
    W, H = editor.canvas_size(fmt)
    cid = clip["id"]
    name = f"{tag}short_{cid:02d}_{fmt.replace(':', 'x')}.mp4"
    edit_dir = os.path.join(out_dir, "_edit", f"{tag}{cid}-{fmt.replace(':', 'x')}")
    shutil.rmtree(edit_dir, ignore_errors=True)
    assets = os.path.join(edit_dir, "assets")
    os.makedirs(assets, exist_ok=True)
    notes: list[str] = []
    cap_layer = None

    kit = brandkit.load(owner) if opts.use_brand else brandkit.BrandKit()
    staged = brandkit.stage_assets(owner, kit, assets) if opts.use_brand else {}

    # 0. caption text typed in the studio
    words = apply_caption_edits(words, opts.caption_edits, float(clip.get("start") or 0.0))

    # 1. tighten
    meta = editor.probe(src)
    source = os.path.join(edit_dir, "source.mp4")
    removed = 0.0
    if opts.tighten and words:
        report(0.02, "Removing pauses and filler words")
        # gaming: long stretches without talking are the gameplay itself, so only fillers and short pauses go
        gaming = profile_reframe in (*reframe.CAM_LAYOUTS, "action")
        segs, words = tighten.keep_segments(words, meta["duration"], content_gap=2.5 if gaming else None)
        removed = tighten.removed_seconds(segs, meta["duration"])
        if removed >= 0.3:
            tighten.apply(src, source, segs, has_audio=bool(meta["audio"]))
        else:
            removed = 0.0
    if not os.path.exists(source):
        shutil.copyfile(src, source)
    meta = editor.probe(source)

    # 2. reframe
    report(0.1, "Finding faces and action")
    plan = reframe.choose(source, meta, opts.layout, ratio(fmt), fallback=profile_reframe,
                          cam_box=opts.cam_box, split_ratio=opts.split_ratio)

    # 2b. B-roll (on the tightened source, after the layout was chosen from the real picture)
    broll_used: list = []
    if opts.broll and words:
        from recaply.edit import broll as broll_mod
        from recaply.providers.llm import get_llm
        report(0.12, "Finding B-roll")
        try:
            br = broll_mod.add(source, source + ".broll.mp4", words, meta["duration"], (meta["w"], meta["h"]),
                               bool(meta["audio"]), os.path.join(edit_dir, "broll"), get_llm(), telemetry)
            if br["file"]:
                os.replace(br["file"], source)
                broll_used = br["inserts"]
            else:
                notes.append(br["note"])
        except Exception as e:  # noqa: BLE001 — the short is still made, without B-roll
            notes.append(f"B-roll skipped: {str(e)[:120]}")

    # 2c. caption translation (timing from the spoken words, text from the translation)
    if opts.translate and words:
        from recaply.edit import translate as tr
        from recaply.providers.llm import get_llm
        report(0.14, "Translating captions")
        try:
            words = tr.translate_words(words, opts.translate, get_llm(), telemetry)
        except Exception as e:  # noqa: BLE001
            notes.append(f"captions not translated: {str(e)[:120]}")

    # 3. document
    layers = reframe.video_layers(plan, meta, W, H)
    video_only = list(layers)                       # the teaser's still is the reframed picture without text
    style = kit.caption_style if opts.captions == "brand" else opts.captions
    if style != "none":
        cap = subtitles.captions_layer(words, style, fmt, plan.strategy, W, H, keywords=keywords,
                                       emphasis=tuple(clip.get("emphasis") or ()), emoji=opts.emoji,
                                       colors=kit.colors() if opts.use_brand else None,
                                       font=_caption_font(opts.caption_style, assets) or staged.get("font"),
                                       seam=opts.split_ratio, style=opts.caption_style)
        if cap:
            layers.append(cap)
            cap_layer = cap
        elif not words:
            notes.append("no speech found, so no captions")
    # the stakes first (a clip that starts mid-action), then the hook text right after it
    ctx = None
    stakes = opts.context_text or clip.get("context") or ""
    if opts.context and stakes:
        ctx = subtitles.context_layer(stakes, fmt, W, H, font=staged.get("font"))
    if ctx:
        layers.append(ctx)
    banner_text = (clip.get("hook") or clip.get("title") or "") if opts.banner else ""
    if banner_text:
        bn = subtitles.banner_layer(banner_text, fmt, W, H, duration=meta["duration"], font=staged.get("font"))
        if bn:
            layers.append(bn)
    elif opts.hook and clip.get("hook"):
        hk = subtitles.hook_layer(clip["hook"], fmt, W, H, accent=kit.accent, font=staged.get("font"),
                                  start=subtitles.CONTEXT_SEC if ctx else 0.0)
        if hk:
            layers.append(hk)
    if staged.get("logo"):
        layers.append(brandkit.logo_layer(kit, staged["logo"], assets, W, H))
    doc = {"format": fmt, "size": preset["size"], "trim": [0, meta["duration"]], "speed": 1, "volume": 1,
           "fade_in": 0, "fade_out": 0.25, "color": {"brightness": 1, "contrast": 1, "saturation": 1},
           "bg": {"type": "color", "color": "#000000", "blur": 50, "opacity": 0.82}, "layers": layers}
    doc = editor.clean_doc(doc, meta, assets)
    with open(os.path.join(edit_dir, "doc.json"), "w", encoding="utf-8") as f:
        json.dump({"doc": doc, "meta": meta, "clip": {k: clip.get(k) for k in ("id", "title", "hook")},
                   "options": asdict(opts), "plan": {"strategy": plan.strategy, "reason": plan.reason}}, f)

    # 4. render
    dst = os.path.join(out_dir, name)
    body = dst + ".body.mp4"
    fx_events: list = []
    climax: float | None = None
    if opts.fx:
        # the picture first (no text), then the directed edit on it, then the captions / title on top, so
        # the text stays still while the picture zooms (like a CapCut edit)
        from recaply.render import fx as fx_mod
        clean = dst + ".clean.mp4"
        pic_doc = dict(doc, layers=[L for L in doc["layers"] if L.get("type") in ("video",) or L.get("backdrop")],
                       fade_out=0)
        enc = editor.render(source, clean, pic_doc, meta, assets,
                            progress=lambda f, s=None: report(0.15 + 0.45 * f, s or "Rendering the picture"))
        framed = dst + ".framed.mp4"
        try:
            report(0.62, "Directing the edit: zooms, flashes, sound effects")
            sig = fx_mod.analyse(clean, words, emphasis=tuple(clip.get("emphasis") or ()), keywords=tuple(keywords),
                                 layout=plan.strategy, split_ratio=opts.split_ratio)
            fx_plan = fx_mod.direct(sig, opts.fx, seed=cid)
            fx_mod.apply(clean, framed, fx_plan, opts.fx, sound=opts.sfx)
            fx_events = fx_plan.as_list()
            climax = fx_plan.climax
            os.remove(clean)
        except Exception as e:  # noqa: BLE001 — the short is still made, without the effects
            notes.append(f"effects skipped: {str(e)[:140]}")
            os.replace(clean, framed)
        fmeta = editor.probe(framed)
        text_layers = [L for L in doc["layers"] if not (L.get("type") == "video" or L.get("backdrop"))]
        text_doc = dict(doc, layers=[editor.fit_video(fmeta, W, H, "fill"), *text_layers])
        text_doc = editor.clean_doc(text_doc, fmeta, assets)
        enc = editor.render(framed, body, text_doc, fmeta, assets,
                            progress=lambda f, s=None: report(0.72 + 0.2 * f, s or "Adding captions"),
                            watermark=watermark)
        try:
            os.remove(framed)
        except OSError:
            pass
    else:
        enc = editor.render(source, body, doc, meta, assets,
                            progress=lambda f, s=None: report(0.15 + 0.8 * f, s or "Rendering"),
                            watermark=watermark)
    # 5. the hook (the big moment first) or the teaser in front, music under everything
    teaser_used, bgm_used, cold = False, None, 0.0
    if opts.cold_open and climax is not None and not opts.teaser:
        from recaply.render import fx as fx_mod
        bdur = editor.probe(body)["duration"]
        room = (opts.max_len or 60.0) - bdur
        if climax >= 4.0 and room >= 1.6:
            report(0.94, "Putting the big moment first")
            try:
                post = min(1.2, room - 1.0 - 0.05)
                cold = fx_mod.cold_open(body, body + ".cold.mp4", climax, pre=1.0, post=max(0.4, post))
                os.replace(body + ".cold.mp4", body)
                fx_events = [{"t": 0.0, "kind": "cold_open", "len": round(cold, 2)}] +                     [dict(e, t=round(e["t"] + cold, 2)) for e in fx_events]
            except Exception as e:  # noqa: BLE001
                cold = 0.0
                notes.append(f"cold open skipped: {str(e)[:140]}")
    if opts.teaser:
        report(0.95, "Adding the cinematic teaser")
        try:
            body = _add_teaser(source, body, doc, video_only, meta, assets, edit_dir, clip, accent=kit.accent,
                               font=staged.get("font"))
            teaser_used = True
        except Exception as e:  # noqa: BLE001 — the short is still made, without the teaser
            notes.append(f"teaser skipped: {str(e)[:140]}")
    if opts.bgm:
        from recaply.render import bgm as bgm_mod
        track = bgm_mod.pick(opts.bgm, cid)
        if track is None:
            notes.append("no music added: put music files in assets/bgm")
        else:
            report(0.97, "Mixing the music")
            try:
                bmeta = editor.probe(body)
                hit = (climax + cold) if climax is not None else None
                try:
                    drop = bgm_mod.drop_offset(track, bmeta["duration"], hit=hit) if opts.fx else 0.0
                except Exception:  # noqa: BLE001
                    drop = 0.0
                bgm_mod.mix(body, body + ".music.mp4", track, opts.bgm_level, has_audio=bool(bmeta["audio"]),
                            start=drop, hit=hit)
                os.replace(body + ".music.mp4", body)
                bgm_used = os.path.basename(track)
            except Exception as e:  # noqa: BLE001
                notes.append(f"music skipped: {str(e)[:140]}")
    if opts.use_brand and (kit.intro or kit.outro):
        report(0.98, "Adding intro and outro")
        if brandkit.add_intro_outro(owner, kit, body, dst, *editor.output_size(doc), fps=meta["fps"]):
            os.remove(body)
    if os.path.exists(body):
        os.replace(body, dst)
    lufs = None
    if opts.loudness:
        from recaply.render import fx as fx_mod
        report(0.99, "Setting the loudness")
        lufs = fx_mod.loudness(dst)
    ass_name = None
    if cap_layer:                                   # the same karaoke captions as a subtitle file for other editors
        try:
            from recaply.render import ass
            ass_name = name[:-4] + ".ass"
            ass.write(cap_layer, os.path.join(out_dir, ass_name), W, H, offset=(teaser_seconds() if teaser_used else 0.0) + cold)
        except Exception as e:  # noqa: BLE001
            ass_name = None
            notes.append(f".ass file skipped: {str(e)[:100]}")
    from recaply.ingest.audio import media_duration
    dur = media_duration(dst)
    note = length_note(preset, dur)
    if note:
        notes.append(note)
    report(1.0, "Done")
    return {"file": name, "edit_dir": os.path.relpath(edit_dir, out_dir).replace("\\", "/"),
            "layout": plan.strategy, "reason": plan.reason, "removed_sec": removed, "duration": round(dur, 2),
            "encoder": enc, "sec": round(time.time() - t_start, 1), "notes": notes, "format": fmt,
            "export": preset["key"], "broll": broll_used, "ass": ass_name, "teaser": teaser_used, "music": bgm_used,
            "fx": fx_events, "lufs": lufs, "cold_open": round(cold, 2)}
