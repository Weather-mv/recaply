"""
Scripts and storyboards for any platform.

    script, by = writer.generate("we cut proposal time from 5 hours to 20 minutes", "tiktok", length=30)

One AI call writes three hooks (each from a named formula), the beats and the caption. Then everything is
checked here, on this PC, with no AI:

  hooks      scored on five properties (length, specificity, stakes, front-loading, address) and ranked;
             the best one opens the script
  humanizer  invisible characters, em dashes and stock "AI" words are stripped from every line; structural
             tells ("it's not X, it's Y", triads, hashtag walls) are flagged, not rewritten
  timing     each beat is timed at the creator's speaking rate, with flags for a slow hook, a beat that
             holds too long, runs with nothing concrete in them, a missing loop and the length vs the target
  platform   the caption's first line before "more", hashtag count, words per slide, characters per post

Without any AI provider the script comes back as a structure with {{placeholders}} to fill in, checked the
same way. The checking tools are adapted from instagram-agent-skill (MIT, recaply/script/igpack).
"""

from __future__ import annotations

import json
import os
import re
import statistics
from functools import lru_cache

from recaply.log import get_logger
from recaply.script import platforms
from recaply.script.igpack import beats as igbeats
from recaply.script.igpack import detect as igdetect
from recaply.script.igpack import hookscore
from recaply.script.igpack import humanize as ighuman

log = get_logger("script.writer")
HERE = os.path.dirname(os.path.abspath(__file__))
TONES = ("punchy", "casual", "funny", "educational", "story", "professional", "hype")
SHOTS = ("wide", "medium", "close-up", "extreme close-up", "POV", "over the shoulder", "screen recording",
         "b-roll", "text card", "split screen", "green screen", "product shot", "slide", "post")
TEXT_FIELDS = ("spoken", "on_screen")
VOICE_FIELDS = {
    "what_i_do": "What I do, in one sentence", "audience": "Who I'm talking to", "sell": "What I sell",
    "samples": "Three of my own scripts or captions that sound most like me", "on_camera": "On camera I am",
    "words_i_use": "Words I actually use", "never_say": "Words I'd never say", "swear": "Do I swear",
    "emoji": "Emoji in captions", "face": "Face on camera / voiceover", "positions": "Things I believe that some of my audience doesn't",
    "off_limits": "Topics, names and claims that are off limits", "proof": "Real numbers and stories I can use",
    "cta": "My keyword or usual call to action", "wpm": "Speaking rate (words per minute)",
}


# ---------------------------------------------------------------- the pack's data

@lru_cache(maxsize=1)
def _hooks_data() -> dict:
    with open(os.path.join(HERE, "igpack", "hooks.json"), encoding="utf-8") as fh:
        return json.load(fh)


@lru_cache(maxsize=1)
def _lex() -> dict:
    return ighuman.load_lexicon()


def formulas() -> list[dict]:
    return [{k: h[k] for k in ("id", "name", "template", "example", "on_screen", "best_for", "trap")}
            for h in _hooks_data()["hooks"]]


def formula(fid) -> dict | None:
    try:
        fid = int(fid)
    except (TypeError, ValueError):
        return None
    return next((h for h in formulas() if h["id"] == fid), None)


def classify(line: str) -> dict | None:
    """Which of the 26 formulas a hook follows (most specific first), or None."""
    data = _hooks_data()
    by_id = {h["id"]: h for h in data["hooks"]}
    for fid in data.get("classify_order") or list(by_id):
        h = by_id.get(fid)
        if h and h.get("match") and re.search(h["match"], line or "", re.IGNORECASE):
            return formula(fid)
    return None


# ---------------------------------------------------------------- checks

def score_hook(spoken: str) -> dict:
    results, overall, verdict, flags = hookscore.run(spoken or "")
    checks = {k: {"score": round(v[0], 1), "detail": v[1]} for k, v in results.items()}
    return {"score": round(overall, 1), "verdict": verdict, "checks": checks, "flags": flags,
            "weakest": min(hookscore.CHECKS, key=lambda c: results[c][0])}


def clean(text: str) -> tuple[str, int, list[str]]:
    """(cleaned text, how many things were fixed, structural tells to rewrite by hand)."""
    if not (text or "").strip():
        return text or "", 0, []
    out, rep = ighuman.humanize(text, _lex())
    fixed = sum(len(rep[k]) if isinstance(rep[k], list) else int(rep[k] or 0)
                for k in ("invisible", "typographic", "lexical"))
    return out.strip(), fixed, [t["name"] for t in rep.get("structures") or []]


def human_score(text: str) -> dict:
    if len((text or "").split()) < 12:
        return {"score": None, "verdict": "SHORT", "checks": {}}
    results, overall, verdict = igdetect.run(text, _lex())
    return {"score": round(overall, 1), "verdict": verdict,
            "checks": {k: {"score": round(v[0], 1), "detail": v[1]} for k, v in results.items()}}


def _words(text: str) -> list[str]:
    return igbeats.words(text or "")


def _concrete(text: str) -> int:
    """Numbers (written or spoken), money words and names: things a viewer could check."""
    low = [w.lower() for w in _words(text)]
    spoken = sum(1 for w in low if w in hookscore.SPOKEN_NUMBERS or w in hookscore.MONEY_WORDS)
    return len(igbeats.CONCRETE_RE.findall(text or "")) + spoken


def time_beats(beats: list[dict], p: platforms.Platform, wpm: float, target: float | None) -> tuple[float, list[str]]:
    """Time each beat at `wpm` and flag what loses viewers. Sets start, dur, words, flags on each beat."""
    wps = max(80.0, min(260.0, float(wpm or p.wpm))) / 60.0
    clock, notes = 0.0, []
    for b in beats:
        n = len(_words(b.get("spoken")))
        dur = n / wps if n else 1.2                    # a visual-only beat still holds about a second
        b.update(start=round(clock, 2), dur=round(dur, 2), words=n, flags=[])
        clock += dur
    if not beats:
        return 0.0, ["The script has no beats yet."]
    first = beats[0]
    if first["dur"] > p.hook_window + 0.2:
        first["flags"].append(f"hook takes {first['dur']:.1f}s to say, past the {p.hook_window:g}s mark")
        notes.append(f"The hook takes {first['dur']:.1f}s to say. Cut it to about {int(p.hook_window * wps)} words, "
                     "or it lands after people have decided.")
    if not _concrete(first.get("spoken")) and not _concrete(first.get("on_screen")):
        notes.append("The hook has no number and no name in it. Hooks without something checkable get scrolled.")
    if not (first.get("on_screen") or "").strip():
        notes.append("The hook has no on-screen text. It's read before it's heard: add one of six words or fewer.")
    long_ = [i + 1 for i, b in enumerate(beats) if b["dur"] > p.max_beat]
    for i in long_:
        beats[i - 1]["flags"].append(f"{beats[i - 1]['dur']:.1f}s on one beat")
    if long_:
        notes.append(f"Beat {', '.join(map(str, long_))} hold{'s' if len(long_) == 1 else ''} longer than "
                     f"{p.max_beat:g}s. Split the line or change what's on screen inside it.")
    run = 0
    for i, b in enumerate(beats):
        run = run + 1 if not _concrete(b.get("spoken")) else 0
        if run == 3:
            notes.append(f"Beats {i - 1}-{i + 1} have nothing concrete in them. Put a number, a name or a price in one.")
    stop = igbeats.STOPWORDS
    a = {w.lower() for w in _words(first.get("spoken")) if w.lower() not in stop}
    z = {w.lower() for w in _words(beats[-1].get("spoken")) if w.lower() not in stop}
    if len(beats) > 2:
        if a & z:
            notes.append(f"Loops: the last beat repeats \"{', '.join(sorted(a & z)[:3])}\" from the hook.")
        elif p.format == "short":
            notes.append("No loop: the last beat shares no word with the hook. Echo one word from the hook so the replay lands.")
    if target:
        delta = clock - target
        if abs(delta) <= target * 0.12:
            notes.append(f"Length is on target ({clock:.0f}s for {target:g}s).")
        elif delta > 0:
            notes.append(f"{delta:.0f}s over the {target:g}s target. Cut about {int(delta * wps)} words.")
        else:
            notes.append(f"{-delta:.0f}s under the {target:g}s target. Short is usually right; add words only if "
                         "something's missing.")
    return clock, notes


def _platform_checks(s: dict, p: platforms.Platform) -> list[str]:
    notes = []
    beats = s.get("beats") or []
    lo, hi, _ = p.length
    if p.format == "carousel":
        if not lo <= len(beats) <= hi:
            notes.append(f"{len(beats)} slides; {p.label} works best with {lo}-{hi}.")
        for i, b in enumerate(beats):
            n = len(_words(b.get("spoken")))
            if p.item_max and n > p.item_max:
                b.setdefault("flags", []).append(f"{n} words, keep it under {p.item_max}")
            if len(_words(b.get("on_screen"))) > 7:
                b.setdefault("flags", []).append("headline over 7 words")
        if beats and len(_words(beats[0].get("on_screen"))) > 6:
            notes.append("The cover headline is over six words. It has to read at thumbnail size.")
    if p.format == "text":
        if not lo <= len(beats) <= hi:
            notes.append(f"{len(beats)} {p.unit}; {p.label} works best with {lo}-{hi}.")
        for b in beats:
            b.setdefault("flags", [])
            if p.item_max and len(b.get("spoken") or "") > p.item_max:
                b["flags"].append(f"{len(b['spoken'])} characters, the limit is {p.item_max}")
        if beats:
            hook = score_hook(beats[0].get("spoken", "").split("\n")[0])
            if hook["verdict"] == "WEAK":
                notes.append(f"The first line scores {hook['score']:.0f} as a hook (weakest: {hook['weakest'].lower()}).")
    cap = s.get("caption") or ""
    if len(cap) > p.caption_max:
        notes.append(f"The caption is {len(cap)} characters; {p.label} allows {p.caption_max}.")
    if cap and p.fold and len(cap) > p.fold:
        first = cap[: p.fold]
        if "\n" in first.strip():
            first = first.strip().split("\n")[0]
        if len(_words(first)) < 4:
            notes.append(f"The first {p.fold} characters of the caption (all people see before 'more') say almost nothing.")
    tags = s.get("hashtags") or []
    if len(tags) > p.hashtags[1]:
        notes.append(f"{len(tags)} hashtags; {p.hashtags[1]} or fewer works better on {p.label}.")
    return notes


def finish(s: dict, voice: dict | None = None) -> dict:
    """Run every local check on a script (after writing it, and after each edit). Returns the same dict."""
    p = platforms.get(s.get("platform")) or platforms.PLATFORMS["tiktok"]
    s["platform"] = p.key
    s["format"] = p.format
    hooks = s.get("hooks") or []
    beats = s.get("beats") or []
    if beats and hooks and not (beats[0].get("spoken") or "").strip():     # an empty opening takes the chosen hook
        h = hooks[min(max(int(s.get("hook") or 0), 0), len(hooks) - 1)]
        beats[0]["spoken"] = h.get("spoken") or ""
        beats[0]["on_screen"] = beats[0].get("on_screen") or h.get("on_screen") or ""
    fixed = 0
    for b in s.get("beats") or []:
        for k in TEXT_FIELDS:
            b[k], n, _ = clean(b.get(k) or "")
            fixed += n
    if s.get("caption"):
        s["caption"], n, _ = clean(s["caption"])
        fixed += n
    hooks = s.get("hooks") or []
    for h in hooks:
        h["spoken"], n, _ = clean(h.get("spoken") or "")
        h["on_screen"], _, _ = clean(h.get("on_screen") or "")
        fixed += n
        h.update(score_hook(h["spoken"]))
        f = formula(h.get("formula")) or classify(h["spoken"])
        h["formula"], h["formula_name"] = (f["id"], f["name"]) if f else (None, "")
    wpm = _wpm(voice) or p.wpm
    notes: list[str] = []
    if p.timed:
        total, notes = time_beats(s.get("beats") or [], p, wpm, s.get("length"))
        s["total"] = round(total, 1)
    else:
        for b in s.get("beats") or []:
            b["flags"] = []
        s["total"] = len(s.get("beats") or [])
    notes = drift(s) + notes + _platform_checks(s, p)
    if hooks:
        best = max(range(len(hooks)), key=lambda i: hooks[i]["score"])
        if hooks[best]["score"] < 50:
            notes.insert(0, f"The best hook scores {hooks[best]['score']:.0f}/100. Under 50 means the hook isn't there "
                            "yet; rewrite it before shooting.")
    spoken = "\n".join(b.get("spoken") or "" for b in s.get("beats") or [])
    s["human"] = human_score(spoken)
    s["fixed"] = fixed
    full = spoken + "\n\n" + (s.get("caption") or "")
    s["tells"] = [{"name": t["name"], "fix": t["fix"]} for t in ighuman.scan_structures(full, _lex())]
    s["notes"] = notes
    s["placeholders"] = sorted(set(re.findall(r"\{\{[^{}]{1,80}\}\}", json.dumps(
        [s.get("beats"), s.get("caption"), [h.get("spoken") for h in hooks]], ensure_ascii=False))))
    s["wpm"] = wpm
    return s


def choose_hook(s: dict, index: int) -> dict:
    """Open the script with hook `index` (its spoken and on-screen lines replace the first beat's)."""
    hooks = s.get("hooks") or []
    if not 0 <= index < len(hooks):
        return s
    s["hook"] = index
    beats = s.setdefault("beats", [])
    if not beats:
        beats.append({"label": "HOOK"})
    beats[0]["spoken"] = hooks[index]["spoken"]
    beats[0]["on_screen"] = hooks[index].get("on_screen") or beats[0].get("on_screen", "")
    return s


def _wpm(voice: dict | None) -> float | None:
    try:
        v = float(str((voice or {}).get("wpm") or "").strip() or 0)
    except ValueError:
        return None
    return v if 90 <= v <= 260 else None


# ---------------------------------------------------------------- writing

SYSTEM = ("You are a short-form and social video scriptwriter and storyboard artist. You write in the creator's own "
          "voice, in plain spoken language: contractions, short lines, nothing they'd have to rehearse. Never invent "
          "facts, numbers, clients, results or quotes: when one is needed and unknown, write {{what's needed}} so the "
          "creator fills it in. Every beat says something new: never repeat a line. No em dashes, no corporate words "
          "(delve, leverage, seamless, game-changer, unlock). Reply with JSON only.")


def _voice_text(voice: dict | None) -> str:
    rows = [f"- {label}: {str(voice[k]).strip()[:600]}" for k, label in VOICE_FIELDS.items()
            if voice and str(voice.get(k) or "").strip()]
    return ("The creator's voice profile:\n" + "\n".join(rows)) if rows else "No voice profile yet: write plainly, like a real person talking."


def _shape(p: platforms.Platform, length: int) -> str:
    if p.format == "short":
        return (f"A {length}-second vertical video ({p.size}). Beats in order: HOOK (0-{p.hook_window:g}s), STAKE "
                f"(why it matters to the viewer, one line), BODY beats (one idea each, each under {p.max_beat:g}s spoken), "
                "PAYOFF (deliver the hook's promise), CTA (one ask, echoing a word from the hook). "
                f"About {int(length * p.wpm / 60)} spoken words in total.")
    if p.format == "video":
        return (f"A {length}-second {p.aspect} feed video. Beats: HOOK, CONTEXT, 2-5 POINT beats, PAYOFF, CTA. "
                f"About {int(length * p.wpm / 60)} spoken words.")
    if p.format == "long":
        return (f"A {length // 60}-minute YouTube video. Beats: COLD OPEN (the best moment or result first, under "
                f"{p.hook_window:g}s), INTRO (confirm the title's promise, say what's coming, no channel intro), then "
                "CHAPTER beats (each with a title in on_screen and the full spoken script for it, opening with an open "
                "loop), a RE-HOOK about a third of the way in, PAYOFF, CTA. Write the full spoken script: about "
                f"{int(length * p.wpm / 60)} words in total. Add pattern interrupts (b-roll, graphics, angle changes) in "
                "the visual fields.")
    if p.format == "carousel":
        return (f"A carousel of {length} slides ({p.size}). Beats are slides: COVER (on_screen = headline of 6 words "
                "or fewer, spoken = one line of promise under it), STAKE (stands alone as a second cover), one IDEA per "
                f"slide (on_screen = 3-7 word headline, spoken = at most {p.item_max} words), RECAP (the screenshot slide), "
                "CTA. 'visual' describes the slide's layout and image; shot = 'slide'.")
    return (f"A {p.label} of {length} {p.unit}. Beats are the {p.unit} in order: spoken = the full text of each "
            + (f"(at most {p.item_max} characters each)" if p.item_max else "(one short paragraph each)")
            + ". The first one is the hook. on_screen = '' and shot = 'post'; 'visual' is an optional image or media "
              "idea for that post, or ''.")


def _prompt(idea: str, p: platforms.Platform, length: int, tone: str, voice: dict | None, source: str,
            extra: str) -> str:
    # templates only: with the filled examples in the prompt, small models paste the examples instead of writing
    hooks = "\n".join(f"{h['id']}. {h['name']}: {h['template']}" for h in formulas())
    rules = "\n".join(f"- {r}" for r in p.rules)
    timed = p.timed
    beat_keys = ('{"label": "HOOK", "spoken": "...", "on_screen": "...", "visual": "what we see", '
                 '"shot": "one of: ' + ", ".join(SHOTS) + '", "camera": "static / push in / pull out / whip / '
                 'handheld / pan / zoom cut", "broll": "b-roll or graphic, or empty", "sfx": "sound effect or empty", '
                 '"music": "music cue (start, drop, cut, swell) or empty"}') if timed else \
        '{"label": "COVER", "spoken": "...", "on_screen": "...", "visual": "...", "shot": "slide"}'
    return (
        f"Write a {p.label} script.\n\nThe idea: {idea.strip()[:1500]}\n\nTone: {tone}.\n{_voice_text(voice)}\n\n"
        + (f"Source material (use ONLY facts from it; keep the creator's own words where they're good):\n{source[:7000]}\n\n"
           if source else "")
        + (f"Extra instructions: {extra.strip()[:600]}\n\n" if extra.strip() else "")
        + f"Shape: {_shape(p, length)}\n\nPlatform rules:\n{rules}\n"
        + (f"Safe zone for on-screen text: {p.safe_zone}\n" if p.safe_zone else "")
        + "\nHook formulas (pick three DIFFERENT ones that genuinely fit the idea; the examples only show the shape: "
          f"never reuse their words, numbers or facts, write about THIS idea):\n{hooks}\n\n"
        "Reply as JSON:\n"
        '{"title": "working title (for YouTube: the video title, under 60 characters)",\n'
        ' "hooks": [{"formula": <id>, "spoken": "the first spoken line", "on_screen": "six words or fewer"} x3, best first],\n'
        f' "beats": [{beat_keys}, ...] (the first beat uses hooks[0]),\n'
        f' "caption": "the post caption; the first {p.fold} characters must make people tap more",\n'
        f' "hashtags": [{p.hashtags[0]}-{p.hashtags[1]} hashtags without #],\n'
        ' "thumbnail": "thumbnail or cover idea: image + at most 4 words of text",\n'
        ' "music": "the overall music direction (genre, energy, where it drops)",\n'
        ' "questions": ["anything the creator must answer or fill in before shooting"]}')


def _beat(d: dict, timed: bool) -> dict:
    def g(k):
        v = " ".join(str(d.get(k) or "").split()) if k != "spoken" else str(d.get(k) or "").strip()
        return "" if v.lower().strip(" .") in ("n/a", "na", "none", "null", "-", "empty") else v
    shot = g("shot")
    return {"label": g("label").upper()[:24] or "BEAT", "spoken": g("spoken"), "on_screen": g("on_screen"),
            "visual": g("visual"), "shot": shot if shot else ("medium" if timed else "slide"),
            "camera": g("camera") if timed else "", "broll": g("broll") if timed else "",
            "sfx": g("sfx") if timed else "", "music": g("music") if timed else ""}


def _tags(raw) -> list[str]:
    out: list[str] = []
    for t in raw if isinstance(raw, list) else re.split(r"[\s,]+", str(raw or "")):
        t = re.sub(r"[^\w]", "", str(t).lstrip("#"))
        if t and t.lower() not in [x.lower() for x in out]:
            out.append(t)
    return out[:12]


def from_ai(data: dict, p: platforms.Platform) -> dict:
    hooks = []
    for h in (data.get("hooks") or [])[:4]:
        if isinstance(h, dict) and str(h.get("spoken") or "").strip():
            hooks.append({"formula": h.get("formula"), "spoken": " ".join(str(h["spoken"]).split()),
                          "on_screen": " ".join(str(h.get("on_screen") or "").split())})
    beats = [_beat(b, p.timed) for b in data.get("beats") or [] if isinstance(b, dict)]
    beats = [b for b in beats if b["spoken"] or b["on_screen"] or b["visual"]]
    if not beats:
        raise ValueError("the reply had no beats")
    return {"title": " ".join(str(data.get("title") or "").split())[:120], "hooks": hooks, "beats": beats,
            "caption": str(data.get("caption") or "").strip(), "hashtags": _tags(data.get("hashtags")),
            "thumbnail": " ".join(str(data.get("thumbnail") or "").split()),
            "music": " ".join(str(data.get("music") or "").split()),
            "questions": [str(q).strip() for q in data.get("questions") or [] if str(q).strip()][:8]}


TEMPLATE_HOOKS = (3, 10, 21)        # Nobody Tells You, If This Then Watch, Mid-Sentence Start: they fit most ideas


def _fill(template: str, idea: str) -> str:
    """Fill a formula's first {slot} with the idea and leave the others as {{placeholders}}."""
    first = [True]

    def rep(m):
        if first[0]:
            first[0] = False
            return f"{{{{{m.group(1)}: {idea}}}}}"
        return f"{{{{{m.group(1)}}}}}"
    return re.sub(r"\{([^{}]+)\}", rep, template)


def template(idea: str, p: platforms.Platform, length: int) -> dict:
    """A structure to fill in by hand when no AI is set up."""
    idea = " ".join(idea.split())[:200] or "your idea"
    hooks = []
    for fid in TEMPLATE_HOOKS:
        f = formula(fid)
        if f:
            hooks.append({"formula": fid, "spoken": _fill(f["template"], idea), "on_screen": f["on_screen"]})
    if p.format == "carousel":
        n = length
        rows = [("COVER", "{{6-word promise}}", "{{one line under it}}", "Big headline, one image, slide number 1/%d" % n),
                ("STAKE", "{{why it matters}}", "{{one sentence that stands alone}}", "Headline + one line")]
        rows += [(f"IDEA {i}", f"{{{{step {i} headline}}}}", f"{{{{at most {p.item_max} words}}}}", "Headline, short body, icon")
                 for i in range(1, max(1, n - 3) + 1)]
        rows += [("RECAP", "{{the whole thing as a list}}", "{{3-5 short lines}}", "The screenshot slide"),
                 ("CTA", "{{save / comment KEYWORD / follow}}", "{{one ask}}", "Handle, one action")]
        beats = [{"label": a, "on_screen": b, "spoken": c, "visual": d, "shot": "slide"} for a, b, c, d in rows[:max(n, 4)]]
    elif p.format == "text":
        beats = [{"label": "HOOK", "spoken": hooks[0]["spoken"] if hooks else idea, "shot": "post"}]
        beats += [{"label": f"POINT {i}", "spoken": f"{{{{point {i}: one idea, one concrete detail}}}}", "shot": "post"}
                  for i in range(1, max(1, length - 2) + 1)]
        beats.append({"label": "CTA", "spoken": "{{sum it up in one line, then one ask}}", "shot": "post"})
    else:
        body = max(1, (length - 10) // 5) if p.format != "long" else max(3, length // 120)
        beats = [{"label": "COLD OPEN" if p.format == "long" else "HOOK", "spoken": hooks[0]["spoken"] if hooks else idea,
                  "on_screen": hooks[0]["on_screen"] if hooks else "", "visual": "Motion in the first frame: start mid-action",
                  "shot": "close-up", "camera": "push in", "sfx": "whoosh"},
                 {"label": "STAKE", "spoken": "{{why this matters to the person watching, one line}}",
                  "on_screen": "{{3-word stake}}", "visual": "Cut to a new angle", "shot": "medium", "camera": "static"}]
        for i in range(1, body + 1):
            beats.append({"label": f"{'CHAPTER' if p.format == 'long' else 'BODY'} {i}",
                          "spoken": f"{{{{point {i}: one idea with a number, name or example}}}}",
                          "on_screen": f"{{{{point {i} in 3 words}}}}", "visual": "Show it: b-roll, screen or demo",
                          "shot": "b-roll" if i % 2 else "close-up", "camera": "zoom cut" if i % 2 else "static"})
        beats += [{"label": "PAYOFF", "spoken": "{{deliver what the hook promised}}", "on_screen": "{{the result}}",
                   "visual": "The result on screen", "shot": "close-up", "camera": "push in", "sfx": "impact"},
                  {"label": "CTA", "spoken": "{{one ask, echoing a word from the hook}}", "on_screen": "{{ask}}",
                   "visual": "Back to the first frame so it loops", "shot": "medium", "camera": "static"}]
    beats = [_beat(b, p.timed) for b in beats]
    return {"title": idea[:80], "hooks": hooks, "beats": beats, "caption": "{{hook line}}\n\n{{one line of context}}\n\n{{one ask}}",
            "hashtags": [], "thumbnail": "", "music": "",
            "questions": ["Add a free Groq or Gemini key in Settings and the script is written for you; "
                          "for now, fill in the {{placeholders}}."]}


def _norm(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9$]+", (text or "").lower()))


IGNORE = igbeats.STOPWORDS | {"about", "what", "how", "why", "who", "when", "into", "than", "then", "there", "their",
                              "would", "could", "about", "people", "thing", "things", "really", "very", "make", "made"}


def drift(s: dict) -> list[str]:
    """Lines pasted from the hook formulas' examples, and a script that isn't about the idea at all."""
    out = []
    examples = [_norm(h["example"]) for h in _hooks_data()["hooks"]]
    lines = [h.get("spoken") for h in s.get("hooks") or []] + [b.get("spoken") for b in s.get("beats") or []]
    copied = []
    for line in lines:
        n = _norm(line)
        if len(n.split()) >= 4 and any(n in ex or ex in n for ex in examples):
            copied.append(line)
    if copied:
        out.append(f"{len(set(copied))} line(s) were copied from the hook formulas' examples (e.g. \"{copied[0]}\"). "
                   "Rewrite them about this idea.")
    idea = {w for w in _norm(s.get("idea")).split() if len(w) > 2 and w not in IGNORE}
    text = set(_norm(" ".join(x or "" for x in lines + [s.get("caption"), s.get("title")])).split())
    if s.get("by", "").startswith("ai:") and len(idea) >= 3 and not idea & text:
        out.append("The script doesn't mention anything from the idea. It has to be about: " + (s.get("idea") or "")[:160])
    return out


def serious(s: dict) -> list[str]:
    """The problems worth one more AI pass: length far off target, a weak hook, an empty or repeated script,
    lines pasted from the formula examples, or a script that isn't about the idea."""
    p = platforms.get(s.get("platform")) or platforms.PLATFORMS["tiktok"]
    out = drift(s)
    target = float(s.get("length") or 0)
    if p.timed and target and not 0.6 * target <= float(s.get("total") or 0) <= 1.4 * target:
        out.append(f"The script runs about {s.get('total', 0):.0f}s but should run about {target:g}s "
                   f"(about {int(target * (s.get('wpm') or p.wpm) / 60)} spoken words).")
    if not p.timed and not p.length[0] <= len(s.get("beats") or []) <= p.length[1]:
        out.append(f"It has {len(s.get('beats') or [])} {p.unit}; it needs {p.length[0]}-{p.length[1]}.")
    hooks = s.get("hooks") or []
    if hooks and max(h.get("score", 0) for h in hooks) < 50:
        weak = max(hooks, key=lambda h: h.get("score", 0))
        out.append(f"The best hook only scores {weak.get('score', 0):.0f}/100 (weakest: {str(weak.get('weakest', '')).lower()}): "
                   "write hooks with a number or name, something at stake, the payoff in the first 3 words and 5-12 words.")
    lines = [" ".join((b.get("spoken") or "").lower().split()) for b in s.get("beats") or []]
    lines = [x for x in lines if x]
    if len(lines) != len(set(lines)):
        out.append("Some beats repeat the same line. Every beat must say something new.")
    return out


def improve(s: dict, voice: dict | None = None, problems: list[str] | None = None,
            note: str = "") -> tuple[dict, str] | None:
    """One AI pass that fixes the script's flags (and an optional note from the creator). None without AI."""
    p = platforms.get(s.get("platform")) or platforms.PLATFORMS["tiktok"]
    from recaply.providers.llm import llm_chain
    chain = llm_chain()
    if chain is None:
        return None
    problems = list(problems if problems is not None else serious(s)) + list(s.get("notes") or [])
    keep = {k: s.get(k) for k in ("title", "caption", "hashtags", "thumbnail", "music", "questions")}
    keep["hooks"] = [{k: h.get(k) for k in ("formula", "spoken", "on_screen")} for h in s.get("hooks") or []]
    keep["beats"] = [{k: b.get(k) for k in ("label", "spoken", "on_screen", "visual", "shot", "camera", "broll", "sfx", "music")
                      if b.get(k)} for b in s.get("beats") or []]
    prompt = (_prompt(s.get("idea") or s.get("title") or "", p, int(s.get("length") or p.length[2]),
                      s.get("tone") or "punchy", voice, "", "")
              + "\n\nHere is the current draft:\n" + json.dumps(keep, ensure_ascii=False)[:9000]
              + "\n\nRewrite it, fixing these problems (keep everything that works):\n"
              + "\n".join(f"- {x}" for x in dict.fromkeys(problems))
              + (f"\n\nThe creator's note: {note.strip()[:600]}" if note.strip() else "")
              + "\n\nReply with the whole script in the same JSON shape.")
    try:
        data, _ = chain.complete_json(SYSTEM, prompt, max_tokens=7000)
        body = from_ai(data if isinstance(data, dict) else {}, p)
    except Exception as e:  # noqa: BLE001
        log.warning("script improve failed", error=str(e)[:200])
        return None
    out = {**s, **body, "hook": 0, "by": f"ai:{chain.provider}"}
    finish(out, voice)
    _pick_hook(out, voice)
    return out, out["by"]


def _pick_hook(s: dict, voice: dict | None) -> None:
    """Open with the best-scoring hook when it clearly beats the one the writer chose."""
    hooks = s.get("hooks") or []
    if not hooks:
        return
    best = max(range(len(hooks)), key=lambda i: hooks[i]["score"])
    opener = s["beats"][0]["spoken"] if s.get("beats") else ""
    current = next((i for i, h in enumerate(hooks) if h["spoken"] == opener), 0)
    s["hook"] = current
    if best != current and hooks[best]["score"] >= hooks[current]["score"] + 8:
        choose_hook(s, best)
        finish(s, voice)


def generate(idea: str, platform: str, length=None, tone: str = "punchy", voice: dict | None = None,
             source: str = "", extra: str = "", auto_fix: bool = True) -> tuple[dict, str]:
    """(a checked script, who wrote it: "ai:<provider>" or "template"). With AI, a draft with serious problems
    (see `serious`) gets one more pass that fixes them."""
    p = platforms.get(platform) or platforms.PLATFORMS["tiktok"]
    length = platforms.clamp_length(p, length if length is not None else p.length[2])
    tone = tone if tone in TONES else "punchy"
    body, by = None, "template"
    from recaply.providers.llm import llm_chain
    chain = llm_chain()
    if chain is not None:
        try:
            data, _ = chain.complete_json(SYSTEM, _prompt(idea, p, length, tone, voice, source, extra), max_tokens=7000)
            body, by = from_ai(data if isinstance(data, dict) else {}, p), f"ai:{chain.provider}"
        except Exception as e:  # noqa: BLE001 — a structure to fill in beats an error
            log.warning("script AI failed", error=str(e)[:200])
    if body is None:
        body = template(idea, p, length)
    s = {"platform": p.key, "idea": idea.strip(), "length": length, "tone": tone, "hook": 0, "by": by, **body}
    finish(s, voice)
    _pick_hook(s, voice)
    if by != "template" and auto_fix:
        problems = serious(s)
        if problems:
            better = improve(s, voice, problems)
            if better and len(serious(better[0])) <= len(problems):
                s, by = better
    return s, by


def adapt(s: dict, platform: str, voice: dict | None = None) -> tuple[dict, str]:
    """The same idea rewritten for another platform (a new script; the original is unchanged)."""
    p = platforms.get(platform)
    if p is None:
        raise ValueError("unknown platform")
    source = to_text(s)
    extra = (f"This is an adaptation of an existing {platforms.get(s.get('platform')).label if platforms.get(s.get('platform')) else ''} "
             "script (the source material). Keep its facts, best lines and voice; reshape it for the new platform.")
    out, by = generate(s.get("idea") or s.get("title") or "", p.key, None, s.get("tone") or "punchy", voice,
                       source, extra)
    out["adapted_from"] = s.get("id")
    return out, by


# ---------------------------------------------------------------- export

def _tc(seconds: float) -> str:
    m, sec = divmod(max(0.0, float(seconds or 0)), 60)
    return f"{int(m)}:{sec:04.1f}"


def to_text(s: dict) -> str:
    """The script as plain lines (spoken text with on-screen text in brackets)."""
    out = []
    for b in s.get("beats") or []:
        line = b.get("spoken") or ""
        if b.get("on_screen"):
            line += f"  [{b['on_screen']}]"
        out.append(line.strip())
    return "\n".join(x for x in out if x)


def to_markdown(s: dict) -> str:
    p = platforms.get(s.get("platform")) or platforms.PLATFORMS["tiktok"]
    lines = [f"# {s.get('title') or 'Script'}", "",
             f"**{p.label}** · {p.aspect} · "
             + (f"~{s.get('total', 0):.0f}s of {s.get('length')}s" if p.timed else f"{len(s.get('beats') or [])} {p.unit}")
             + (f" · human score {s['human']['score']:.0f} {s['human']['verdict']}" if (s.get("human") or {}).get("score") is not None else ""),
             ""]
    if s.get("idea"):
        lines += [f"> {s['idea']}", ""]
    hooks = s.get("hooks") or []
    if hooks:
        lines += ["## Hooks", "", "| score | formula | spoken | on screen |", "| --- | --- | --- | --- |"]
        for i, h in enumerate(hooks):
            mark = " ✓" if i == s.get("hook") else ""
            lines.append(f"| {h.get('score', 0):.0f} {h.get('verdict', '')}{mark} | {h.get('formula_name') or '-'} | "
                         f"{h['spoken']} | {h.get('on_screen') or ''} |")
        lines.append("")
    lines += ["## Storyboard", ""]
    for i, b in enumerate(s.get("beats") or [], 1):
        head = f"### {i}. {b.get('label') or 'BEAT'}"
        if p.timed:
            head += f"  ({_tc(b.get('start', 0))}, {b.get('dur', 0):.1f}s)"
        lines += [head, ""]
        if b.get("spoken"):
            lines.append(f"**{'Say' if p.timed else 'Text'}:** {b['spoken']}")
        if b.get("on_screen"):
            lines.append(f"**{'On screen' if p.format != 'carousel' else 'Headline'}:** {b['on_screen']}")
        shot = " · ".join(x for x in (b.get("shot"), b.get("camera")) if x)
        if b.get("visual") or shot:
            lines.append(f"**Visual:** {b.get('visual') or ''}" + (f" ({shot})" if shot else ""))
        for k, label in (("broll", "B-roll"), ("sfx", "SFX"), ("music", "Music")):
            if b.get(k):
                lines.append(f"**{label}:** {b[k]}")
        for f in b.get("flags") or []:
            lines.append(f"> ⚠ {f}")
        lines.append("")
    if s.get("caption"):
        lines += ["## Caption", "", s["caption"]]
        if s.get("hashtags"):
            lines += ["", " ".join("#" + t for t in s["hashtags"])]
        lines.append("")
    for k, label in (("thumbnail", "Thumbnail / cover"), ("music", "Music")):
        if s.get(k):
            lines += [f"**{label}:** {s[k]}", ""]
    if s.get("notes"):
        lines += ["## Checks", ""] + [f"- {n}" for n in s["notes"]] + [""]
    if s.get("questions"):
        lines += ["## Before you shoot", ""] + [f"- {q}" for q in s["questions"]] + [""]
    return "\n".join(lines).rstrip() + "\n"


def summary(s: dict) -> dict:
    """The small version for lists."""
    hooks = s.get("hooks") or []
    h = hooks[s.get("hook") or 0] if hooks and 0 <= (s.get("hook") or 0) < len(hooks) else None
    return {"title": s.get("title") or "", "platform": s.get("platform"), "length": s.get("length"),
            "total": s.get("total"), "beats": len(s.get("beats") or []), "hook_score": h.get("score") if h else None,
            "hook": (s.get("beats") or [{}])[0].get("spoken", "")[:140], "by": s.get("by"),
            "human": (s.get("human") or {}).get("score")}
