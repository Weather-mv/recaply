"""
dev_routes.py: developer mode. Admins (developer accounts) manage every user here; anyone else gets a 404.

  GET  /dev                              users (search, filter), totals and the action log
  POST /dev/users/<id>/access            access = '' | full | blocked
  POST /dev/users/<id>/plan              plan = free | starter | pro, days = '' (until changed) | N
  POST /dev/users/<id>/trial             days -> trial extended, trial clips reset
  POST /dev/users/<id>/cancel            when = now | period_end -> the subscription is cancelled (Stripe too)
  POST /dev/users/<id>/signout           ends every session and Windows app sign-in
  POST /dev/users/<id>/developer         on = 1 | 0
  POST /dev/users/<id>/note              a private note about the user
  POST /dev/users/<id>/password          resets to a fresh random password, shown once
  POST /dev/users/<id>/delete            confirm = the user's email -> account deleted

It runs where the accounts are: the online service (cloud.py) and the self-hosted web server. In the
Windows app, /dev opens this page on the website, signed in (desktop_auth.py).
"""

from __future__ import annotations

import time

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

import accounts
import auth

bp = Blueprint("dev", __name__)
ACTIONS = ("access", "plan", "trial", "cancel", "signout", "developer", "note", "password", "delete")


def _admin() -> dict:
    u = auth.current_user()
    if not u or not u["is_admin"]:
        abort(404)
    return u


def _date(ts) -> str:
    return time.strftime("%d %b %Y", time.localtime(ts)) if ts else "–"


def _ago(ts) -> str:
    if not ts:
        return "never"
    s = time.time() - ts
    for unit, n in (("d", 86400), ("h", 3600), ("m", 60)):
        if s >= n:
            return f"{int(s // n)}{unit} ago"
    return "just now"


@bp.route("/dev")
def dev_home():
    _admin()
    q = (request.args.get("q") or "").strip()[:100]
    flt = request.args.get("f") if request.args.get("f") in ("paid", "trial", "full", "blocked", "admin") else ""
    return render_template("developer.html", users=accounts.list_users(q, flt), stats=accounts.stats(),
                           log=accounts.admin_log(), q=q, f=flt, access_names=accounts.ACCESS,
                           date=_date, ago=_ago, now=time.time(), stripe_on=accounts.billing_mode() == "stripe")


@bp.route("/dev/users/<int:uid>/<action>", methods=["POST"])
def dev_action(uid, action):
    admin = _admin()
    if action not in ACTIONS:
        abort(404)
    target = accounts.get(uid)
    if not target:
        abort(404)
    f = request.form
    who = target["email"]
    try:
        if action == "access":
            accounts.set_access(admin, uid, f.get("access", ""))
            msg = f"{who}: {accounts.ACCESS[f.get('access', '')].lower()}."
        elif action == "plan":
            days = f.get("days") or None
            accounts.give_plan(admin, uid, f.get("plan", ""), int(days) if days else None)
            msg = f"{who} is on {accounts.PLANS[f.get('plan')]['name']}" + (f" for {days} days." if days else ".")
        elif action == "trial":
            accounts.extend_trial(admin, uid, int(f.get("days") or 7))
            msg = f"{who}'s trial is longer and its clips are reset."
        elif action == "cancel":
            now = f.get("when") != "period_end"
            accounts.cancel_subscription(admin, uid, now=now)
            msg = f"{who}'s subscription is cancelled" + (" now." if now else " at the end of the paid period.")
        elif action == "signout":
            accounts.sign_out_everywhere(uid)
            accounts.log_action(admin, target, "signed out", "every session and PC")
            msg = f"{who} is signed out everywhere."
        elif action == "developer":
            on = f.get("on") == "1"
            accounts.set_admin(admin, uid, on)
            msg = f"{who} {'is now a developer' if on else 'is no longer a developer'}."
        elif action == "note":
            accounts.set_dev_note(admin, uid, f.get("note", ""))
            msg = "Note saved."
        elif action == "password":
            new_password = accounts.admin_reset_password(admin, uid)
            msg = f"{who}'s password is now: {new_password} — copy it now, it won't be shown again."
        else:  # delete
            if (f.get("confirm") or "").strip().lower() != who.lower():
                raise ValueError("Type the user's email exactly to delete the account.")
            accounts.admin_delete_user(admin, uid)
            msg = f"{who} was deleted."
    except (ValueError, KeyError) as e:
        flash(str(e) if isinstance(e, ValueError) else "That didn't work.", "error")
    except RuntimeError as e:                     # Stripe refused
        flash(f"Stripe: {e}", "error")
    else:
        flash(msg, "ok")
    back = auth.safe_next(f.get("back")) or url_for("dev.dev_home")
    return redirect(back)
