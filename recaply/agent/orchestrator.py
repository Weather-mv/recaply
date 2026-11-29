"""
The clip agent's loop: a resumable state machine over the existing job queue.

    start(owner, url, ...)          creates the analysis job (GTA 6 / gaming / any profile) and the run
    tick()                          moves every active run one step; a background thread calls it every few seconds

    analyzing   wait for the analysis -> keep the best clips that fit the length range -> queue their shorts
    rendering   render a batch (one job task at a time), check each short, re-plan a failed one once,
                flag it after a second failure -> when nothing is left to render: review + e-mail
    review      the person approves, rejects or revises (a note -> new options / cut points -> rendering again)
    done        every clip approved or rejected

All state lives in the agent tables and the job store, so a restart carries on where it stopped. The
heavy work (cutting, transcribing, rendering) is the normal job queue's: the agent only decides.
"""

from __future__ import annotations

import os
import threading
import time

from recaply.agent import checks, notify, revise, runs, style
from recaply.jobs import runner, store
from recaply.log import get_logger

log = get_logger("agent")
TICK = 4.0
DEFAULTS = {"profile": "gta6", "count": 3, "min_len": 15.0, "max_len": 40.0, "min_score": 0.0}
BUSY = ("queued", "running")
SCORE_WINDOW = 25.0            # "the best": clips scoring within this many points of the top one


def _queue():
    from recaply.jobs.queue import get_queue
    return get_queue()


# ---------------------------------------------------------------- start
def start(owner, url: str, profile: str = "gta6", count: int = 3, min_len: float = 15.0, max_len: float = 40.0,
          style_key: str = style.DEFAULT, language: str | None = None, allow_local: bool = True) -> int:
    count = max(1, min(8, int(count)))
    min_len = max(5.0, float(min_len))
    max_len = max(min_len + 5, float(max_len))
    # the search looks at more candidates than it keeps, so "the best" has something to choose from
    opts = {"profile": profile, "count": max(10, count * 3), "min_len": min_len, "max_len": max_len,
            "language": language, "allow_local": allow_local}
    store.init()
    jid = store.create(url, opts, owner=owner, title="")
    settings_ = {"profile": profile, "count": count, "min_len": min_len, "max_len": max_len}
    run_id = runs.create_run(owner, url, jid, style_key if style_key in style.STYLES else style.DEFAULT, settings_)
    _queue().submit(jid, "analyze", 0)
    log.info("agent run started", run=run_id, job=jid, profile=profile)
    return run_id


# ---------------------------------------------------------------- picking
def pick_best(clips: list[dict], count: int, min_len: float, max_len: float, min_score: float = 0.0) -> list[dict]:
    """The best clips that fit the length range: ranked by score, kept while close to the top one."""
    fit = [c for c in clips if min_len - 1.0 <= float(c.get("duration") or (c["end"] - c["start"])) <= max_len + 1.0]
    fit.sort(key=lambda c: -float(c.get("score") or 0))
    if not fit:                                 # nothing in range: the closest ones still get a chance (re-plan trims)
        fit = sorted(clips, key=lambda c: -float(c.get("score") or 0))
    if not fit:
        return []
    top = float(fit[0].get("score") or 0)
    keep = [c for c in fit if float(c.get("score") or 0) >= max(min_score, top - SCORE_WINDOW)]
    return (keep or fit[:1])[:count]


# ---------------------------------------------------------------- rendering
def _clip_of(job: dict, clip_id: int) -> dict | None:
    return next((c for c in ((job.get("result") or {}).get("clips") or []) if c.get("id") == clip_id), None)


def _resolve_options(row: dict, run: dict) -> dict:
    """The row's render options, with "next track" turned into a real track name."""
    from recaply.render import bgm
    opts = style.options(run["style"], row.get("options") or {})
    if opts.pop("bgm_next", False):
        names = [t["name"] for t in bgm.tracks()]
        mood = opts.get("bgm", "").split(":", 1)[1] if str(opts.get("bgm", "")).startswith("mood:") else ""
        pool = [n for n in names if not mood or n.startswith(mood + "/")] or names
        used = next((str(h["music"]) for h in reversed(row.get("history") or []) if h.get("music")), "")
        if pool:
            i = (pool.index(used) + 1) % len(pool) if used in pool else (row["clip_id"] + 1) % len(pool)
            opts["bgm"] = pool[i]
    max_len = (run.get("settings") or {}).get("max_len")
    if max_len and not opts.get("max_len"):
        opts["max_len"] = float(max_len)
    return opts


def _submit(run: dict, job: dict, rows: list[dict]) -> None:
    """Queue one shorts task for these rows (same options, at most one with new cut points)."""
    from dataclasses import asdict

    from recaply.render.shorts import ShortOptions
    opts = asdict(ShortOptions.from_dict(_resolve_options(rows[0], run)))
    ids = [r["clip_id"] for r in rows]
    trim = None
    if len(rows) == 1 and rows[0].get("trim"):
        t = rows[0]["trim"]
        trim = {"id": rows[0]["clip_id"], "start": float(t["start"]), "end": float(t["end"])}
    for r in rows:
        store.set_cut(job["id"], runner.short_key(r["clip_id"]), {"state": "queued", "error": None})
        own = dict(r.get("options") or {})
        if own.pop("bgm_next", False):              # the chosen next track sticks for later re-renders
            own["bgm"] = opts["bgm"]
        runs.update_clip(r["id"], state="rendering", options=own)
    store.update(job["id"], task_args={"ids": ids, "options": opts, "watermark": False, "trim": trim})
    _queue().submit(job["id"], "shorts", 0)
    log.info("agent rendering", run=run["id"], clips=ids)


def _group(rows: list[dict], run: dict) -> list[dict]:
    """The next batch: rows sharing the first row's options; a row with new cut points goes alone."""
    first = rows[0]
    if first.get("trim"):
        return [first]
    key = repr(sorted(_resolve_options(first, run).items()))
    return [r for r in rows if not r.get("trim") and repr(sorted(_resolve_options(r, run).items())) == key]


def _replan(row: dict, run: dict, job: dict, results: list[dict]) -> dict:
    """Option / cut changes for the checks that failed (the one automatic retry)."""
    opts = dict(row.get("options") or {})
    trim = row.get("trim")
    s = run["settings"]
    clip = _clip_of(job, row["clip_id"]) or {}
    start = float((trim or {}).get("start", clip.get("start", 0)))
    end = float((trim or {}).get("end", clip.get("end", 0)))
    total = float(((job.get("result") or {}).get("source") or {}).get("duration") or end + 30)
    for fix in checks.fixes(results):
        if fix == "loudness":
            opts["loudness"] = True
        elif fix == "tighten":
            opts["tighten"] = True
        elif fix == "layout":
            opts["layout"] = "center" if opts.get("layout", "auto") in ("auto", "split") else "fit"
        elif fix == "shorter":
            opts["tighten"] = True
            trim = {"start": start, "end": start + min(end - start, s["max_len"] - 3)}
        elif fix == "longer":
            trim = {"start": max(0.0, start - 3), "end": min(total, max(end, start + s["min_len"] + 4))}
    return {"options": opts, "trim": trim}


def _evaluate(run: dict, job: dict, row: dict) -> None:
    info = (job.get("cuts") or {}).get(runner.short_key(row["clip_id"])) or {}
    st = info.get("state")
    if st in ("queued", "rendering", None):
        return
    s = run["settings"]
    history = list(row.get("history") or [])
    if st == "failed":
        results = [{"key": "render", "ok": False, "text": f"Render failed: {info.get('error') or 'unknown error'}",
                    "fix": "rerender"}]
    else:
        path = os.path.join(runner.job_dir(job["id"]), info.get("file") or "")
        want_caps = style.options(run["style"], row.get("options")).get("captions") != "none"
        try:
            results = checks.run(path, info, s["min_len"], s["max_len"], want_caps)
        except Exception as e:  # noqa: BLE001 — a broken check never blocks the review
            results = [{"key": "checks", "ok": True, "text": f"checks skipped: {str(e)[:120]}", "fix": ""}]
    history.append({"at": time.time(), "attempt": row["attempt"], "file": info.get("file"),
                    "music": info.get("music"), "checks": [c["key"] for c in results if not c["ok"]]})
    if checks.passed(results) and st == "done":
        runs.update_clip(row["id"], state="review", file=info.get("file"), checks=results, history=history)
        return
    if row["attempt"] == 0:
        plan = _replan(row, run, job, results)
        runs.update_clip(row["id"], state="queued", attempt=1, options=plan["options"], trim=plan["trim"],
                         checks=results, history=history)
        log.info("agent re-plan", run=run["id"], clip=row["clip_id"], fixes=checks.fixes(results))
        return
    runs.update_clip(row["id"], state="flagged", file=info.get("file") if st == "done" else row.get("file"),
                     checks=results, history=history)


def _step_analyzing(run: dict, job: dict) -> None:
    if job["state"] in BUSY:
        return
    result = job.get("result") or {}
    if job["state"] == "failed" or not result.get("clips"):
        runs.update_run(run["id"], state="failed", error=job.get("error") or "No clips were found in this video.")
        return
    s = run["settings"]
    best = pick_best(result["clips"], s["count"], s["min_len"], s["max_len"], s.get("min_score", 0.0))
    for c in best:
        runs.add_clip(run["id"], job["id"], c["id"], {}, str(c.get("reason") or ""), float(c.get("score") or 0),
                      str(c.get("title") or ""))
    runs.update_run(run["id"], state="rendering")


def _step_rendering(run: dict, job: dict) -> None:
    if job["state"] in BUSY:
        return
    rows = runs.clips(run["id"])
    for row in rows:
        if row["state"] == "rendering":
            _evaluate(run, job, row)
    rows = runs.clips(run["id"])
    waiting = [r for r in rows if r["state"] == "queued"]
    if waiting:
        _submit(run, store.get(job["id"]) or job, _group(waiting, run))
        return
    if any(r["state"] == "rendering" for r in rows):
        return
    runs.update_run(run["id"], state="review")
    if not run.get("notified"):
        title = ((job.get("result") or {}).get("source") or {}).get("title") or job.get("title") or ""
        err = notify.clips_ready(runs.get_run(run["id"]) or run, rows, title)
        runs.update_run(run["id"], notified=time.time(), error=err or None)


def tick() -> None:
    for run in runs.active_runs():
        try:
            job = store.get(run["job_id"])
            if job is None:
                runs.update_run(run["id"], state="failed", error="The project was deleted.")
            elif run["state"] == "analyzing":
                _step_analyzing(run, job)
            elif run["state"] == "rendering":
                _step_rendering(run, job)
        except Exception as e:  # noqa: BLE001 — one broken run never stops the others
            log.error("agent step failed", run=run["id"], error=str(e)[:300])


# ---------------------------------------------------------------- review actions
def _first_sentence_end(job: dict, clip: dict, start: float, end: float) -> float:
    from recaply.engine import clip_words
    words = clip_words(job.get("result") or {}, {**clip, "start": start, "end": end})
    for w in words:
        if float(w["e"]) > 8:
            break
        if str(w.get("w", "")).rstrip().endswith((".", "?", "!")):
            return float(w["e"]) + 0.05
    return 0.0


def revise_clip(row_id: int, note: str) -> dict:
    """Apply a review note to one clip and queue its re-render. Returns {"summary", "options", "trim"}."""
    row = runs.get_clip(row_id)
    if row is None:
        raise KeyError(row_id)
    run = runs.get_run(row["run_id"])
    job = store.get(row["job_id"]) or {}
    current = style.options(run["style"], row.get("options"))
    change = revise.interpret(note, current)
    opts = {**(row.get("options") or {}), **change["options"]}
    trim = row.get("trim")
    t = change["trim"]
    if t:
        clip = _clip_of(job, row["clip_id"]) or {}
        start = float((trim or {}).get("start", clip.get("start", 0)))
        end = float((trim or {}).get("end", clip.get("end", 0)))
        total = float(((job.get("result") or {}).get("source") or {}).get("duration") or end + 30)
        if t.get("first_sentence"):
            cut = _first_sentence_end(job, clip, start, end)
            if cut:
                start += cut
            else:
                change["summary"].append("no sentence end found in the first 8 s, so the start stayed")
        start = max(0.0, start + float(t.get("start", 0)))
        end = min(total, end + float(t.get("end", 0)))
        if end - start >= 3:
            trim = {"start": round(start, 2), "end": round(end, 2)}
    if not change["options"] and not t:
        return {"summary": [], "options": {}, "trim": trim, "understood": False}
    history = list(row.get("history") or []) + [{"at": time.time(), "note": note, "summary": change["summary"]}]
    runs.update_clip(row_id, state="queued", attempt=0, options=opts, trim=trim, note=note, history=history)
    runs.update_run(run["id"], state="rendering", notified=run.get("notified"))
    return {"summary": change["summary"], "options": change["options"], "trim": trim, "understood": True}


def decide(row_id: int, decision: str, note: str = "") -> None:
    row = runs.get_clip(row_id)
    if row is None:
        raise KeyError(row_id)
    runs.update_clip(row_id, state="approved" if decision == "approve" else "rejected", note=note or row.get("note") or "")
    rows = runs.clips(row["run_id"])
    if all(r["state"] in ("approved", "rejected") for r in rows):
        runs.update_run(row["run_id"], state="done")


# ---------------------------------------------------------------- the thread
_thread: threading.Thread | None = None
_stop = threading.Event()


def start_loop() -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()

    def loop():
        while not _stop.wait(TICK):
            tick()

    _thread = threading.Thread(target=loop, name="clip-agent", daemon=True)
    _thread.start()


def stop_loop() -> None:
    _stop.set()
