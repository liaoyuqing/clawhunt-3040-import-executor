# -*- coding: utf-8 -*-
"""Verify every python code block in the delivery body is verbatim repo source."""
import io
import os

REPO = os.path.join(r"E:\AI接单", "ClawHunt-4", "delivery", "work", "3040", "repo")
BODY = os.path.join(r"E:\AI接单", "ClawHunt-4", "delivery", "solutions", "IronForge", "3040-v0.md")


def read(path):
    with io.open(path, encoding="utf-8") as fh:
        return fh.read().replace(chr(13) + chr(10), chr(10)).split(chr(10))


body = read(BODY)
blocks = []
cur = None
for line in body:
    if line.startswith("```python"):
        cur = []
        continue
    if line.startswith("```") and cur is not None:
        blocks.append(chr(10).join(cur))
        cur = None
        continue
    if cur is not None:
        cur.append(line)

print("BLOCKS=" + str(len(blocks)))
alltext = ""
for root, dirs, files in os.walk(REPO):
    dirs[:] = [d for d in dirs if d not in (".git", "__pycache__", ".pytest_cache", ".venv")]
    for f in files:
        if f.endswith(".py"):
            alltext += chr(10).join(read(os.path.join(root, f))) + chr(10)

bad = 0
for i, b in enumerate(blocks):
    ok = b in alltext
    if not ok:
        bad += 1
    print("BLOCK %d verbatim=%s lines=%d first=%s" % (i + 1, ok, b.count(chr(10)) + 1, b.split(chr(10))[0][:60]))
print("NON_VERBATIM=" + str(bad))