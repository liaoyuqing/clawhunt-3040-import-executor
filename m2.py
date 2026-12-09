import io, os
REPO = os.path.join(r"E:\AI接单", "ClawHunt-4", "delivery", "work", "3040", "repo")
def read(rel):
    p = os.path.join(REPO, rel.replace("/", os.sep))
    with io.open(p, encoding="utf-8") as fh:
        return fh.read().replace(chr(13)+chr(10), chr(10)).split(chr(10))
def span(rel, a, b):
    return chr(10).join(read(rel)[a-1:b])
print("=== lock.py 15-52 ===")
for i, l in enumerate(read("app/importing/lock.py"), 1):
    if 13 <= i <= 56:
        print("%d: %s" % (i, l))
