"""
script_routes.py: Scripts, the script and storyboard writer for every platform (studio page /scripts).

  GET    /api/scripts/options              platforms (grouped), hook formulas, tones, voice fields, which AI answers
  GET    /api/scripts/sources              the user's projects and their clips (to write from their transcript)
  GET    /api/scripts/voice                the user's voice profile
  PUT    /api/scripts/voice                save it
  POST   /api/scripts/score-hook           {text} -> the hook's score, its five checks and its formula
  GET    /api/scripts                      the user's scripts (summaries)
  POST   /api/scripts                      {idea, platform, length, tone, extra, source: {job_id, clip_id?}} -> a new script
  GET    /api/scripts/<id>                 one script
  PUT    /api/scripts/<id>                 save edits (title, hooks, beats, caption, hashtags, length...) -> checked again
  POST   /api/scripts/<id>/hook            {index} -> open with that hook
  POST   /api/scripts/<id>/improve         {note?} -> the AI rewrites it, fixing its flags (and the note)
  POST   /api/scripts/<id>/adapt           {platform} -> a new script: the same idea for another platform
  GET    /api/scripts/<id>/export.md       the script and storyboard as Markdown
  DELETE /api/scripts/<id>
"""

from __future__ import annotations

import re

from flask import Blueprint, Response, abort, jsonify, request

import clip_routes
from config import DESKTOP
from recaply.jobs import store as jobs
from recaply.script import platforms, writer
from recaply.script import store as sstore

if DESKTOP:
    import desktop_auth as auth
else:
    import auth

bp = Blueprint("scripts", __name__)
EDITABLE = ("title", "idea", "hooks", "beats", "caption", "hashtags", "thumbnail", "music", "questions", "length", "tone")
BEAT_KEYS = ("label", "spoken", "on_screen", "visual", "shot", "camera", "broll", "sfx", "music")


@bp.before_request
def _gate():
    if not auth.uid() and not DESKTOP:
        return jsonify(error="Log in to continue."), 401
    return None


def _err(msg: str, code: int = 400):
    return jsonify(error=msg), code


def _script(sid) -> dict:
    try:
        s = sstore.get(int(sid))
    except (TypeError, ValueError):
        s = None
    if not s or not auth.can_access(s["owner"]):
        abort(404)
    return s


def _voice() -> dict:
    return sstore.get_voice(auth.uid())


def _ai() -> str | None:
    from recaply.providers.llm import llm_chain
    chain = llm_chain()
    return chain.provider if chain else None


def _source(src) -> tuple[str, dict]:
    """(source text for the writer, a small description of it) from {job_id, clip_id?}."""
    if not isinstance(src, dict) or not src.get("job_id"):
        return "", {}
    job = clip_routes._owned(str(src["job_id"]))
    result = job.get("result") or {}
    clips = result.get("clips") or []
    title = (result.get("source") or {}).get("title") or job.get("title") or ""
    if src.get("clip_id") not in (None, ""):
        c = next((c for c in clips if str(c.get("id")) == str(src["clip_id"])), None)
        if c is None:
            abort(404)
        text = (f"From the video \"{title}\", a clip at {c.get('time') or ''}.\nTitle: {c.get('title') or ''}\n"
                f"Hook: {c.get('hook') or ''}\nWhat happens: {c.get('description') or c.get('reason') or ''}\n"
                f"Transcript: {c.get('transcript') or ''}")
        return text, {"job_id": job["id"], "clip_id": c.get("id"), "label": c.get("title") or f"Clip {c.get('id')}",
                      "project": title, "start": c.get("start"), "end": c.get("end")}
    parts = [f"Video: \"{title}\""]
    if result.get("summary"):
        parts.append(f"Summary: {result['summary'] if isinstance(result['summary'], str) else ''}")
    for c in sorted(clips, key=lambda c: c.get("rank") or 999)[:8]:
        parts.append(f"- Moment at {c.get('time') or ''}: {c.get('title') or ''}. {c.get('hook') or ''} "
                     f"Transcript: {(c.get('transcript') or '')[:700]}")
    return "\n".join(parts), {"job_id": job["id"], "label": title, "project": title}


@bp.route("/api/scripts/options")
def scripts_options():
    return jsonify(
        platforms=[p.public() for p in platforms.PLATFORMS.values()],
        groups=[{"label": g, "platforms": list(keys)} for g, keys in platforms.GROUPS],
        formulas=writer.formulas(), tones=list(writer.TONES), shots=list(writer.SHOTS),
        voice_fields=[{"key": k, "label": v} for k, v in writer.VOICE_FIELDS.items()], ai=_ai())


@bp.route("/api/scripts/sources")
def scripts_sources():
    out = []
    for j in jobs.list_light(auth.uid(), limit=40):
        r = j.get("result") or {}
        clips = r.get("clips") or []
        if not clips:
            continue
        out.append({"job_id": j["id"], "title": (r.get("source") or {}).get("title") or j.get("title") or j["id"],
                    "created": j.get("created"),
                    "clips": [{"id": c.get("id"), "title": c.get("title") or f"Clip {c.get('id')}", "time": c.get("time") or "",
                               "hook": c.get("hook") or ""} for c in sorted(clips, key=lambda c: c.get("rank") or 999)[:30]]})
    return jsonify(sources=out)


@bp.route("/api/scripts/voice")
def scripts_voice():
    return jsonify(voice=_voice())


@bp.route("/api/scripts/voice", methods=["PUT"])
def scripts_voice_save():
    body = request.get_json(force=True, silent=True) or {}
    data = {k: str(body.get(k) or "").strip()[:4000] for k in writer.VOICE_FIELDS if str(body.get(k) or "").strip()}
    sstore.set_voice(auth.uid(), data)
    return jsonify(voice=data)


@bp.route("/api/scripts/score-hook", methods=["POST"])
def scripts_score_hook():
    text = " ".join(str((request.get_json(force=True, silent=True) or {}).get("text") or "").split())[:400]
    if not text:
        return _err("Write a hook first.")
    f = writer.classify(text)
    return jsonify(**writer.score_hook(text), formula=f["id"] if f else None, formula_name=f["name"] if f else "")


@bp.route("/api/scripts")
def scripts_list():
    rows = sstore.list_scripts(auth.uid())
    return jsonify(scripts=[{"id": s["id"], "updated": s["updated"], "created": s["created"], **writer.summary(s),
                             "source": s.get("source") or None} for s in rows])


@bp.route("/api/scripts", methods=["POST"])
def scripts_create():
    body = request.get_json(force=True, silent=True) or {}
    idea = str(body.get("idea") or "").strip()
    p = platforms.get(str(body.get("platform") or ""))
    if p is None:
        return _err("Pick a platform.")
    text, src = _source(body.get("source"))
    if not idea and not text:
        return _err("Write the idea, or pick a project or clip to write from.")
    s, by = writer.generate(idea or f"A {p.label} from this: {src.get('label', '')}", p.key, body.get("length"),
                            str(body.get("tone") or "punchy"), _voice(), text, str(body.get("extra") or ""))
    if src:
        s["source"] = src
    sid = sstore.create(auth.uid(), s)
    return jsonify(script=sstore.get(sid), by=by)


@bp.route("/api/scripts/<int:sid>")
def scripts_get(sid):
    return jsonify(script=_script(sid))


def _clean_beat(b) -> dict | None:
    if not isinstance(b, dict):
        return None
    out = {k: str(b.get(k) or "")[:6000] for k in BEAT_KEYS}
    out["label"] = " ".join(out["label"].split()).upper()[:24] or "BEAT"
    return out


@bp.route("/api/scripts/<int:sid>", methods=["PUT"])
def scripts_save(sid):
    s = _script(sid)
    body = request.get_json(force=True, silent=True) or {}
    for k in EDITABLE:
        if k not in body:
            continue
        v = body[k]
        if k == "beats":
            s["beats"] = [b for b in (_clean_beat(x) for x in (v or [])[:120]) if b]
        elif k == "hooks":
            s["hooks"] = [{"formula": h.get("formula"), "spoken": str(h.get("spoken") or "")[:400],
                           "on_screen": str(h.get("on_screen") or "")[:120]} for h in (v or [])[:8] if isinstance(h, dict)]
        elif k == "hashtags":
            s["hashtags"] = writer._tags(v)
        elif k == "questions":
            s["questions"] = [str(q)[:300] for q in (v or [])[:12]]
        elif k == "length":
            s["length"] = platforms.clamp_length(platforms.get(s["platform"]), v)
        else:
            s[k] = str(v or "")[:20000]
    if "hook" in body:
        try:
            s["hook"] = max(0, min(len(s.get("hooks") or []) - 1, int(body["hook"])))
        except (TypeError, ValueError):
            pass
    writer.finish(s, _voice())
    sstore.save(sid, s)
    return jsonify(script=sstore.get(sid))


@bp.route("/api/scripts/<int:sid>/hook", methods=["POST"])
def scripts_hook(sid):
    s = _script(sid)
    try:
        i = int((request.get_json(force=True, silent=True) or {}).get("index"))
    except (TypeError, ValueError):
        return _err("Pick a hook.")
    if not 0 <= i < len(s.get("hooks") or []):
        return _err("Pick a hook.")
    writer.choose_hook(s, i)
    writer.finish(s, _voice())
    sstore.save(sid, s)
    return jsonify(script=sstore.get(sid))


@bp.route("/api/scripts/<int:sid>/improve", methods=["POST"])
def scripts_improve(sid):
    s = _script(sid)
    note = str((request.get_json(force=True, silent=True) or {}).get("note") or "")
    out = writer.improve(s, _voice(), writer.serious(s), note)
    if out is None:
        return _err("No AI is set up, or it didn't answer. Add a free Groq or Gemini key in Settings, or start Ollama.", 503)
    better, by = out
    sstore.save(sid, better)
    return jsonify(script=sstore.get(sid), by=by)


@bp.route("/api/scripts/<int:sid>/adapt", methods=["POST"])
def scripts_adapt(sid):
    s = _script(sid)
    target = str((request.get_json(force=True, silent=True) or {}).get("platform") or "")
    if platforms.get(target) is None:
        return _err("Pick a platform.")
    out, by = writer.adapt(s, target, _voice())
    if s.get("source"):
        out["source"] = s["source"]
    nid = sstore.create(auth.uid(), out)
    return jsonify(script=sstore.get(nid), by=by)


@bp.route("/api/scripts/<int:sid>/export.md")
def scripts_export(sid):
    s = _script(sid)
    name = re.sub(r"[^\w -]+", "", s.get("title") or "script").strip()[:60] or "script"
    return Response(writer.to_markdown(s), mimetype="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}.md"'})


@bp.route("/api/scripts/<int:sid>", methods=["DELETE"])
def scripts_delete(sid):
    _script(sid)
    sstore.delete(sid)
    return jsonify(ok=True)
