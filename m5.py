import io, os
REPO = os.path.join(r"E:\AI接单", "ClawHunt-4", "delivery", "work", "3040", "repo")
def read(rel):
    p = os.path.join(REPO, rel.replace("/", os.sep))
    with io.open(p, encoding="utf-8") as fh:
        return fh.read().replace(chr(13)+chr(10), chr(10)).split(chr(10))
def dump(rel, a, b):
    src = read(rel)
    print("=== " + rel + " " + str(a) + "-" + str(b) + " ===")
    for i in range(a, b + 1):
        print("%3d: %s" % (i, src[i-1]))
dump("app/importing/executor.py", 305, 330)
dump("app/importing/executor.py", 352, 400)
