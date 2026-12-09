"""POST /api/v1/import/batches/{batch_id}/commit endpoint.

The endpoint only validates eligibility, takes the source lock and enqueues the
background job.  It never writes business rows itself, so a crash between the
202 response and the worker starting leaves a resumable checkpoint.
"""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Body, HTTPException, Request
from pydantic import BaseModel, Field

from app.db import Database
from app.importing.executor import (
    BatchNotFound,
    BlockingErrors,
    FingerprintChanged,
    ImportLocked,
    ImportNotReady,
    prepare_commit,
)
from app.worker.enqueue import enqueue_commit

router = APIRouter(prefix="/api/v1/import/batches", tags=["import"])


class CommitRequest(BaseModel):
    skip_error_rows: bool = Field(default=False, description="skip error rows instead of rejecting")


def _error_detail(code: str, **extra: Any) -> Dict[str, Any]:
    detail: Dict[str, Any] = {"code": code}
    detail.update(extra)
    return detail


@router.post("/{batch_id}/commit", status_code=202)
async def commit_batch(
    batch_id: str,
    request: Request,
    body: CommitRequest = Body(default=CommitRequest()),
) -> Dict[str, Any]:
    settings = request.app.state.settings
    db: Database = request.app.state.db
    try:
        with db.session() as session:
            batch = prepare_commit(session, batch_id, body.skip_error_rows, request.app.state.redis, settings)
            payload = {"batch_id": str(batch.id), "skip_error_rows": body.skip_error_rows}
    except BatchNotFound:
        raise HTTPException(status_code=404, detail=_error_detail("BATCH_NOT_FOUND"))
    except ImportNotReady as exc:
        raise HTTPException(
            status_code=409,
            detail=_error_detail("IMPORT_NOT_READY", status=exc.status),
        )
    except FingerprintChanged:
        raise HTTPException(
            status_code=409,
            detail=_error_detail("IMPORT_FINGERPRINT_CHANGED"),
        )
    except BlockingErrors as exc:
        raise HTTPException(
            status_code=409,
            detail=_error_detail(
                "HAS_BLOCKING_ERRORS",
                error_rows=exc.error_rows,
                sample=exc.sample,
            ),
        )
    except ImportLocked as exc:
        raise HTTPException(
            status_code=409,
            detail=_error_detail(
                "IMPORT_LOCKED",
                holder=exc.current_holder,
                ttl=exc.remaining_ttl,
            ),
        )
    task_id = await enqueue_commit(request.app.state.redis, payload["batch_id"], payload["skip_error_rows"])
    return {"task_id": task_id, "batch_id": payload["batch_id"], "status": "accepted"}
