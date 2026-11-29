"""
"Your clips are ready for review" by e-mail.

Gmail: turn on 2-Step Verification for the sending account, create an app password at
https://myaccount.google.com/apppasswords, then set in .env:

    RECAPLY_SMTP_USER=you@gmail.com
    RECAPLY_SMTP_PASSWORD=the 16-letter app password
    RECAPLY_NOTIFY_EMAIL=where to send it (default: RECAPLY_SMTP_USER)
    RECAPLY_SMTP_HOST / RECAPLY_SMTP_PORT (default smtp.gmail.com / 465) for any other provider
"""

from __future__ import annotations

import html
import os
import smtplib
import ssl
from email.message import EmailMessage

from recaply.log import get_logger

log = get_logger("agent.notify")


def configured() -> bool:
    return bool(os.environ.get("RECAPLY_SMTP_USER") and os.environ.get("RECAPLY_SMTP_PASSWORD"))


def recipient() -> str:
    return (os.environ.get("RECAPLY_NOTIFY_EMAIL") or os.environ.get("RECAPLY_SMTP_USER") or "").strip()


def review_link(run_id: int) -> str:
    base = (os.environ.get("RECAPLY_PUBLIC_URL") or "http://127.0.0.1:5000").rstrip("/")
    return f"{base}/studio/agent?run={run_id}"


def build(run: dict, clips: list[dict], source_title: str = "") -> EmailMessage:
    ready = [c for c in clips if c["state"] == "review"]
    flagged = [c for c in clips if c["state"] == "flagged"]
    name = source_title or run["url"]
    msg = EmailMessage()
    msg["Subject"] = f"Clipforge: {len(ready) + len(flagged)} clips ready to review ({name[:60]})"
    msg["From"] = os.environ.get("RECAPLY_SMTP_USER", "")
    msg["To"] = recipient()
    link = review_link(run["id"])
    lines = [f"The clip agent finished {name}.", "", f"Review them here: {link}", ""]
    for c in ready + flagged:
        flag = "  [needs a look: " + "; ".join(x["text"] for x in c.get("checks") or [] if not x["ok"]) + "]" \
            if c["state"] == "flagged" else ""
        lines.append(f"- {c['title'] or 'Clip ' + str(c['clip_id'])}{flag}")
        if c.get("reason"):
            lines.append(f"  why: {c['reason']}")
    lines += ["", "Nothing is posted until you approve it."]
    msg.set_content("\n".join(lines))
    items = "".join(
        f"<li style='margin:0 0 10px'><b>{html.escape(c['title'] or 'Clip ' + str(c['clip_id']))}</b>"
        + (" <span style='color:#c2410c'>needs a look</span>" if c["state"] == "flagged" else "")
        + (f"<br><span style='color:#555'>{html.escape(c['reason'])}</span>" if c.get("reason") else "") + "</li>"
        for c in ready + flagged)
    msg.add_alternative(
        f"<div style='font-family:Arial,sans-serif;font-size:15px;color:#111'>"
        f"<p>The clip agent finished <b>{html.escape(name)}</b>.</p><ul style='padding-left:18px'>{items}</ul>"
        f"<p><a href='{html.escape(link)}' style='background:#0865ff;color:#fff;padding:10px 16px;border-radius:8px;"
        f"text-decoration:none;display:inline-block'>Review the clips</a></p>"
        f"<p style='color:#666;font-size:13px'>Nothing is posted until you approve it.</p></div>", subtype="html")
    return msg


def send(msg: EmailMessage) -> None:
    host = os.environ.get("RECAPLY_SMTP_HOST", "smtp.gmail.com")
    port = int(os.environ.get("RECAPLY_SMTP_PORT", "465"))
    user, pw = os.environ["RECAPLY_SMTP_USER"], os.environ["RECAPLY_SMTP_PASSWORD"]
    ctx = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(host, port, context=ctx, timeout=30) as s:
            s.login(user, pw)
            s.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=30) as s:
            s.starttls(context=ctx)
            s.login(user, pw)
            s.send_message(msg)


def clips_ready(run: dict, clips: list[dict], source_title: str = "") -> str:
    """Send the review e-mail. Returns "" when sent, else why not (never raises)."""
    if not configured():
        return "e-mail not set up (RECAPLY_SMTP_USER / RECAPLY_SMTP_PASSWORD)"
    if not recipient():
        return "no recipient"
    try:
        send(build(run, clips, source_title))
        return ""
    except Exception as e:  # noqa: BLE001
        log.warning("review e-mail failed", error=str(e)[:200])
        return f"e-mail failed: {str(e)[:160]}"
