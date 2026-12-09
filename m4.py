import io, os
REPO = os.path.join(r"E:\AI接单", "ClawHunt-4", "delivery", "work", "3040", "repo")
def read(rel):
    p = os.path.join(REPO, rel.replace("/", os.sep))
    with io.open(p, encoding="utf-8") as fh:
        return fh.read().replace(chr(13)+chr(10), chr(10)).split(chr(10))
for rel, marks in [
    ("app/importing/executor.py", ["def count_error_rows", "def error_sample", "def acquire_source_lock", "def prepare_commit", "def _apply_business_row", "def commit_chunk", "def run_import", "def finalise", "pg_insert(MemberSpaceBusiness)", "session.add(", "checkpoint = min(", "while start <= total:", "commit_chunk(", "write_progress(", "renew(redis_client", "except ProcessCrash", "raise ProcessCrash", "batch.last_committed_row_no = block.block_end", "session.commit()"]),
    ("app/importing/lock.py", ["_RENEW_SCRIPT", "_RELEASE_SCRIPT", "def acquire", "def renew", "def holder", "def release"]),
    ("app/api/import_batches.py", ["except BatchNotFound", "except ImportNotReady", "except FingerprintChanged", "except BlockingErrors", "except ImportLocked"]),
    ("app/worker/tasks.py", ["async def run_import_task", "outcome = run_import"]),
    ("tests/test_ac1_checkpoint_resume.py", ["with db.session() as session:", "assert batch.last_committed_row_no == 30"]),
    ("scripts/offline_demo.py", ["def take_lock", "def run_import", "def main"]),
]:
    src = read(rel)
    print("=== " + rel + " (lines=" + str(len(src)) + ") ===")
    for m in marks:
        hits = [i for i, l in enumerate(src, 1) if m in l]
        print("  %-40s -> %s" % (m, hits))
