"""Statuses of a space: the states an open task can be given ("In progress", "Waiting", ...).

Each space keeps its own list, edited in the space's settings in the web app.
A task has at most one (`tasks.status_id`), set through the task routes.
"""
from typing import Iterator

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..auth import (
    AGENT_DELETE,
    AGENT_READ,
    AGENT_WRITE,
    agent_access,
    get_current_user,
    get_db,
    get_dbs,
)
from ..models import Status, Task, User
from ..schemas.status import (
    MAX_STATUSES,
    StatusCreate,
    StatusReorder,
    StatusResponse,
    StatusUpdate,
)
from ..spaces import space_id_of

router = APIRouter(prefix="/api/v1/statuses", tags=["statuses"])


def _responses(db: Session, statuses: list[Status]) -> list[StatusResponse]:
    counts = dict(db.query(Task.status_id, func.count(Task.id)).filter(
        Task.status_id.in_([status.id for status in statuses]), Task.deleted == False, Task.completed == False,  # noqa: E712
    ).group_by(Task.status_id).all()) if statuses else {}
    return [StatusResponse(
        id=status.id, space_id=space_id_of(status), name=status.name, color=status.color, position=status.position,
        task_count=counts.get(status.id, 0), created_at=status.created_at, updated_at=status.updated_at,
    ) for status in statuses]


def _all(db: Session, lock: bool = False) -> list[Status]:
    query = db.query(Status).order_by(Status.position, Status.created_at, Status.id)
    return (query.with_for_update() if lock else query).all()


def _get_or_404(db: Session, status_id: str) -> Status:
    status = db.query(Status).filter(Status.id == status_id).first()
    if not status:
        raise HTTPException(status_code=404, detail="Status not found")
    return status


def _refuse_taken_name(statuses: list[Status], name: str, but: str | None = None) -> None:
    """A space has one status of a name: an agent names a status by its name."""
    if any(status.id != but and status.name.strip().casefold() == name.casefold() for status in statuses):
        raise HTTPException(status_code=409, detail=f"This space already has a status named {name!r}")


@router.get("", response_model=list[StatusResponse])
@agent_access(AGENT_READ)
def list_statuses(dbs: Iterator[Session] = Depends(get_dbs)):
    """Statuses of the requested space in their order, or of every space of the user for `X-Space-Id: all`."""
    return [response for db in dbs for response in _responses(db, _all(db))]


@router.post("", response_model=StatusResponse, status_code=201)
@agent_access(AGENT_WRITE)
def create_status(data: StatusCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Add a status at the end of the space's list."""
    # Locked: two requests at once neither add the same name twice nor take the same place
    statuses = _all(db, lock=True)
    if len(statuses) >= MAX_STATUSES:
        raise HTTPException(status_code=422, detail=f"A space has at most {MAX_STATUSES} statuses")
    _refuse_taken_name(statuses, data.name)
    status = Status(
        name=data.name, color=data.color.lower(), user_id=current_user.id,
        position=max((status.position for status in statuses), default=-1) + 1,
    )
    db.add(status)
    db.commit()
    return _responses(db, [_get_or_404(db, status.id)])[0]


@router.post("/reorder", response_model=list[StatusResponse])
@agent_access(AGENT_WRITE)
def reorder_statuses(data: StatusReorder, db: Session = Depends(get_db)):
    """Put the statuses of the space in the order given. Every status must be named, once."""
    statuses = {status.id: status for status in _all(db, lock=True)}
    if sorted(data.status_ids) != sorted(statuses):
        raise HTTPException(status_code=422, detail="status_ids must be exactly the statuses of this space")
    for position, status_id in enumerate(data.status_ids):
        statuses[status_id].position = position
    db.commit()
    return _responses(db, _all(db))


@router.patch("/{status_id}", response_model=StatusResponse)
@agent_access(AGENT_WRITE)
def update_status(status_id: str, data: StatusUpdate, db: Session = Depends(get_db)):
    statuses = _all(db, lock=True)
    status = next((status for status in statuses if status.id == status_id), None)
    if not status:
        raise HTTPException(status_code=404, detail="Status not found")
    if data.name is not None:
        _refuse_taken_name(statuses, data.name, but=status.id)
        status.name = data.name
    if data.color is not None:
        status.color = data.color.lower()
    db.commit()
    return _responses(db, [_get_or_404(db, status_id)])[0]


@router.delete("/{status_id}", status_code=204)
@agent_access(AGENT_DELETE)
def delete_status(status_id: str, db: Session = Depends(get_db)):
    """Remove a status. The tasks that had it are left without one; nothing else about them changes."""
    status = _get_or_404(db, status_id)
    # Not a change of those tasks as a person sees one: their version and "last changed by" stay
    db.query(Task).filter(Task.status_id == status_id).update({"status_id": None, "updated_at": Task.updated_at}, synchronize_session=False)
    db.delete(status)
    db.commit()
