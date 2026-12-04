from typing import Iterator, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..attribution import changed_by
from ..auth import (
    AGENT_READ,
    AGENT_WRITE,
    agent_access,
    get_current_user,
    get_db,
    get_dbs,
    get_principal,
    require_delete,
)
from ..models import Project, Section, Task, User
from ..principal import Principal
from ..schemas import SectionCreate, SectionResponse, SectionUpdate
from ..schemas.section import SectionRename, SectionReorder
from ..serializers import section_to_response

router = APIRouter(prefix="/api/v1/sections", tags=["sections"])


def _get_section_or_404(db: Session, section_id: str) -> Section:
    section = db.query(Section).filter(Section.id == section_id).first()
    if not section:
        raise HTTPException(status_code=404, detail="Section not found")
    return section


def _lock_project(db: Session, project_id: str) -> Project:
    """The project, locked: its sections are added and renamed one request at a time (404 if there is none)."""
    project = db.query(Project).filter(Project.id == project_id).with_for_update().first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


def _refuse_taken_name(db: Session, project_id: str, name: str, except_id: str | None = None) -> None:
    """A project has one section of a name (409 otherwise); case and surrounding spaces do not tell names apart.

    Agents move tasks between sections by their names. The caller holds
    `_lock_project`, so two requests cannot both take a name. A locking read:
    it sees a section committed while this request waited for the project.
    """
    rows = db.query(Section.id, Section.name).filter(Section.project_id == project_id).with_for_update()
    for section_id, taken in rows:
        if section_id != except_id and taken.strip().casefold() == name.strip().casefold():
            raise HTTPException(status_code=409, detail=f"This project already has a section named {taken!r}")


@router.get("", response_model=list[SectionResponse])
@agent_access(AGENT_READ)
def list_sections(
    project_id: Optional[str] = Query(None, description="Only the sections of this project"),
    dbs: Iterator[Session] = Depends(get_dbs),
):
    """Sections in order within each project (of every space of the user for `X-Space-Id: all`)."""
    results = []
    for db in dbs:
        query = db.query(Section)
        if project_id is not None:
            query = query.filter(Section.project_id == project_id)
        results.extend(
            section_to_response(section)
            for section in query.order_by(Section.project_id, Section.position, Section.created_at)
        )
    return results


@router.post("", response_model=SectionResponse, status_code=201)
@agent_access(AGENT_WRITE)
def create_section(section: SectionCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    project = _lock_project(db, section.project_id)
    _refuse_taken_name(db, project.id, section.name)

    last = db.query(Section).filter(
        Section.project_id == section.project_id
    ).order_by(Section.position.desc()).first()
    db_section = Section(
        name=section.name,
        project_id=section.project_id,
        position=last.position + 1 if last else 0,
        collapsed=False,
        user_id=current_user.id,
    )
    db.add(db_section)
    db.commit()
    db.refresh(db_section)
    return section_to_response(db_section)


@router.patch("/{section_id}", response_model=SectionResponse)
@agent_access(AGENT_WRITE)
def update_section(section_id: str, section: SectionUpdate, db: Session = Depends(get_db)):
    db_section = _get_section_or_404(db, section_id)

    if section.name is not None:
        _lock_project(db, db_section.project_id)
        # its own name in another spelling is not taken by anyone else
        _refuse_taken_name(db, db_section.project_id, section.name, except_id=section_id)
        db_section.name = section.name
    if section.collapsed is not None:
        db_section.collapsed = section.collapsed

    db.commit()
    db.refresh(db_section)
    return section_to_response(db_section)


@router.post("/rename", response_model=list[SectionResponse])
@agent_access(AGENT_WRITE)
def rename_sections(batch: SectionRename, db: Session = Depends(get_db)):
    """Give several sections of a project new names at once: all of them, or none.

    The names are checked as they will be afterwards, so two sections can swap
    theirs, which one rename after another could not do. The answer is every
    section of the project, in order.
    """
    _lock_project(db, batch.project_id)
    sections = db.query(Section).filter(Section.project_id == batch.project_id).with_for_update().all()
    by_id = {section.id: section for section in sections}
    names = {section.id: section.name for section in sections}
    for item in batch.sections:
        if item.id not in by_id:
            raise HTTPException(status_code=404, detail={
                "message": f"Section {item.id} is not a section of this project",
                "sections": [{"id": section.id, "name": section.name} for section in sorted(sections, key=lambda s: s.position)],
            })
        names[item.id] = item.name
    seen: dict[str, str] = {}
    for section_id, name in names.items():
        key = name.strip().casefold()
        if key in seen:
            raise HTTPException(status_code=409, detail=f"Two sections of this project would be named {name!r}")
        seen[key] = section_id
    for item in batch.sections:
        by_id[item.id].name = item.name
    db.commit()
    ordered = db.query(Section).filter(Section.project_id == batch.project_id).order_by(Section.position, Section.created_at).all()
    return [section_to_response(section) for section in ordered]


@router.post("/reorder", response_model=list[SectionResponse])
@agent_access(AGENT_WRITE)
def reorder_sections(order: SectionReorder, db: Session = Depends(get_db)):
    """Set the order of a project's sections: every one of them, each once."""
    sections = db.query(Section).filter(Section.project_id == order.project_id).with_for_update().all()
    by_id = {section.id: section for section in sections}
    if not sections and not db.query(Project.id).filter(Project.id == order.project_id).first():
        raise HTTPException(status_code=404, detail="Project not found")
    if sorted(order.section_ids) != sorted(by_id):
        raise HTTPException(status_code=422, detail={
            "message": "section_ids must be the sections of the project, each once",
            "sections": [{"id": section.id, "name": section.name} for section in sorted(sections, key=lambda s: s.position)],
        })
    for position, section_id in enumerate(order.section_ids):
        by_id[section_id].position = position
    db.commit()
    return [section_to_response(by_id[section_id]) for section_id in order.section_ids]


@router.delete("/{section_id}", status_code=204)
@agent_access(AGENT_WRITE)
def delete_section(
    section_id: str,
    tasks: Literal["delete", "detach"] = Query("delete", description="What happens to the section's tasks"),
    db: Session = Depends(get_db),
    principal: Principal = Depends(get_principal),
):
    """Delete a section.

    `tasks=delete` (the default): its tasks are deleted with it (soft-deleted,
    like a single deleted task). `tasks=detach`: they stay in the project,
    outside sections. An agent needs the right to delete for the first.
    """
    if tasks == "delete":
        require_delete(principal)
    # The tasks first, by their ids: the order every change of a task takes its locks in (see `delete_project`)
    task_ids = [row.id for row in db.query(Task.id).filter(Task.section_id == section_id)]
    if task_ids:
        db.query(Task.id).filter(Task.id.in_(task_ids)).order_by(Task.id).with_for_update().all()
    db_section = _get_section_or_404(db, section_id)

    values = {"section_id": None, **changed_by(db)}
    if tasks == "delete":
        values["deleted"] = True
    db.query(Task).filter(Task.section_id == section_id).update(values, synchronize_session=False)
    db.delete(db_section)
    db.commit()
