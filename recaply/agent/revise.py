"""
A review note -> concrete changes to one short.

    changes = revise.interpret("less zoom, no music, cut the first 2 seconds", current_options)
    # {"options": {"fx": "punch", "bgm": ""}, "trim": {"start": 2.0, "end": 0.0}, "summary": [...]}

Plain rules handle the common notes, so revising works without any AI provider; when a note says
something the rules don't know and an LLM is configured, the model maps it onto the same keys. The
agent then re-renders from the changed options (it never starts the whole clip search over).
"""

from __future__ import annotations

import re

from recaply.log import get_logger

log = get_logger("agent.revise")
FX_STEPS = ("hype", "punch", "music", "")          # most effects -> none
NUM = r"(\d+(?:\.\d+)?)"


def _seconds(text: str, default: float) -> float:
    m = re.search(NUM + r"\s*(?:s\b|sec|second)", text)
    return float(m.group(1)) if m else default


def rules(note: str, current: dict) -> tuple[dict, dict, list[str]]:
    """(option changes, trim deltas {"start", "end", "first_sentence"}, what was understood)."""
    n = " " + " ".join(note.lower().split()) + " "
    opts: dict = {}
    trim: dict = {}
    said: list[str] = []
    fx = current.get("fx", "")

    def has(*phrases: str) -> bool:
        return any(p in n for p in phrases)

    # music
    if has("no music", "remove the music", "remove music", "without music", "mute the music", "kill the music"):
        opts["bgm"] = ""
        said.append("music removed")
    elif has("louder music", "more music", "music louder", "turn up the music", "music up"):
        opts["bgm_level"] = round(min(0.6, float(current.get("bgm_level", 0.2)) * 1.6), 3)
        said.append("music louder")
    elif has("quieter music", "less music", "lower music", "music quieter", "music lower", "music down", "music too loud"):
        opts["bgm_level"] = round(max(0.05, float(current.get("bgm_level", 0.2)) * 0.6), 3)
        said.append("music quieter")
    if has("different music", "another song", "change the music", "change music", "other song", "new song", "different song"):
        opts["bgm_next"] = True
        said.append("a different track")
    for mood in ("phonk", "funny", "chill", "dramatic", "sad", "hype"):
        if has(f"{mood} music", f"{mood} song", f"{mood} track"):
            opts["bgm"] = f"mood:{mood}"
            said.append(f"{mood} music")
    # effects
    if has("no effects", "no zoom", "no zooms", "remove the effects", "without effects", "no flashes"):
        opts["fx"] = ""
        said.append("effects removed")
    elif has("less zoom", "fewer zoom", "less effects", "fewer effects", "too much zoom", "calmer", "less hype",
             "too many effects", "less flash"):
        i = FX_STEPS.index(fx) if fx in FX_STEPS else 0
        opts["fx"] = FX_STEPS[min(len(FX_STEPS) - 1, i + 1)]
        said.append("fewer effects")
    elif has("more zoom", "more effects", "more hype", "more energy", "more punch", "more flashes"):
        opts["fx"] = "hype"
        said.append("more effects")
    if has("no sfx", "no sound effects", "remove the sound effects", "without sound effects", "no whoosh"):
        opts["sfx"] = False
        said.append("sound effects removed")
    elif has("add sound effects", "more sound effects", "add sfx"):
        opts["sfx"] = True
        opts["fx"] = opts.get("fx") or fx or "hype"
        said.append("sound effects on")
    # captions and title
    if has("no captions", "remove captions", "remove the captions", "no subtitles"):
        opts["captions"] = "none"
        said.append("captions removed")
    elif has("smaller captions", "captions smaller", "captions too big", "smaller text"):
        opts["caption_style"] = {**(current.get("caption_style") or {}), "size": 72}
        said.append("smaller captions")
    elif has("bigger captions", "captions bigger", "larger captions", "bigger text"):
        opts["caption_style"] = {**(current.get("caption_style") or {}), "size": 112}
        said.append("bigger captions")
    if has("no title", "remove the title", "no banner", "remove the banner"):
        opts["banner"] = False
        said.append("title banner removed")
    elif has("add a title", "add title", "add the banner", "title on top"):
        opts["banner"] = True
        said.append("title banner on")
    if has("no cold open", "remove the cold open", "no replay at the start", "don't start with the ending",
           "dont start with the ending", "no flash forward", "remove the intro"):
        opts["cold_open"] = False
        said.append("no cold open")
    elif has("cold open", "start with the best part", "big moment first", "flash forward"):
        opts["cold_open"] = True
        said.append("big moment first")
    if has("emoji"):
        opts["emoji"] = not has("no emoji", "remove emoji", "without emoji")
        said.append("emoji " + ("on" if opts["emoji"] else "off"))
    # cut points: each clause on its own, so "cut the first 3 s and end earlier" keeps its numbers apart
    for clause in re.split(r",|;|\band\b|\bthen\b", n):
        c = f" {clause.strip()} "
        if not clause.strip():
            continue
        if any(p in c for p in ("cut the first sentence", "skip the first sentence", "remove the first sentence",
                                "drop the first sentence")):
            trim["first_sentence"] = True
            said.append("first sentence cut")
        elif re.search(r"(cut|skip|remove|drop|trim) the (first|start|beginning|intro)", c) or " start later" in c:
            trim["start"] = _seconds(c, 2.0)
            said.append(f"starts {trim['start']:g} s later")
        elif any(p in c for p in ("start earlier", "more setup", "more context", "begin earlier")):
            trim["start"] = -_seconds(c, 3.0)
            said.append(f"starts {-trim['start']:g} s earlier")
        if re.search(r"(cut|skip|remove|drop|trim) the (last|end|ending|outro)", c) or                 any(p in c for p in ("end earlier", "end sooner", " shorter")):
            trim["end"] = -_seconds(c, 2.0)
            said.append(f"ends {-trim['end']:g} s earlier")
        elif any(p in c for p in ("end later", "longer ending", "keep the reaction", "let it breathe", " longer")):
            trim["end"] = _seconds(c, 3.0)
            said.append(f"ends {trim['end']:g} s later")
    return opts, trim, said


LLM_KEYS = {
    "fx": "effects: 'hype' (most), 'punch', 'music' (least) or '' (none)",
    "sfx": "true/false: sound effects on the hits",
    "captions": "'viral', 'bold', 'bold_yellow', 'neon', 'single', 'clean' or 'none'",
    "banner": "true/false: the title held on top",
    "bgm": "'' for no music, or 'mood:hype' / 'mood:phonk' / 'mood:funny' / 'mood:chill' / 'mood:dramatic'",
    "bgm_level": "music level 0.05-0.6 (now {bgm_level})",
    "emoji": "true/false",
    "cold_open": "true/false: the big moment played first as the hook, then the whole short",
    "tighten": "true/false: remove pauses and filler words",
    "layout": "'auto', 'face', 'split', 'center', 'action'",
}


def ask_llm(note: str, current: dict) -> tuple[dict, dict, list[str]]:
    from recaply.providers.llm import get_llm
    llm = get_llm("auto")
    if llm is None:
        return {}, {}, []
    keys = "\n".join(f'- "{k}": {v.format(**{"bgm_level": current.get("bgm_level", 0.2)})}' for k, v in LLM_KEYS.items())
    system = "You turn a video editor's review note into setting changes. Answer with JSON only."
    prompt = (f"Current settings: {current}\n\nThe note: {note!r}\n\nAllowed settings:\n{keys}\n"
              '- "trim_start": seconds to move the start (positive = later), "trim_end": seconds to move the end '
              "(negative = earlier)\n\n"
              'Return {"options": {...only the keys that change...}, "trim_start": 0, "trim_end": 0, '
              '"summary": "what you changed, max 12 words"}')
    try:
        data, _ = llm.complete_json(system, prompt, max_tokens=600)
    except Exception as e:  # noqa: BLE001
        log.warning("revise llm failed", error=str(e)[:200])
        return {}, {}, []
    opts = {k: v for k, v in (data.get("options") or {}).items() if k in LLM_KEYS}
    trim = {}
    for src, dst in (("trim_start", "start"), ("trim_end", "end")):
        try:
            v = float(data.get(src) or 0)
        except (TypeError, ValueError):
            v = 0.0
        if v:
            trim[dst] = max(-15.0, min(15.0, v))
    summary = str(data.get("summary") or "").strip()[:120]
    return opts, trim, [summary] if summary else []


def interpret(note: str, current: dict) -> dict:
    opts, trim, said = rules(note, current)
    if not opts and not trim:
        opts, trim, said = ask_llm(note, current)
    return {"options": opts, "trim": trim, "summary": said}
