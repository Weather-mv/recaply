"""
Scripts and voice profiles, in the jobs database.

scripts        one per script: owner, platform, title and the whole script as JSON
script_voice   one per owner: the voice profile every script is written in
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
create table if not exists scripts (
    id integer primary key autoincrement,
    owner,
    platform text not null,
    title text not null default '',
    data text not null default '{}',
    created real not null,
    updated real not null
);
create index if not exists scripts_owner on scripts(owner, updated);
create table if not exists script_voice (
    owner primary key,
    data text not null default '{}',
    updated real not null
);
"""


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
    try:
        data = json.loads(d.pop("data") or "{}")
    except ValueError:
        data = {}
    return {**data, "id": d["id"], "owner": d["owner"], "platform": d["platform"], "title": d["title"] or data.get("title", ""),
            "created": d["created"], "updated": d["updated"]}


def _data(script: dict) -> str:
    return json.dumps({k: v for k, v in script.items() if k not in ("id", "owner", "created", "updated")},
                      ensure_ascii=False)


def create(owner, script: dict) -> int:
    now = time.time()
    with _lock:
        con = _con()
        try:
            with con:
                cur = con.execute("insert into scripts (owner, platform, title, data, created, updated) values (?,?,?,?,?,?)",
                                  (owner, script.get("platform") or "", script.get("title") or "", _data(script), now, now))
            return int(cur.lastrowid)
        finally:
            con.close()


def get(script_id: int) -> dict | None:
    con = _con()
    try:
        return _row(con.execute("select * from scripts where id=?", (int(script_id),)).fetchone())
    finally:
        con.close()


def save(script_id: int, script: dict) -> None:
    with _lock:
        con = _con()
        try:
            with con:
                con.execute("update scripts set platform=?, title=?, data=?, updated=? where id=?",
                            (script.get("platform") or "", script.get("title") or "", _data(script), time.time(), int(script_id)))
        finally:
            con.close()


def delete(script_id: int) -> None:
    with _lock:
        con = _con()
        try:
            with con:
                con.execute("delete from scripts where id=?", (int(script_id),))
        finally:
            con.close()


def list_scripts(owner=None, everyone: bool = False, limit: int = 200) -> list[dict]:
    con = _con()
    try:
        if everyone:
            rows = con.execute("select * from scripts order by updated desc limit ?", (limit,)).fetchall()
        else:
            rows = con.execute("select * from scripts where owner is ? order by updated desc limit ?", (owner, limit)).fetchall()
        return [_row(r) for r in rows]
    finally:
        con.close()


def get_voice(owner) -> dict:
    con = _con()
    try:
        r = con.execute("select data from script_voice where owner is ?", (owner,)).fetchone()
        return json.loads(r["data"]) if r else {}
    except ValueError:
        return {}
    finally:
        con.close()


def set_voice(owner, data: dict) -> None:
    with _lock:
        con = _con()
        try:
            with con:
                con.execute("delete from script_voice where owner is ?", (owner,))
                con.execute("insert into script_voice (owner, data, updated) values (?,?,?)",
                            (owner, json.dumps(data, ensure_ascii=False), time.time()))
        finally:
            con.close()
