"""
agent_routes.py: the clip agent's API (studio page /studio/agent).

  GET    /api/agent/options               profiles, styles, music moods, whether e-mail is set up
  GET    /api/agent/runs                  the user's runs with their clips and the job's progress
  POST   /api/agent/runs                  {url, profile, count, min_len, max_len, style, rights: true} -> start
  DELETE /api/agent/runs/<id>             forget a run (the project and its files stay)
  POST   /api/agent/clips/<id>/revise     {note} -> what was understood; the clip renders again
  POST   /api/agent/clips/<id>/approve    {note?}
  POST   /api/agent/clips/<id>/reject     {note?}
  GET    /api/agent/music                 the music library (by mood) and where to find more
  POST   /api/agent/music                 multipart: file, mood -> added to assets/bgm/<mood>/
  POST   /api/agent/test-email            send a test of the review e-mail
"""

from __future__ import annotations

import os
import re

from flask import Blueprint, abort, jsonify, request

from common import allowed_url
from config import DESKTOP
from recaply.agent import notify, orchestrator, runs, style
from recaply.ingest.sources import MEDIA_EXTS, looks_like_url
from recaply.jobs import runner, store
from recaply.profiles import all_profiles
from recaply.render import bgm, fx

if DESKTOP:
    import desktop_auth as auth
else:
    import auth

bp = Blueprint("agent", __name__)
MUSIC_MAX = 40 * 1024 * 1024
MUSIC_NAME = re.compile(r"[^\w .()-]+")
# where to find music that's free to use in social videos (opened in the user's browser; they download by hand)
MUSIC_SOURCES = [
    {"label": "Pixabay: phonk", "mood": "phonk", "url": "https://pixabay.com/music/search/phonk/"},
    {"label": "Pixabay: gaming / hype", "mood": "hype", "url": "https://pixabay.com/music/search/gaming/"},
    {"label": "Pixabay: trap beats", "mood": "hype", "url": "https://pixabay.com/music/search/trap/"},
    {"label": "Pixabay: funny", "mood": "funny", "url": "https://pixabay.com/music/search/funny/"},
    {"label": "Pixabay: dramatic", "mood": "dramatic", "url": "https://pixabay.com/music/search/epic%20dramatic/"},
    {"label": "Pixabay: chill / lofi", "mood": "chill", "url": "https://pixabay.com/music/search/lofi/"},
    {"label": "YouTube Audio Library", "mood": "", "url": "https://www.youtube.com/audiolibrary"},
]


@bp.before_request
def _gate():
    if request.path == "/api/agent/music" and request.method == "POST":
        request.max_content_length = MUSIC_MAX
    if not auth.uid() and not DESKTOP:
        return jsonify(error="Log in to continue."), 401
    return None


def _err(msg: str, code: int = 400):
    return jsonify(error=msg), code


def _run(run_id) -> dict:
    try:
        r = runs.get_run(int(run_id))
    except (TypeError, ValueError):
        r = None
    if not r or not auth.can_access(r["owner"]):
        abort(404)
    return r


def _row(row_id) -> dict:
    try:
        row = runs.get_clip(int(row_id))
    except (TypeError, ValueError):
        row = None
    if not row:
        abort(404)
    _run(row["run_id"])
    return row


def _view(run: dict) -> dict:
    job = store.get(run["job_id"]) or {}
    result = job.get("result") or {}
    clips = {c["id"]: c for c in result.get("clips") or []}
    cuts = job.get("cuts") or {}
    out_clips = []
    for row in runs.clips(run["id"]):
        c = clips.get(row["clip_id"]) or {}
        cut = cuts.get(runner.short_key(row["clip_id"])) or {}
        out_clips.append({
            "id": row["id"], "clip_id": row["clip_id"], "state": row["state"], "attempt": row["attempt"],
            "title": row["title"] or c.get("title") or "", "reason": row["reason"], "score": row["score"],
            "hook": c.get("hook") or "", "description": c.get("description") or "", "hashtags": c.get("hashtags") or [],
            "file": row.get("file") or (cut.get("file") if cut.get("state") == "done" else None),
            "render": {"state": cut.get("state"), "stage": cut.get("stage"), "error": cut.get("error")},
            "duration": cut.get("duration"), "music": cut.get("music"), "lufs": cut.get("lufs"),
            "fx": len(cut.get("fx") or []), "checks": row.get("checks") or [], "note": row.get("note") or "",
            "options": style.options(run["style"], row.get("options")), "trim": row.get("trim"),
            "history": [h for h in row.get("history") or [] if h.get("note")],
        })
    src = result.get("source") or {}
    return {"id": run["id"], "url": run["url"], "job_id": run["job_id"], "state": run["state"], "style": run["style"],
            "settings": run["settings"], "error": run.get("error"), "notified": run.get("notified"),
            "created": run["created"], "title": src.get("title") or job.get("title") or run["url"],
            "job": {"state": job.get("state"), "stage": job.get("stage"), "progress": job.get("progress")},
            "clips": out_clips}


@bp.route("/api/agent/options")
def agent_options():
    profiles = [{"key": p.key, "label": p.label, "min": p.clip_min, "max": p.clip_max}
                for p in all_profiles() if not getattr(p, "hidden", False)]
    return jsonify(
        profiles=profiles, default_profile="gta6",
        styles=[{"key": k, "label": v["label"]} for k, v in style.STYLES.items()], default_style=style.DEFAULT,
        effects=[{"key": k, "label": v["label"]} for k, v in fx.STYLES.items()],
        moods=bgm.moods(), mood_names=list(bgm.MOODS), email={"configured": notify.configured(), "to": notify.recipient()})


@bp.route("/api/agent/runs")
def agent_runs():
    return jsonify(runs=[_view(r) for r in runs.runs(auth.uid())])


@bp.route("/api/agent/runs", methods=["POST"])
def agent_start():
    body = request.get_json(force=True, silent=True) or {}
    url = str(body.get("url") or "").strip().strip('"')
    if not body.get("rights"):
        return _err("Confirm that you own this video or have the creator's permission to clip it.")
    if not url:
        return _err("Paste a link to a video.")
    if looks_like_url(url):
        if not allowed_url(url):
            return _err("Only YouTube, Twitch and Kick links are supported.")
    elif not (DESKTOP and os.path.isfile(url) and url.lower().endswith(MEDIA_EXTS)):
        return _err("Paste a link, or the full path of a video file on this PC.")
    keys = {p.key for p in all_profiles()}
    profile = body.get("profile") if body.get("profile") in keys else "gta6"
    try:
        count = max(1, min(8, int(body.get("count", 3))))
        lo = max(5.0, min(120.0, float(body.get("min_len", 15))))
        hi = max(lo + 5, min(180.0, float(body.get("max_len", 40))))
    except (TypeError, ValueError):
        return _err("Clip count and lengths must be numbers.")
    st = body.get("style") if body.get("style") in style.STYLES else style.DEFAULT
    run_id = orchestrator.start(auth.uid(), url, profile, count, lo, hi, st, allow_local=bool(DESKTOP))
    orchestrator.start_loop()
    return jsonify(ok=True, run=_view(runs.get_run(run_id)))


@bp.route("/api/agent/runs/<int:run_id>", methods=["DELETE"])
def agent_delete(run_id):
    _run(run_id)
    runs.delete_run(run_id)
    return jsonify(ok=True)


@bp.route("/api/agent/clips/<int:row_id>/revise", methods=["POST"])
def agent_revise(row_id):
    row = _row(row_id)
    if row["state"] in ("queued", "rendering"):
        return _err("This clip is still rendering. Try again when it's done.", 409)
    note = " ".join(str((request.get_json(force=True, silent=True) or {}).get("note") or "").split())[:500]
    if not note:
        return _err("Write what to change, e.g. \"less zoom, no music, cut the first 2 seconds\".")
    out = orchestrator.revise_clip(row_id, note)
    if not out["understood"]:
        return _err("I couldn't turn that note into a change. Try e.g. \"less zoom\", \"no music\", "
                    "\"cut the first 3 seconds\", \"bigger captions\" or \"different song\".", 422)
    orchestrator.start_loop()
    return jsonify(ok=True, **out)


@bp.route("/api/agent/clips/<int:row_id>/<decision>", methods=["POST"])
def agent_decide(row_id, decision):
    if decision not in ("approve", "reject"):
        abort(404)
    row = _row(row_id)
    if row["state"] in ("queued", "rendering"):
        return _err("This clip is still rendering.", 409)
    if decision == "approve" and not row.get("file"):
        return _err("This clip has no finished video to approve.", 409)
    note = " ".join(str((request.get_json(force=True, silent=True) or {}).get("note") or "").split())[:500]
    orchestrator.decide(row_id, decision, note)
    return jsonify(ok=True)


@bp.route("/api/agent/music")
def agent_music():
    return jsonify(tracks=bgm.tracks(), moods=bgm.moods(), mood_names=list(bgm.MOODS), sources=MUSIC_SOURCES)


@bp.route("/api/agent/music", methods=["POST"])
def agent_music_add():
    f = request.files.get("file")
    mood = str(request.form.get("mood") or "hype").strip().lower()
    if mood not in bgm.MOODS:
        return _err("Pick a mood.")
    if not f or not f.filename:
        return _err("Choose a music file.")
    name = MUSIC_NAME.sub("", os.path.basename(f.filename)).strip()[:120]
    if not name.lower().endswith(bgm.EXTS):
        return _err("Music must be mp3, wav, m4a, ogg, flac or aac.")
    d = os.path.join(bgm.bgm_dir(), mood)
    os.makedirs(d, exist_ok=True)
    f.save(os.path.join(d, name))
    return jsonify(ok=True, tracks=bgm.tracks(), moods=bgm.moods())


@bp.route("/api/agent/test-email", methods=["POST"])
def agent_test_email():
    if not notify.configured():
        return _err("Set RECAPLY_SMTP_USER and RECAPLY_SMTP_PASSWORD (a Gmail app password) in .env, then restart.")
    fake = {"id": 0, "url": "test"}
    clips = [{"state": "review", "title": "Test clip", "clip_id": 1, "reason": "This is a test of the review e-mail.",
              "checks": []}]
    err = notify.clips_ready(fake, clips, "a test")
    return (_err(err, 502) if err else jsonify(ok=True, to=notify.recipient()))
