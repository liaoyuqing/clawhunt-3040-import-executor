"""Pure decision logic shared by the executor and the offline demo (stdlib only)."""
from typing import Any, Iterable, List, Tuple

ROW_ERROR = "error"


def plan_chunks(total: int, checkpoint: int = 0, chunk_size: int = 500) -> List[Tuple[int, int]]:
    """Inclusive (start, end) spans still to commit after the checkpoint."""
    total, chunk_size = int(total or 0), max(1, int(chunk_size or 1))
    start = max(0, int(checkpoint or 0)) + 1
    spans: List[Tuple[int, int]] = []
    while start <= total:
        end = min(start + chunk_size - 1, total)
        spans.append((start, end))
        start = end + 1
    return spans


def next_checkpoint(current: int, block_end: int) -> int:
    """Checkpoint after a committed span; it never moves backwards."""
    return max(int(current or 0), int(block_end or 0))


def is_skippable(row_status: str, skip_error_rows: bool) -> bool:
    """True only when an error row may be skipped instead of blocking."""
    return row_status == ROW_ERROR and bool(skip_error_rows)


def _value(row: Any, attr: str) -> Any:
    return row.get(attr, row.get(attr.replace("row_", ""))) if isinstance(row, dict) else getattr(row, attr, None)


def classify_error_rows(rows: Iterable[Any]) -> Tuple[int, List[int]]:
    """Count error rows and list their row numbers in source order."""
    numbers = [int(_value(r, "row_no")) for r in rows if _value(r, "row_status") == ROW_ERROR]
    return len(numbers), numbers
