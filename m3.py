import io, os
REPO = os.path.join(r"E:\AI接单", "ClawHunt-4", "delivery", "work", "3040", "repo")
def read(rel):
    p = os.path.join(REPO, rel.replace("/", os.sep))
    with io.open(p, encoding="utf-8") as fh:
        return fh.read().replace(chr(13)+chr(10), chr(10)).split(chr(10))
def span(rel, a, b):
    return chr(10).join(read(rel)[a-1:b])
spans = [
 ("commit_chunk", "app/importing/executor.py", 287, 297),
 ("run_import_1", "app/importing/executor.py", 324, 330),
 ("run_import_2", "app/importing/executor.py", 337, 343),
 ("run_import_3", "app/importing/executor.py", 348, 362),
 ("test_ac1", "tests/test_ac1_checkpoint_resume.py", 36, 45),
 ("prepare", "app/importing/executor.py", 191, 207),
 ("take_lock", "app/importing/executor.py", 158, 173),
 ("lock_a", "app/importing/lock.py", 16, 17),
 ("lock_b", "app/importing/lock.py", 24, 25),
 ("lock_c", "app/importing/lock.py", 28, 39),
 ("lock_d", "app/importing/lock.py", 42, 44),
 ("lock_e", "app/importing/lock.py", 51, 54),
 ("err", "app/importing/executor.py", 129, 140),
 ("api", "app/api/import_batches.py", 50, 79),
 ("conflict", "app/importing/executor.py", 227, 241),
 ("chlog", "app/importing/executor.py", 265, 274),
 ("mig1", "alembic/versions/0001_initial.py", 81, 82),
 ("mig2", "alembic/versions/0001_initial.py", 97, 98),
 ("mig3", "alembic/versions/0001_initial.py", 118, 119),
 ("tasks", "app/worker/tasks.py", 21, 29),
 ("demo1", "scripts/offline_demo.py", 29, 33),
 ("demo2", "scripts/offline_demo.py", 63, 78),
 ("demo3", "scripts/offline_demo.py", 89, 96),
]
tot = 0
for name, rel, a, b in spans:
    s = span(rel, a, b)
    print("%-12s lines=%3d chars=%5d" % (name, s.count(chr(10))+1, len(s)))
    tot += len(s)
print("CODE_TOTAL=%d" % tot)
