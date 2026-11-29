"""The clip agent: picking, effects, music, checks, revisions, e-mail and the run state machine."""

import os
import subprocess
import wave

import pytest

from recaply.agent import checks, notify, orchestrator, revise, runs, style
from recaply.jobs import runner, store
from recaply.render import bgm, fx, subtitles
from recaply.render.shorts import ShortOptions


def make_video(path, seconds=16.0, w=540, h=960, tone=True):
    """A vertical test clip with a tone that gets loud in the middle (so there are peaks)."""
    audio = (["-f", "lavfi", "-i", f"sine=frequency=330:duration={seconds}",
              "-af", f"volume='if(between(t,{seconds / 2},{seconds / 2 + 0.6}),1.0,0.12)':eval=frame"]
             if tone else [])
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size={w}x{h}:rate=30:duration={seconds}",
           *audio[:4], "-map", "0:v"]
    if tone:
        cmd += ["-map", "1:a", *audio[4:], "-c:a", "aac"]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-t", str(seconds), path]
    subprocess.run(cmd, check=True)
    return path


# ---------------------------------------------------------------- picking
def clip(i, score, dur):
    return {"id": i, "score": score, "start": i * 100.0, "end": i * 100.0 + dur, "duration": dur,
            "title": f"c{i}", "reason": "r"}


def test_pick_best_keeps_length_range_and_top_scores():
    clips = [clip(1, 90, 30), clip(2, 85, 55), clip(3, 80, 20), clip(4, 40, 25), clip(5, 70, 10)]
    best = orchestrator.pick_best(clips, 3, 15, 40)
    assert [c["id"] for c in best] == [1, 3]            # 2 too long, 5 too short, 4 too far below the top


def test_pick_best_falls_back_when_nothing_fits():
    assert [c["id"] for c in orchestrator.pick_best([clip(1, 50, 90)], 3, 15, 40)] == [1]


def test_gta6_profile_lengths():
    from recaply.profiles import get_profile
    p = get_profile("gta6")
    assert (p.clip_min, p.clip_max) == (15, 40) and "Leonida" in p.vocab


# ---------------------------------------------------------------- style and options
def test_viral_style_options_parse():
    o = ShortOptions.from_dict(style.options("viral"))
    assert (o.captions, o.fx, o.banner, o.loudness, o.bgm) == ("viral", "hype", True, True, "mood:hype")
    assert ShortOptions.from_dict({"fx": "bogus"}).fx == ""


def test_banner_layer_holds_for_the_whole_short():
    L = subtitles.banner_layer("NO WAY HE DID THIS", "9:16", 1080, 1920, duration=27.5)
    assert L["end"] == 27.5 and L["bg"] == "#ffffff" and L["color"] == "#111111"
    assert "viral" in subtitles.PRESETS


# ---------------------------------------------------------------- effects
def test_plan_events_spacing_and_bounds():
    words = [{"w": "insane", "s": 3.0, "e": 3.4}, {"w": "bro", "s": 3.5, "e": 3.7}, {"w": "insane", "s": 9.0, "e": 9.3}]
    plan = fx.plan_events(words, 20.0, [(12.0, 1.0), (12.4, 0.95), (17.0, 0.8)], "hype", emphasis=("insane",))
    punches = [e.t for e in plan.of("punch")]
    assert 3.0 in punches and 9.0 in punches
    assert all(b - a >= fx.STYLES["hype"]["gap"] - 1e-6 for a, b in zip(punches, punches[1:]))
    assert all(0.25 <= e.t <= 19.4 for e in plan.events)
    assert plan.of("flash") and plan.of("shake")


def test_generated_sfx_are_valid_wavs():
    for kind in fx.SFX_KINDS:
        p = fx.generated(kind)
        with wave.open(p) as w:
            assert w.getnchannels() == 2 and w.getnframes() > 1000


def test_fx_apply_and_loudness(tmp_path):
    src = make_video(str(tmp_path / "in.mp4"), 8.0)
    plan = fx.plan_events([], 8.0, fx.audio_peaks(src), "hype")
    assert plan.of("punch")
    out = str(tmp_path / "out.mp4")
    fx.apply(src, out, plan, "hype")
    import editor
    m = editor.probe(out)
    assert abs(m["duration"] - 8.0) < 0.3 and (m["w"], m["h"]) == (540, 960) and m["audio"]
    lufs = fx.loudness(out)
    assert lufs is not None and -16 < lufs < -12


# ---------------------------------------------------------------- music
def test_bgm_moods_and_drop(tmp_path, monkeypatch):
    monkeypatch.setenv("RECAPLY_BGM_DIR", str(tmp_path))
    os.makedirs(tmp_path / "hype")
    track = str(tmp_path / "hype" / "beat.wav")
    # quiet intro, loud drop from 20 s
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=200:duration=60",
                    "-af", "volume='if(gt(t,20),1,0.05)':eval=frame", track], check=True)
    assert bgm.moods() == {"hype": 1}
    assert bgm.pick("mood:hype", 3) == track
    assert bgm.pick("mood:sad", 0) == track             # no such mood: any track
    assert 17 <= bgm.drop_offset(track, 20) <= 21


# ---------------------------------------------------------------- checks
def test_checks_pass_and_fail(tmp_path):
    good = make_video(str(tmp_path / "good.mp4"), 16.0)
    fx.loudness(good)
    res = checks.run(good, {"notes": []})
    assert checks.passed(res), res
    short = make_video(str(tmp_path / "short.mp4"), 6.0, tone=False)
    res = checks.run(short, {"notes": []})
    assert not checks.passed(res)
    assert "longer" in checks.fixes(res) and "rerender" in checks.fixes(res)     # too short, no sound


# ---------------------------------------------------------------- revisions
@pytest.mark.parametrize("note,opts,trim", [
    ("less zoom please, no music", {"fx": "punch", "bgm": ""}, {}),
    ("cut the first 3 seconds and end earlier", {}, {"start": 3.0, "end": -2.0}),
    ("bigger captions, no sound effects", {"caption_style": {"size": 112}, "sfx": False}, {}),
    ("phonk music and more hype", {"bgm": "mood:phonk", "fx": "hype"}, {}),
    ("remove the title", {"banner": False}, {}),
])
def test_revise_rules(note, opts, trim):
    o, t, said = revise.rules(note, style.options("viral"))
    for k, v in opts.items():
        assert o[k] == v
    for k, v in trim.items():
        assert t[k] == v
    assert said


def test_revise_unknown_note_without_llm():
    assert revise.interpret("make it pop like the other one", style.options("viral"))["options"] == {}


# ---------------------------------------------------------------- e-mail
def test_email_message_and_unconfigured(monkeypatch):
    monkeypatch.delenv("RECAPLY_SMTP_USER", raising=False)
    monkeypatch.delenv("RECAPLY_SMTP_PASSWORD", raising=False)
    run = {"id": 7, "url": "https://youtu.be/x"}
    cl = [{"state": "review", "title": "Busted", "clip_id": 1, "reason": "funny", "checks": []},
          {"state": "flagged", "title": "Crash", "clip_id": 2, "reason": "",
           "checks": [{"ok": False, "text": "Too quiet"}]}]
    assert "not set up" in notify.clips_ready(run, cl)
    monkeypatch.setenv("RECAPLY_SMTP_USER", "me@example.com")
    msg = notify.build(run, cl, "GTA stream")
    assert "2 clips" in msg["Subject"] and msg["To"] == "me@example.com"
    body = msg.get_body(("plain",)).get_content()
    assert "Busted" in body and "Too quiet" in body and "/studio/agent?run=7" in body


# ---------------------------------------------------------------- the state machine
class FakeQueue:
    def __init__(self):
        self.submitted = []

    def submit(self, job_id, task="analyze", priority=0, refund=None):
        self.submitted.append((job_id, task))


def test_run_flow_analyze_render_replan_review(tmp_path, monkeypatch):
    q = FakeQueue()
    monkeypatch.setattr(orchestrator, "_queue", lambda: q)
    sent = []
    monkeypatch.setattr(notify, "clips_ready", lambda run, rows, title="": sent.append(len(rows)) or "")
    run_id = orchestrator.start("owner-1", "https://youtu.be/abc", "gta6", 2)
    run = runs.get_run(run_id)
    jid = run["job_id"]
    assert q.submitted == [(jid, "analyze")] and run["state"] == "analyzing"
    store.update(jid, state="ready", result={"clips": [clip(1, 90, 30), clip(2, 88, 25), clip(3, 30, 20)],
                                             "source": {"duration": 1000, "title": "GTA stream"}})
    orchestrator.tick()                                  # picks clips 1 and 2 -> queued
    orchestrator.tick()                                  # submits one shorts task for both
    assert q.submitted[-1] == (jid, "shorts")
    args = store.get(jid)["task_args"]
    assert args["ids"] == [1, 2] and args["options"]["fx"] == "hype"
    # clip 1 renders fine, clip 2 comes out too short
    d = runner.job_dir(jid)
    os.makedirs(d, exist_ok=True)
    good = make_video(os.path.join(d, "short_01.mp4"), 16.0)
    fx.loudness(good)
    make_video(os.path.join(d, "short_02.mp4"), 6.0)
    store.set_cut(jid, "s1", {"state": "done", "file": "short_01.mp4", "notes": []})
    store.set_cut(jid, "s2", {"state": "done", "file": "short_02.mp4", "notes": []})
    orchestrator.tick()                                  # 1 -> review, 2 -> re-planned and re-submitted alone
    rows = {r["clip_id"]: r for r in runs.clips(run_id)}
    assert rows[1]["state"] == "review"
    assert rows[2]["attempt"] == 1 and rows[2]["trim"] and rows[2]["state"] == "rendering"
    assert store.get(jid)["task_args"]["trim"]["id"] == 2
    store.set_cut(jid, "s2", {"state": "done", "file": "short_02.mp4", "notes": []})
    orchestrator.tick()                                  # second failure -> flagged; nothing left -> review + e-mail
    rows = {r["clip_id"]: r for r in runs.clips(run_id)}
    assert rows[2]["state"] == "flagged"
    assert runs.get_run(run_id)["state"] == "review" and sent == [2]
    # a note re-renders clip 1 with less zoom and a later start
    out = orchestrator.revise_clip(rows[1]["id"], "less zoom, cut the first 2 seconds")
    assert out["understood"] and out["options"]["fx"] == "punch" and out["trim"]["start"] == 102.0
    assert runs.get_run(run_id)["state"] == "rendering"
    orchestrator.tick()
    assert store.get(jid)["task_args"]["options"]["fx"] == "punch"
    # approving and rejecting everything finishes the run
    store.set_cut(jid, "s1", {"state": "done", "file": "short_01.mp4", "notes": []})
    orchestrator.tick()
    orchestrator.decide(rows[1]["id"], "approve")
    orchestrator.decide(rows[2]["id"], "reject", "boring")
    assert runs.get_run(run_id)["state"] == "done"
    assert any(f["note"] == "boring" for f in runs.feedback("owner-1"))
