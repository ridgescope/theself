"""Labels: of a space, for any of its tasks, or of one project, for its tasks and those of its subprojects.

Where a label can be used is in `label_scope.py`.
"""
from typing import Iterator, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from .. import label_scope
from ..auth import (
    AGENT_DELETE,
    AGENT_READ,
    AGENT_WRITE,
    agent_access,
    get_current_user,
    get_db,
    get_dbs,
)
from ..models import Label, Project, User, task_labels
from ..schemas import LabelCreate, LabelResponse, LabelUpdate
from ..serializers import label_to_response, open_task_counts_by_label

router = APIRouter(prefix="/api/v1/labels", tags=["labels"])

INBOX = "inbox"


def _get_label_or_404(db: Session, label_id: str) -> Label:
    label = db.query(Label).filter(Label.id == label_id).first()
    if not label:
        raise HTTPException(status_code=404, detail="Label not found")
    return label


def _responses(db: Session, labels: list[Label]) -> list[LabelResponse]:
    counts = open_task_counts_by_label(db, [label.id for label in labels])
    project_ids = {label.project_id for label in labels if label.project_id}
    names = dict(db.query(Project.id, Project.name).filter(Project.id.in_(project_ids)).all()) if project_ids else {}
    return [label_to_response(label, counts.get(label.id, 0), names.get(label.project_id)) for label in labels]


def _label_response(db: Session, label: Label) -> LabelResponse:
    return _responses(db, [label])[0]


def _refuse_taken_name(db: Session, name: str, project_id: str | None, but: str | None = None) -> None:
    """A name is used once among the labels that are offered side by side: a label is named by its name."""
    for other in label_scope.seen_together(db, project_id):
        if other.id != but and other.name.strip().casefold() == name.casefold():
            where = "this space" if other.project_id is None else "a project this label would be offered in"
            raise HTTPException(status_code=409, detail=f"There is already a label named {other.name!r} in {where}")


@router.get("", response_model=list[LabelResponse])
@agent_access(AGENT_READ)
def list_labels(
    project_id: Optional[str] = Query(None, description=(
        "Only the labels a task of this project can carry: of the space, of the project and of the projects above it. "
        "'inbox': the labels of the space alone. Without it: every label of the space, those of its projects too."
    )),
    dbs: Iterator[Session] = Depends(get_dbs),
):
    """Labels of the requested space, or of every space of the user for `X-Space-Id: all`. Each says which project it belongs to, if any."""
    return [response for db in dbs for response in _list_labels(db, project_id)]


def _list_labels(db: Session, project_id: str | None = None) -> list[LabelResponse]:
    if project_id is None:
        query = db.query(Label)
    else:
        if project_id != INBOX and not db.query(Project.id).filter(Project.id == project_id).first():
            raise HTTPException(status_code=404, detail="Project not found")
        query = label_scope.available(db, None if project_id == INBOX else project_id)
    return _responses(db, query.order_by(Label.name, Label.id).all())


@router.get("/{label_id}", response_model=LabelResponse)
@agent_access(AGENT_READ)
def get_label(label_id: str, db: Session = Depends(get_db)):
    return _label_response(db, _get_label_or_404(db, label_id))


@router.post("", response_model=LabelResponse, status_code=201)
@agent_access(AGENT_WRITE)
def create_label(label: LabelCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Add a label to the space, or with `project_id` to that project (for its tasks and those of its subprojects)."""
    if label.project_id:
        # Locked: the project is not deleted or moved between this check and the insert
        if not db.query(Project.id).filter(Project.id == label.project_id).with_for_update().first():
            raise HTTPException(status_code=404, detail="Project not found")
    _refuse_taken_name(db, label.name, label.project_id)
    db_label = Label(name=label.name, color=label.color, project_id=label.project_id or None, user_id=current_user.id)
    db.add(db_label)
    db.commit()
    return _label_response(db, _get_label_or_404(db, db_label.id))


@router.patch("/{label_id}", response_model=LabelResponse)
@agent_access(AGENT_WRITE)
def update_label(label_id: str, label: LabelUpdate, db: Session = Depends(get_db)):
    """Rename or recolour. A label stays where it is: of the space, or of its project."""
    db_label = _get_label_or_404(db, label_id)

    if label.name is not None:
        _refuse_taken_name(db, label.name, db_label.project_id, but=db_label.id)
        db_label.name = label.name
    if label.color is not None:
        db_label.color = label.color

    db.commit()
    return _label_response(db, _get_label_or_404(db, label_id))


@router.delete("/{label_id}", status_code=204)
@agent_access(AGENT_DELETE)
def delete_label(label_id: str, db: Session = Depends(get_db)):
    db_label = _get_label_or_404(db, label_id)

    db.execute(task_labels.delete().where(task_labels.c.label_id == label_id))
    db.delete(db_label)
    db.commit()
