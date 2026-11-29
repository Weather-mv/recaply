"""
Vendored from https://github.com/Jakeschincariol/instagram-agent-skill (MIT, see LICENSE in this folder).

  hookscore.py  five local checks that score a hook (length, specificity, stakes, front-loading, address)
  beats.py      a spoken script -> a timed beat sheet with flags (hook past 3 s, long beats, no loop)
  humanize.py   strips invisible characters, em dashes and stock "AI" vocabulary (slop.json)
  detect.py     five checks for how machine-written a draft reads
  hooks.json    26 hook formulas with templates, examples, on-screen versions and traps

The files are kept as they were published so they can be updated from upstream; Clipforge's own code
in recaply/script wraps them for every platform, not only Instagram.
"""
