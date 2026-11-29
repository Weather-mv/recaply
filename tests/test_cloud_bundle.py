"""The online service's upload bundle and Docker image must contain every local module cloud.py imports."""

import ast
import importlib.util
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _bundle_files():
    spec = importlib.util.spec_from_file_location("make_bundle", os.path.join(ROOT, "deploy", "make_bundle.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return {f for f in mod.FILES if f.endswith(".py")}


def _needed():
    local = {f[:-3] for f in os.listdir(ROOT) if f.endswith(".py")}
    need, todo = set(), ["cloud"]
    while todo:
        name = todo.pop()
        if name in need:
            continue
        need.add(name)
        tree = ast.parse(open(os.path.join(ROOT, name + ".py"), encoding="utf-8").read())
        for n in ast.walk(tree):
            mods = [a.name for a in n.names] if isinstance(n, ast.Import) else \
                [n.module] if isinstance(n, ast.ImportFrom) and n.module and n.level == 0 else []
            todo += [m.split(".")[0] for m in mods if m.split(".")[0] in local]
    return {m + ".py" for m in need}


def test_bundle_has_every_module_cloud_needs():
    assert _needed() <= _bundle_files()


def test_dockerfile_copies_every_module_cloud_needs():
    copied = set()
    for line in open(os.path.join(ROOT, "Dockerfile"), encoding="utf-8"):
        if line.startswith("COPY "):
            copied |= set(re.findall(r"[\w.-]+\.py", line))
    assert _needed() <= copied
