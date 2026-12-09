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
 ("run_import_a", "app/importing/executor.py", 324, 341),
 ("run_import_b", "app/importing/executor.py", 348, 362),
 ("test_ac1", "tests/test_ac1_checkpoint_resume.py", 36, 45),
 ("prepare_commit", "app/importing/executor.py", 176, 207),
 ("acquire_lock", "app/importing/executor.py", 148, 173),
 ("lock_py", "app/importing/lock.py", 15, 52),
 ("err_rows", "app/importing/executor.py", 129, 140),
 ("api", "app/api/import_batches.py", 50, 79),
 ("conflict", "app/importing/executor.py", 227, 241),
 ("changelog", "app/importing/executor.py", 265, 274),
 ("mig", "alembic/versions/0001_initial.py", 81, 82),
 ("mig2", "alembic/versions/0001_initial.py", 97, 98),
 ("mig3", "alembic/versions/0001_initial.py", 118, 119),
 ("tasks", "app/worker/tasks.py", 21, 29),
 ("demo", "scripts/offline_demo.py", 1, 400),
]
total = 0
for name, rel, a, b in spans:
    s = span(rel, a, b)
    print("%-14s lines=%3d chars=%5d" % (name, s.count(chr(10))+1, len(s)))
    total += len(s)
print("SPAN_TOTAL=%d" % total)
