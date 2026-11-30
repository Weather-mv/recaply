"""
The agent's tables, in the jobs database.

agent_runs   one per link: owner, the job it drives, its state, the style and the clip settings
agent_clips  one per short the agent made for review: which clip of the job, its checks, its review state

Run states:   analyzing -> rendering -> review -> done        (or failed)
Clip states:  rendering -> review | flagged -> approved | rejected   (revising -> rendering again)
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time

from recaply.jobs import store

_lock = threading.Lock()
_ready: set = set()
SCHEMA = """
create table if not exists agent_runs (
    id integer primary key autoincrement,
    owner text,
    url text not null,
    job_id text not null,
    state text not null default 'analyzing',
    style text not null default 'viral',
    settings text not null default '{}',
    error text,
    notified real,
    created real not null,
    updated real not null
);
create index if not exists agent_runs_owner on agent_runs(owner, created);
create table if not exists agent_clips (
    id integer primary key autoincrement,
    run_id integer not null,
    job_id text not null,
    clip_id integer not null,
    state text not null default 'rendering',
    attempt integer not null default 0,
    options text not null default '{}',
    trim text,
    reason text not null default '',
    score real not null default 0,
    title text not null default '',
    file text,
    checks text not null default '[]',
    note text not null default '',
    history text not null default '[]',
    created real not null,
    updated real not null
);
create unique index if not exists agent_clips_one on agent_clips(run_id, clip_id);
"""
JSON_COLS = ("settings", "options", "trim", "checks", "history")
RUN_ACTIVE = ("analyzing", "rendering")


def _con() -> sqlite3.Connection:
    from recaply.settings import settings
    con = store._db()
    if settings.jobs_db not in _ready:
        store.init()
        con.executescript(SCHEMA)
        _ready.add(settings.jobs_db)
    return con


def _row(r) -> dict | None:
    if r is None:
        return None
    d = dict(r)
    if isinstance(d.get("owner"), str) and d["owner"].isdigit():     # the column is text; user ids are numbers
        d["owner"] = int(d["owner"])
    for k in JSON_COLS:
        if k in d and isinstance(d[k], str):
            try:
                d[k] = json.loads(d[k])
            except ValueError:
                d[k] = None
    return d


def _enc(fields: dict) -> dict:
    return {k: json.dumps(v) if k in JSON_COLS and v is not None else v for k, v in fields.items()}


# ---------------------------------------------------------------- runs
def create_run(owner, url: str, job_id: str, style: str, settings_: dict) -> int:
    now = time.time()
    with _lock:
        con = _con()
        try:
            with con:
                cur = con.execute("insert into agent_runs (owner, url, job_id, style, settings, created, updated)"
                                  " values (?,?,?,?,?,?,?)", (owner, url, job_id, style, json.dumps(settings_), now, now))
            return int(cur.lastrowid)
        finally:
            con.close()


def get_run(run_id: int) -> dict | None:
    con = _con()
    try:
        return _row(con.execute("select * from agent_runs where id=?", (int(run_id),)).fetchone())
    finally:
        con.close()


def runs(owner=None, everyone: bool = False, limit: int = 50) -> list[dict]:
    con = _con()
    try:
        if everyone:
            rows = con.execute("select * from agent_runs order by created desc limit ?", (limit,)).fetchall()
        else:
            rows = con.execute("select * from agent_runs where owner is ? order by created desc limit ?",
                               (owner, limit)).fetchall()
        return [_row(r) for r in rows]
    finally:
        con.close()


def active_runs() -> list[dict]:
    con = _con()
    try:
        q = f"select * from agent_runs where state in ({','.join('?' * len(RUN_ACTIVE))}) order by created"
        return [_row(r) for r in con.execute(q, RUN_ACTIVE).fetchall()]
    finally:
        con.close()


def update_run(run_id: int, **fields) -> None:
    fields = _enc({**fields, "updated": time.time()})
    cols = ", ".join(f"{k}=?" for k in fields)
    with _lock:
        con = _con()
        try:
            with con:
                con.execute(f"update agent_runs set {cols} where id=?", (*fields.values(), int(run_id)))
        finally:
            con.close()


def delete_run(run_id: int) -> None:
    with _lock:
        con = _con()
        try:
            with con:
                con.execute("delete from agent_clips where run_id=?", (int(run_id),))
                con.execute("delete from agent_runs where id=?", (int(run_id),))
        finally:
            con.close()


# ---------------------------------------------------------------- clips
def add_clip(run_id: int, job_id: str, clip_id: int, options: dict, reason: str, score: float, title: str) -> int:
    now = time.time()
    with _lock:
        con = _con()
        try:
            with con:
                cur = con.execute(
                    "insert or ignore into agent_clips (run_id, job_id, clip_id, state, options, reason, score, title,"
                    " created, updated) values (?,?,?,'queued',?,?,?,?,?,?)",
                    (int(run_id), job_id, int(clip_id), json.dumps(options), reason, float(score or 0), title, now, now))
            return int(cur.lastrowid or 0)
        finally:
            con.close()


def get_clip(clip_row_id: int) -> dict | None:
    con = _con()
    try:
        return _row(con.execute("select * from agent_clips where id=?", (int(clip_row_id),)).fetchone())
    finally:
        con.close()


def clips(run_id: int) -> list[dict]:
    con = _con()
    try:
        return [_row(r) for r in con.execute("select * from agent_clips where run_id=? order by score desc, id",
                                             (int(run_id),)).fetchall()]
    finally:
        con.close()


def update_clip(clip_row_id: int, **fields) -> None:
    fields = _enc({**fields, "updated": time.time()})
    cols = ", ".join(f"{k}=?" for k in fields)
    with _lock:
        con = _con()
        try:
            with con:
                con.execute(f"update agent_clips set {cols} where id=?", (*fields.values(), int(clip_row_id)))
        finally:
            con.close()


def feedback(owner, limit: int = 12) -> list[dict]:
    """The owner's latest review notes and rejections: the agent reads them before it picks (your taste)."""
    con = _con()
    try:
        rows = con.execute(
            "select c.state, c.title, c.reason, c.note from agent_clips c join agent_runs r on r.id = c.run_id"
            " where r.owner is ? and (c.note != '' or c.state in ('rejected', 'approved'))"
            " order by c.updated desc limit ?", (owner, limit)).fetchall()
        return [dict(r) for r in rows]
    finally:
        con.close()
