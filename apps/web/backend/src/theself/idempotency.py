"""`Idempotency-Key`: a create request that is repeated gets the first answer instead of creating twice.

The key is reserved, the work is done and the answer is stored in one
transaction of the space. Two identical requests at once: the second waits on
the unique key until the first commits, then is given the stored answer.
"""
import hashlib
import json
from datetime import timedelta
from typing import Callable

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .models import IdempotencyKey
from .timeutil import utcnow

HEADER = "Idempotency-Key"
MAX_KEY_LENGTH = 255
KEPT_FOR = timedelta(days=1)


def request_hash(body, scope: str = "") -> str:
    """Hash of a request: its body (a pydantic model, or None), independent of key order and spacing, and its scope."""
    content = body.model_dump(mode="json") if body is not None else None
    canonical = json.dumps([scope, content], sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def run(
    db: Session, key: str | None, operation: str, body, status_code: int, produce: Callable[[], object],
    scope: str = "",
):
    """Do `produce()` and commit; with a key, at most once per key.

    `produce` changes the database without committing and returns the answer
    (anything `jsonable_encoder` takes). Without a key this is `produce()`
    plus a commit, and its result is returned as it is. With a key the answer
    is a `JSONResponse`: the stored one, with `Idempotent-Replayed: true`, when
    the key was used before.

    `scope`: what the request is about besides its body, such as the task in
    its path. The same key and body on another task is a different request.
    """
    if key is None:
        result = produce()
        db.commit()
        return result
    if not key or len(key) > MAX_KEY_LENGTH:
        raise HTTPException(status_code=422, detail=f"{HEADER} must be 1 to {MAX_KEY_LENGTH} characters")

    actor_id, wanted = db.info["actor_id"], request_hash(body, scope)
    row = IdempotencyKey(actor_id=actor_id, key=key, operation=operation, request_hash=wanted)
    db.add(row)
    try:
        # First thing in the transaction: an identical request that got here before us holds the key until it commits
        db.flush()
    except IntegrityError:
        db.rollback()
        stored = db.query(IdempotencyKey).filter(IdempotencyKey.actor_id == actor_id, IdempotencyKey.key == key).first()
        if stored is None:
            # The first request failed and took its reservation with it, or the key just expired
            raise HTTPException(status_code=409, detail="The first request with this key did not finish; send it again")
        if stored.operation != operation or stored.request_hash != wanted:
            raise HTTPException(status_code=422, detail=f"This {HEADER} was used for a different request")
        return JSONResponse(
            content=json.loads(stored.response_json), status_code=stored.status_code,
            headers={"Idempotent-Replayed": "true"},
        )

    content = jsonable_encoder(produce())
    row.status_code, row.response_json = status_code, json.dumps(content, ensure_ascii=False)
    db.commit()
    return JSONResponse(content=content, status_code=status_code)


def purge(db: Session) -> int:
    """Forget keys older than a day. The caller commits."""
    return db.query(IdempotencyKey).filter(IdempotencyKey.created_at < utcnow() - KEPT_FOR).delete(synchronize_session=False)
