"""
The clip agent: a link in, reviewed viral-style shorts out.

    runs.py          the agent's own tables (runs and their clips), next to the jobs
    style.py         the render options measured from the reference reels ("viral" preset)
    checks.py        automatic checks on every rendered short before you see it
    revise.py        a review note ("less zoom, no music") -> changed options / new cut points
    notify.py        "your clips are ready" by e-mail (Gmail SMTP with an app password)
    orchestrator.py  the resumable state machine that drives a run through the existing job queue
"""
