"""Scripts: hook scoring, the humanizer, beat timing, every platform's shape, the AI path (faked) and the API."""

from flask import Flask

from recaply.script import platforms, writer


class FakeChain:
    """Stands in for the AI chain: returns `replies` in turn and records the prompts."""
    provider = "fake"

    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    def complete_json(self, system, prompt, max_tokens=8000):
        self.prompts.append(prompt)
        return self.replies.pop(0), None


def _ai(monkeypatch, *replies):
    from recaply.providers import llm
    chain = FakeChain(*replies)
    monkeypatch.setattr(llm, "llm_chain", lambda *a, **k: chain)
    return chain


GOOD = {
    "title": "Proposals in 20 minutes",
    "hooks": [
        {"formula": 2, "spoken": "Stop writing proposals from scratch.", "on_screen": "STOP FROM SCRATCH"},
        {"formula": 5, "spoken": "Proposals took me five hours. Twenty minutes now.", "on_screen": "5 HOURS → 20 MIN"},
        {"formula": 3, "spoken": "Nobody tells you proposals are mostly copy and paste.", "on_screen": "MOSTLY COPY PASTE"},
    ],
    "beats": [
        {"label": "HOOK", "spoken": "Stop writing proposals from scratch.", "on_screen": "STOP FROM SCRATCH", "visual": "Me deleting a doc",
         "shot": "close-up", "camera": "push in", "sfx": "whoosh"},
        {"label": "STAKE", "spoken": "I lost five hours a week to formatting, for two years.", "on_screen": "5 HRS A WEEK",
         "visual": "Calendar full of blocks", "shot": "screen recording", "camera": "zoom cut"},
        {"label": "BODY", "spoken": "Now one template in Notion fills the client name, scope and price.", "on_screen": "ONE TEMPLATE",
         "visual": "The template filling in", "shot": "screen recording", "camera": "static"},
        {"label": "BODY", "spoken": "I only write the two paragraphs that are actually about them.", "on_screen": "2 PARAGRAPHS",
         "visual": "Typing", "shot": "close-up", "camera": "handheld"},
        {"label": "PAYOFF", "spoken": "Last Tuesday it took twenty minutes, start to send.", "on_screen": "20 MINUTES",
         "visual": "Send button", "shot": "close-up", "camera": "push in", "sfx": "ding"},
        {"label": "CTA", "spoken": "Comment PROPOSALS and I'll send you the template.", "on_screen": "COMMENT PROPOSALS",
         "visual": "Back to the doc", "shot": "medium", "camera": "static"},
    ],
    "caption": "Proposals took me five hours. Now twenty minutes — here's the template.\n\nComment PROPOSALS.",
    "hashtags": ["#freelance", "proposals", "notion"],
    "thumbnail": "Me holding a timer, text 20 MIN",
    "music": "Lo-fi beat, drop on the payoff",
    "questions": ["Which tool is the template in?"],
}


# ---------------------------------------------------------------- local checks

def test_every_platform_has_a_sane_shape():
    assert {"tiktok", "instagram_reel", "youtube_short", "youtube_video", "linkedin_post", "x_thread",
            "instagram_carousel", "facebook_reel"} <= set(platforms.PLATFORMS)
    for p in platforms.PLATFORMS.values():
        lo, hi, d = p.length
        assert p.format in platforms.FORMATS and lo <= d <= hi and p.rules
        assert p.public()["unit"] in ("seconds", "slides", "posts", "paragraphs")
    grouped = [k for _, keys in platforms.GROUPS for k in keys]
    assert sorted(grouped) == sorted(platforms.PLATFORMS)
    assert platforms.clamp_length(platforms.get("tiktok"), 999) == 60 and platforms.clamp_length(platforms.get("tiktok"), "x") == 30


def test_hooks_are_scored_and_named():
    good = writer.score_hook("$18,000 is what one missing clause cost me.")
    bad = writer.score_hook("Hey guys, in this video I'm going to show you something.")
    assert good["score"] > 70 and good["verdict"] == "STRONG"
    assert bad["score"] < 40 and bad["flags"]
    assert writer.classify("$18,000 is what one missing clause cost me.")["name"] == "Cost Confession"
    assert len(writer.formulas()) == 26


def test_the_humanizer_strips_machine_tells():
    out, fixed, _ = writer.clean("This is a robust — seamless way to delve into it.​")
    assert "—" not in out and "​" not in out and "delve" not in out.lower() and fixed >= 3


def test_template_without_ai_for_every_format():
    for key in ("tiktok", "youtube_video", "instagram_carousel", "x_thread", "linkedin_post", "linkedin_video"):
        s, by = writer.generate("I edit a GTA clip in 4 minutes with one preset", key)
        p = platforms.get(key)
        assert by == "template" and s["platform"] == key and s["beats"] and len(s["hooks"]) == 3
        assert s["placeholders"], "a template says what to fill in"
        if p.timed:
            assert s["total"] > 0 and all("start" in b and "dur" in b for b in s["beats"])
        else:
            assert s["total"] == len(s["beats"])
        assert writer.to_markdown(s).startswith("# ")


def test_timing_flags_a_slow_hook_long_beats_and_the_length():
    p = platforms.get("tiktok")
    beats = [{"spoken": "So basically what I wanted to talk about today is something that a lot of people get wrong all the time"},
             {"spoken": "word " * 40},
             {"spoken": "Done."}]
    total, notes = writer.time_beats(beats, p, 165, 30)
    assert beats[0]["flags"] and beats[1]["flags"] and total < 30
    joined = " ".join(notes)
    assert "hook takes" in joined and "longer than" in joined and "under the 30s target" in joined


# ---------------------------------------------------------------- with AI (faked)

def test_ai_script_is_cleaned_scored_and_opens_with_the_best_hook(monkeypatch):
    chain = _ai(monkeypatch, GOOD)
    s, by = writer.generate("we cut proposal time from 5 hours to 20 minutes", "instagram_reel", 25, "punchy",
                            {"audience": "freelance designers", "wpm": "170"}, auto_fix=False)
    assert by == "ai:fake" and len(chain.prompts) == 1
    assert "freelance designers" in chain.prompts[0] and "Instagram Reel" in chain.prompts[0]
    assert "—" not in s["caption"] and s["hashtags"] == ["freelance", "proposals", "notion"]
    scores = [h["score"] for h in s["hooks"]]
    best = scores.index(max(scores))
    if max(scores) >= scores[0] + 8:
        assert s["hook"] == best and s["beats"][0]["spoken"] == s["hooks"][best]["spoken"]
    assert s["wpm"] == 170 and s["beats"][0]["start"] == 0 and s["total"] > 10
    assert all(h["formula_name"] for h in s["hooks"])


def test_a_thin_draft_gets_one_fixing_pass(monkeypatch):
    thin = {**GOOD, "beats": GOOD["beats"][:2]}
    chain = _ai(monkeypatch, thin, GOOD)
    s, _ = writer.generate("proposals", "tiktok", 30)
    assert len(chain.prompts) == 2 and "should run about 30s" in chain.prompts[1]
    assert len(s["beats"]) == len(GOOD["beats"])


def test_choosing_a_hook_rewrites_the_opening():
    s, _ = writer.generate("x", "tiktok")
    writer.choose_hook(s, 2)
    assert s["hook"] == 2 and s["beats"][0]["spoken"] == s["hooks"][2]["spoken"]


def test_adapt_rewrites_for_another_platform(monkeypatch):
    chain = _ai(monkeypatch, GOOD, {**GOOD, "beats": [{"label": "HOOK", "spoken": "Proposals took me five hours. Now twenty minutes."},
                                                      {"label": "POINT", "spoken": "One template."},
                                                      {"label": "POINT", "spoken": "Two paragraphs."},
                                                      {"label": "CTA", "spoken": "What's your slowest task?"}]})
    s, _ = writer.generate("proposals", "tiktok", auto_fix=False)
    out, _ = writer.adapt(s, "linkedin_post")
    assert out["platform"] == "linkedin_post" and out["format"] == "text"
    assert "Stop writing proposals from scratch." in chain.prompts[1]          # the original is the source


# ---------------------------------------------------------------- the API

def _client(monkeypatch):
    import clip_routes
    import script_routes
    from test_studio_app import FakeAuth
    monkeypatch.setattr(script_routes, "auth", FakeAuth)
    monkeypatch.setattr(clip_routes, "auth", FakeAuth)
    app = Flask(__name__)
    app.register_blueprint(script_routes.bp)
    return app.test_client()


def test_api_write_edit_adapt_export_delete(monkeypatch):
    from test_studio_app import FakeAuth
    c = _client(monkeypatch)
    opts = c.get("/api/scripts/options").get_json()
    assert len(opts["formulas"]) == 26 and any(p["key"] == "youtube_video" for p in opts["platforms"])

    assert c.post("/api/scripts", json={"idea": "x", "platform": "myspace"}).status_code == 400
    r = c.post("/api/scripts", json={"idea": "I edit a GTA clip in 4 minutes", "platform": "youtube_short", "length": 40})
    assert r.status_code == 200, r.get_json()
    s = r.get_json()["script"]
    sid = s["id"]
    assert s["platform"] == "youtube_short" and s["length"] == 40

    beats = s["beats"]
    beats[0]["spoken"] = "I edit a GTA clip in four minutes — here's how."
    r = c.put(f"/api/scripts/{sid}", json={"beats": beats, "title": "Four minute edits", "hashtags": "#gta6 #edit"})
    s = r.get_json()["script"]
    assert s["title"] == "Four minute edits" and s["hashtags"] == ["gta6", "edit"] and "—" not in s["beats"][0]["spoken"]

    r = c.post(f"/api/scripts/{sid}/hook", json={"index": 1})
    assert r.get_json()["script"]["hook"] == 1
    assert c.post(f"/api/scripts/{sid}/hook", json={"index": 9}).status_code == 400

    assert c.post(f"/api/scripts/{sid}/improve", json={}).status_code == 503        # no AI in tests

    r = c.post(f"/api/scripts/{sid}/adapt", json={"platform": "x_thread"})
    assert r.get_json()["script"]["platform"] == "x_thread" and r.get_json()["script"]["id"] != sid

    md = c.get(f"/api/scripts/{sid}/export.md")
    assert md.status_code == 200 and b"# Four minute edits" in md.data and "attachment" in md.headers["Content-Disposition"]

    ids = [x["id"] for x in c.get("/api/scripts").get_json()["scripts"]]
    assert sid in ids

    FakeAuth.me = 99                                        # someone else can't see it
    try:
        assert c.get(f"/api/scripts/{sid}").status_code == 404
        assert sid not in [x["id"] for x in c.get("/api/scripts").get_json()["scripts"]]
    finally:
        FakeAuth.me = 7
    assert c.delete(f"/api/scripts/{sid}").status_code == 200
    assert c.get(f"/api/scripts/{sid}").status_code == 404


def test_api_voice_and_hook_scoring(monkeypatch):
    c = _client(monkeypatch)
    r = c.put("/api/scripts/voice", json={"audience": "GTA players", "wpm": "180", "unknown": "dropped"})
    assert r.get_json()["voice"] == {"audience": "GTA players", "wpm": "180"}
    assert c.get("/api/scripts/voice").get_json()["voice"]["audience"] == "GTA players"
    s = c.post("/api/scripts", json={"idea": "GTA 6 map size", "platform": "tiktok"}).get_json()["script"]
    assert s["wpm"] == 180
    r = c.post("/api/scripts/score-hook", json={"text": "Stop driving to the airport in GTA 6."}).get_json()
    assert r["score"] > 0 and r["formula_name"] == "Negative Command"
    assert c.post("/api/scripts/score-hook", json={"text": " "}).status_code == 400


def test_copied_examples_and_off_topic_scripts_are_caught(monkeypatch):
    pasted = {**GOOD, "hooks": [{"formula": 1, "spoken": "$18,000 is what one missing clause cost me.", "on_screen": "$18,000"}]}
    chain = _ai(monkeypatch, pasted, GOOD)
    s, _ = writer.generate("we cut proposal time from 5 hours to 20 minutes", "tiktok", 25)
    assert len(chain.prompts) == 2 and "copied from the hook formulas" in chain.prompts[1]
    assert "$18,000 is what one missing clause cost me" not in chain.prompts[0]      # examples never reach the model
    off = {**GOOD, "title": "", "caption": "", "hooks": [], "beats": [{"label": "HOOK", "spoken": "Cats are great pets."}]}
    s = writer.finish({"idea": "GTA 6 trailer hid the map size", "platform": "tiktok", "by": "ai:x", **off})
    assert any("doesn't mention anything from the idea" in n for n in s["notes"])


def test_an_empty_opening_takes_the_hook_and_na_is_dropped():
    s = writer.finish({"platform": "tiktok", "by": "ai:x", "hook": 0,
                       "hooks": [{"spoken": "Stop driving in GTA 6.", "on_screen": "STOP DRIVING"}],
                       "beats": [writer._beat({"label": "HOOK", "spoken": "", "on_screen": "N/A"}, True)]})
    assert s["beats"][0]["spoken"] == "Stop driving in GTA 6." and s["beats"][0]["on_screen"] == "STOP DRIVING"
