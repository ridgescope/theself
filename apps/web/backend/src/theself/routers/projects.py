from typing import Iterator

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import label_scope
from ..attribution import changed_by
from ..auth import (
    AGENT_DELETE,
    AGENT_READ,
    AGENT_WRITE,
    agent_access,
    get_current_user,
    get_db,
    get_dbs,
)
from ..models import (
    Label,
    Project,
    SchemaVersion,
    Section,
    Task,
    TaskPosition,
    User,
    task_labels,
)
from ..schemas import ProjectCreate, ProjectMove, ProjectResponse, ProjectUpdate
from ..serializers import open_task_counts_by_project, project_to_response

router = APIRouter(prefix="/api/v1/projects", tags=["projects"])


def _get_project_or_404(db: Session, project_id: str) -> Project:
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


def _project_response(db: Session, project: Project) -> ProjectResponse:
    counts = open_task_counts_by_project(db, [project.id])
    return project_to_response(project, counts.get(project.id, 0))


def _siblings(db: Session, parent_id: str | None) -> list[Project]:
    """The user's projects that share a parent (None: top-level projects), in order."""
    query = db.query(Project)
    if parent_id is None:
        query = query.filter(Project.parent_id.is_(None))
    else:
        query = query.filter(Project.parent_id == parent_id)
    return query.order_by(Project.position, Project.created_at).all()


def _lock_hierarchy(db: Session) -> None:
    """Serialize changes to the project tree of a space.

    The rules of the tree (one level of nesting, no cycles) are checked by
    reading it and then writing. Two requests doing that at once could each
    pass the check and together break the rule, so every change locks all
    project rows first. It must be the first statement of the request: what is
    read afterwards is then the state the lock protects.

    The one row of `schema_version` is locked before them. Locking "all project
    rows" holds nothing while a space has no project yet (and a gap is locked
    by two transactions at once): two requests creating the first projects
    would both go on and then deadlock on their inserts. That row is always
    there, so it is the mutex of the tree.
    """
    db.query(SchemaVersion.id).filter(SchemaVersion.id == 1).with_for_update().all()
    db.query(Project.id).with_for_update().all()


INBOX_NAME = "Inbox"


def same_project_name(a: str, b: str) -> bool:
    """Whether two project names are one name: case and surrounding spaces do not tell them apart."""
    return a.strip().casefold() == b.strip().casefold()


def _refuse_taken_name(db: Session, name: str, except_id: str | None = None) -> None:
    """A space has one project of a name, wherever in the tree it is (409 otherwise).

    People and agents name projects by their names; two of one name, say a
    top-level project and a subproject of another, could only be told apart
    by id. The caller holds `_lock_hierarchy`: two requests cannot each find
    the name free and both take it.
    """
    if same_project_name(name, INBOX_NAME):
        # "Inbox" is how the place of tasks without a project is called, by people and by agents:
        # a project of that name could not be told from it
        raise HTTPException(status_code=422, detail=f"{INBOX_NAME!r} is the name of the Inbox; choose another name for a project")
    for project_id, taken in db.query(Project.id, Project.name):
        if project_id != except_id and same_project_name(taken, name):
            raise HTTPException(status_code=409, detail=f"This space already has a project named {taken!r}")


def _get_parent_or_error(db: Session, parent_id: str) -> Project:
    """A project that may hold subprojects: it exists and is top-level."""
    parent = db.query(Project).filter(Project.id == parent_id).first()
    if not parent:
        raise HTTPException(status_code=404, detail="Parent project not found")
    if parent.parent_id is not None:
        raise HTTPException(status_code=422, detail="Projects can be nested only one level deep")
    return parent


@router.get("", response_model=list[ProjectResponse])
@agent_access(AGENT_READ)
def list_projects(dbs: Iterator[Session] = Depends(get_dbs)):
    """Projects in display order: each top-level project is followed by its subprojects.

    For `X-Space-Id: all`: the projects of every space of the user, space after space.
    """
    return [response for db in dbs for response in _list_projects(db)]


def _list_projects(db: Session) -> list[ProjectResponse]:
    projects = db.query(Project).order_by(Project.position, Project.created_at).all()
    ids = {project.id for project in projects}
    children: dict[str, list[Project]] = {}
    roots = []
    by_id = {project.id: project for project in projects}
    for project in projects:
        parent = by_id.get(project.parent_id)
        # A subproject is listed under its parent only if the parent is top-level.
        # Anything else (the tree is broken: a cycle, a second level) is listed
        # as a top-level project rather than not at all.
        if parent is not None and parent.parent_id not in ids:
            children.setdefault(project.parent_id, []).append(project)
        else:
            roots.append(project)
    ordered = [item for root in roots for item in [root, *children.get(root.id, [])]]

    counts = open_task_counts_by_project(db, [project.id for project in ordered])
    return [project_to_response(project, counts.get(project.id, 0)) for project in ordered]


@router.post("", response_model=ProjectResponse, status_code=201)
@agent_access(AGENT_WRITE)
def create_project(project: ProjectCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    _lock_hierarchy(db)
    _refuse_taken_name(db, project.name)
    if project.parent_id is not None:
        _get_parent_or_error(db, project.parent_id)
    siblings = _siblings(db, project.parent_id)
    next_position = max(sibling.position for sibling in siblings) + 1 if siblings else 0
    db_project = Project(
        name=project.name, description=project.description, position=next_position,
        parent_id=project.parent_id, user_id=current_user.id,
    )
    db.add(db_project)
    db.commit()
    db.refresh(db_project)
    return project_to_response(db_project)


@router.post("/{project_id}/move", response_model=ProjectResponse)
@agent_access(AGENT_WRITE)
def move_project(project_id: str, move: ProjectMove, db: Session = Depends(get_db)):
    """Put a project under a parent (or at the top level) at an index among its new siblings."""
    _lock_hierarchy(db)
    db_project = _get_project_or_404(db, project_id)

    if move.parent_id is not None and move.parent_id != db_project.parent_id:
        if move.parent_id == project_id:
            raise HTTPException(status_code=422, detail="A project cannot be its own subproject")
        _get_parent_or_error(db, move.parent_id)
        if _siblings(db, project_id):
            raise HTTPException(status_code=422, detail="A project that has subprojects cannot become a subproject")

    siblings = [project for project in _siblings(db, move.parent_id) if project.id != project_id]
    siblings.insert(min(move.index, len(siblings)), db_project)
    reparented = db_project.parent_id != move.parent_id
    db_project.parent_id = move.parent_id
    for position, project in enumerate(siblings):
        project.position = position
    if reparented:
        # The labels of the project it was under are not offered here any more
        db.flush()
        label_scope.drop_unavailable(db, [project_id])
        db_project = _get_project_or_404(db, project_id)

    db.commit()
    db.refresh(db_project)
    return _project_response(db, db_project)


@router.get("/{project_id}", response_model=ProjectResponse)
@agent_access(AGENT_READ)
def get_project(project_id: str, db: Session = Depends(get_db)):
    return _project_response(db, _get_project_or_404(db, project_id))


@router.patch("/{project_id}", response_model=ProjectResponse)
@agent_access(AGENT_WRITE)
def update_project(project_id: str, project: ProjectUpdate, db: Session = Depends(get_db)):
    if project.name is not None:
        _lock_hierarchy(db)
    db_project = _get_project_or_404(db, project_id)

    if project.name is not None:
        # its own name in another spelling ("docs" to "Docs") is not taken by anyone else
        _refuse_taken_name(db, project.name, except_id=project_id)
        db_project.name = project.name
    if project.position is not None:
        db_project.position = project.position
    if "description" in project.model_fields_set:
        db_project.description = project.description

    db.commit()
    db.refresh(db_project)
    return _project_response(db, db_project)


@router.delete("/{project_id}", status_code=204)
@agent_access(AGENT_DELETE)
def delete_project(project_id: str, db: Session = Depends(get_db)):
    # The tasks are locked first, and by their ids, before anything else is: every change of a
    # task holds the task while it takes whatever else it needs (its positions, the project it
    # is given). Taking those first here, or finding the tasks through the project's index
    # with a locking read, would deadlock with an edit that moves one of them.
    task_ids = [row.id for row in db.query(Task.id).filter(Task.project_id == project_id)]
    if task_ids:
        db.query(Task.id).filter(Task.id.in_(task_ids)).order_by(Task.id).with_for_update().all()
    _lock_hierarchy(db)
    db_project = _get_project_or_404(db, project_id)

    # The project's tasks are deleted with it: soft-deleted like a single task,
    # and detached, because the project row they point to goes away.
    db.query(TaskPosition).filter(
        TaskPosition.context_type == "project",
        TaskPosition.context_key == project_id,
    ).delete(synchronize_session=False)
    db.query(Task).filter(Task.project_id == project_id).update(
        {"deleted": True, "project_id": None, "section_id": None, **changed_by(db)}, synchronize_session=False
    )
    db.query(Section).filter(Section.project_id == project_id).delete(synchronize_session=False)
    # Its own labels go with it, from its subprojects' tasks too (those stay, as top-level projects)
    own_labels = [row.id for row in db.query(Label.id).filter(Label.project_id == project_id)]
    if own_labels:
        db.execute(task_labels.delete().where(task_labels.c.label_id.in_(own_labels)))
        db.query(Label).filter(Label.id.in_(own_labels)).delete(synchronize_session=False)

    # Subprojects are kept: they become top-level projects in the deleted project's place.
    subprojects = _siblings(db, project_id)
    if subprojects:
        top_level = _siblings(db, None)
        index = next((i for i, project in enumerate(top_level) if project.id == project_id), len(top_level))
        top_level[index:index + 1] = subprojects
        for position, project in enumerate(top_level):
            project.parent_id = None
            project.position = position
        db.flush()

    db.delete(db_project)
    db.commit()
