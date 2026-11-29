"""
Render styles for the agent, measured from the reference reels (Drive folder, 2026-11-29):

    reel  length  size       cuts/min  loudness   look
    1     44 s    720x934    ~7        -4.8 LUFS  facecam / GTA 6 gameplay alternating, 1-3 word ALL-CAPS captions
                                                  in yellow / green / white, red flash, "BUSTED" ending, emoji
    2     13 s    720x1280   ~9        -15.9      white title box + emoji on top, 2-4 word captions, keyword yellow
    3     12 s    720x1280   ~34       -14.1      bold caps title with a yellow name on top, one-word captions in
                                                  green / pink, yellow tint flashes, punch-ins every ~1.5 s
    4     21 s    720x720    ~20       -7.2       white title box, green caption words, tint flashes
    5     24 s    1080x1920  ~25       -14.1      one-word captions, yellow flash, zoom punches, flag sticker

What they share: a title held on top for the whole reel, big outlined capitals in the middle with the
spoken word coloured, and loud, upfront audio. Looked at frame by frame, the edit is MOTIVATED: a framing is
held for a whole sentence, the hard cut to a tight (sometimes tilted) shot comes on a strong line, the one
big moment gets the flash / speed lines / shake / boom, colour washes follow the emotion (red, yellow, green),
and quiet parts stay quiet (recaply.render.fx directs this). The "viral" style also opens with the big moment
(cold open) as the hook. "clean" is the same without the effects, for creators who want less.
"""

from __future__ import annotations

VIRAL = {
    "export": "shorts", "layout": "auto", "captions": "viral", "hook": True, "banner": True, "context": False,
    "emoji": False, "tighten": True, "use_brand": True, "fx": "hype", "bgm": "mood:hype", "bgm_level": 0.18,
    "loudness": True, "teaser": False, "broll": False, "cold_open": True,
}
CLEAN = {**VIRAL, "fx": "", "captions": "bold_yellow", "bgm": "", "banner": True, "cold_open": False}
PODCAST = {**VIRAL, "fx": "punch", "captions": "bold", "bgm": "mood:chill", "bgm_level": 0.12}

STYLES = {
    "viral": {"label": "Viral (from your references)", "options": VIRAL},
    "podcast": {"label": "Podcast punch", "options": PODCAST},
    "clean": {"label": "Clean (no effects or music)", "options": CLEAN},
}
DEFAULT = "viral"


def options(style: str, overrides: dict | None = None) -> dict:
    """Render options for a style, with a clip's own changes (from review notes) on top."""
    base = dict((STYLES.get(style) or STYLES[DEFAULT])["options"])
    base.update(overrides or {})
    return base
