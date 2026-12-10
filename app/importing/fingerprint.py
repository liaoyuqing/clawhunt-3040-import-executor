"""Deterministic dry-run fingerprints.

The fingerprint is a sha256 over the canonical JSON of the dry-run row digest,
the schema version and the parser version. Recomputing it at commit time proves
the source rows and the parsing contract are unchanged since the dry run.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable


def canonical_json(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str
    )


def compute_rows_digest(payloads: Iterable[Any]) -> str:
    digest = hashlib.sha256()
    for payload in payloads:
        digest.update(canonical_json(payload).encode("utf-8"))
        digest.update(b"\x00")
    return digest.hexdigest()


def compute_row_digest(payload: Any) -> str:
    """Digest of one source row payload, used as the change-log replay key."""
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def compute_fingerprint(rows_digest: str, schema_version: str, parser_version: str) -> str:
    payload = canonical_json(
        {
            "rows_digest": rows_digest,
            "schema_version": schema_version,
            "parser_version": parser_version,
        }
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
