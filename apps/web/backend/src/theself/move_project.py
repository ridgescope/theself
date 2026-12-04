"""Move a project (with everything in it) or a single task from one space to another.

`move_task` is what the API uses when a task is given a project of another
space. The rest of this module is the maintenance tool for whole projects:

The project arrives as a top-level project at the end of the destination's
list. Its sections, tasks (open, completed and deleted), task positions,
comments and labels go with it; labels are matched by name in the destination
and created there, under a new id, when missing. A project that has subprojects is refused:
move the subprojects first.

Run on the server, with the admin account:
    cd apps/web/backend && uv run python -m theself.move_project \\
        --from-space <id or name> --to-space <id or name> --project <id or name>
"""
import argparse
import uuid

from sqlalchemy import text
from sqlalchemy.engine import Connection

from .attribution import MAINTENANCE
from .models import Label, Project, Section, Task, TaskComment, TaskPosition, task_labels
from .spaces import _ident
from .timeutil import utcnow


def _columns(table) -> str:
    return ", ".join(f"`{column.name}`" for column in table.columns)


def _copy(conn: Connection, table, src: str, dst: str, where: str, params: dict, replace: dict | None = None) -> int:
    """Copy rows by column name: the two databases may list their columns in a different order.

    `replace` maps a column to the SQL expression to store instead of its value.
    """
    values = ", ".join((replace or {}).get(column.name, f"`{column.name}`") for column in table.columns)
    return conn.execute(text(
        f"INSERT INTO {dst}.`{table.name}` ({_columns(table)}) SELECT {values} FROM {src}.`{table.name}` WHERE {where}"
    ), params).rowcount


def _status_there(src: str, dst: str) -> dict:
    """For `_copy` of tasks: statuses are per space, so a task arrives with the destination's status
    of the same name, or with none."""
    return {"status_id": (
        f"(SELECT there.id FROM {dst}.statuses there JOIN {src}.statuses here ON there.name = here.name "
        f"WHERE here.id = {src}.`tasks`.`status_id` ORDER BY there.position, there.id LIMIT 1)"
    )}


def _changed_by(actor: dict) -> tuple[dict, dict]:
    """For `_copy`: the moved tasks arrive at their next version, changed by `actor`. Returns (replace, params)."""
    replace = {
        "version": "`version` + 1",
        # by hand: this is plain SQL, the model's `onupdate` does not see it
        "updated_at": ":by_now",
        "updated_by_type": ":by_type", "updated_by_id": ":by_id", "updated_by_name": ":by_name",
    }
    params = {
        "by_type": actor.get("actor_type"), "by_id": actor.get("actor_id"), "by_name": actor.get("actor_name"),
        "by_now": utcnow(),
    }
    return replace, params


def _carry_labels(
    conn: Connection, src: str, dst: str, tasks_where: str, params: dict,
    own_project: str | None = None, dst_project: str | None = None,
) -> int:
    """Give the copied tasks their labels in the destination. Returns the number of task-label rows written.

    Labels are per space. A label of the space, or of a project that stays
    behind, is matched by name among the labels a task of `dst_project` can
    carry there (the destination's own, then those of that project and the one
    above it), and created as a label of the destination space when missing.
    The labels of `own_project` (a project that moves as a whole) move with
    it and stay its own, whether a task carries them or not. A label always
    arrives under a new id: the source keeps the id, so the label can be
    brought along again after the copy was renamed. Two source labels of one
    name end up as one label on the task.
    """
    # A locking read: it sees labels attached after this transaction's snapshot
    # was taken, which the DELETE that follows the copy would otherwise remove unseen.
    attached = conn.execute(text(
        f"SELECT tl.task_id, l.id, l.name, l.project_id FROM {src}.task_labels tl JOIN {src}.labels l ON l.id = tl.label_id "
        f"WHERE tl.{tasks_where} FOR UPDATE"
    ), params).all()

    def copy(label_id: str, replace: dict) -> str:
        target = str(uuid.uuid4())
        _copy(conn, Label.__table__, src, dst, "id = :label", {"label": label_id, "new_id": target},
              replace={"id": ":new_id", **replace})
        return target

    own: dict[str, str] = {}
    if own_project:
        for (label_id,) in conn.execute(
            text(f"SELECT id FROM {src}.labels WHERE project_id = :project FOR UPDATE"), {"project": own_project}
        ).all():
            own[label_id] = copy(label_id, {})

    targets: dict[str, str] = {}
    pairs: set[tuple[str, str]] = set()
    for task_id, label_id, name, _project in attached:
        if label_id in own:
            pairs.add((task_id, own[label_id]))
            continue
        if name not in targets:
            target = conn.execute(text(
                f"SELECT id FROM {dst}.labels WHERE name = :name AND (project_id IS NULL OR project_id = :project "
                f"OR project_id = (SELECT parent_id FROM {dst}.projects WHERE id = :project)) "
                "ORDER BY project_id IS NOT NULL, created_at, id LIMIT 1"
            ), {"name": name, "project": dst_project}).scalar()
            if target is None:
                target = copy(label_id, {"project_id": "NULL"})
            targets[name] = target
        pairs.add((task_id, targets[name]))
    for task_id, target in sorted(pairs):
        conn.execute(
            text(f"INSERT INTO {dst}.task_labels (task_id, label_id) VALUES (:task, :label)"),
            {"task": task_id, "label": target},
        )
    return len(pairs)


def move_project(conn: Connection, src_db: str, dst_db: str, project_id: str) -> dict[str, int]:
    """Move one project between two space databases. The caller owns the transaction."""
    src, dst = _ident(src_db), _ident(dst_db)
    params = {"project": project_id}

    # Lock the project first. A task or a section can only be inserted into it
    # with a shared lock on this row, so nothing is added to the project between
    # the copy and the delete below (it would be deleted without being copied).
    if not conn.execute(text(f"SELECT id FROM {src}.projects WHERE id = :project FOR UPDATE"), params).first():
        raise LookupError(f"project {project_id} is not in {src_db}")
    if conn.execute(text(f"SELECT COUNT(*) FROM {src}.projects WHERE parent_id = :project"), params).scalar():
        raise ValueError("the project has subprojects; move them first")
    # A space has one project of a name (as the API enforces): the destination's projects are
    # locked, so none of this name appears there before the commit
    name = conn.execute(text(f"SELECT name FROM {src}.projects WHERE id = :project"), params).scalar()
    taken = [row.name for row in conn.execute(text(f"SELECT name FROM {dst}.projects FOR UPDATE"))]
    if any(other.strip().casefold() == name.strip().casefold() for other in taken):
        raise ValueError(f"the destination already has a project named {name!r}; rename one of them first")

    # Then its tasks. Rows that reference a task (labels, positions, comments)
    # need a shared lock on it to be inserted, so nothing can be attached to
    # these tasks either.
    conn.execute(text(f"SELECT id FROM {src}.tasks WHERE project_id = :project FOR UPDATE"), params).all()

    in_project = f"task_id IN (SELECT id FROM {src}.tasks WHERE project_id = :project)"
    moved = {}

    # The project arrives without its parent (which stays behind), at the end of the top level
    position = conn.execute(text(
        f"SELECT COALESCE(MAX(position) + 1, 0) FROM {dst}.projects WHERE parent_id IS NULL"
    )).scalar()
    moved["projects"] = _copy(
        conn, Project.__table__, src, dst, "id = :project", {**params, "position": position},
        replace={"parent_id": "NULL", "position": ":position"},
    )

    moved["sections"] = _copy(conn, Section.__table__, src, dst, "project_id = :project", params)
    # A move is a change of every task in it, made by nobody in particular: this tool runs on the server
    by, by_params = _changed_by(MAINTENANCE)
    moved["tasks"] = _copy(
        conn, Task.__table__, src, dst, "project_id = :project", {**params, **by_params},
        replace={**by, **_status_there(src, dst)},
    )
    moved["task_positions"] = _copy(conn, TaskPosition.__table__, src, dst, in_project, params)
    moved["task_comments"] = _copy(conn, TaskComment.__table__, src, dst, in_project, params)
    moved["task_labels"] = _carry_labels(conn, src, dst, in_project, params, own_project=project_id, dst_project=project_id)

    for table in (task_labels, TaskPosition.__table__, TaskComment.__table__):
        conn.execute(text(f"DELETE FROM {src}.`{table.name}` WHERE {in_project}"), params)
    conn.execute(text(f"DELETE FROM {src}.tasks WHERE project_id = :project"), params)
    conn.execute(text(f"DELETE FROM {src}.sections WHERE project_id = :project"), params)
    conn.execute(text(f"DELETE FROM {src}.labels WHERE project_id = :project"), params)
    conn.execute(text(f"DELETE FROM {src}.projects WHERE id = :project"), params)
    return moved


def move_task(
    conn: Connection,
    src_db: str,
    dst_db: str,
    task_id: str,
    project_id: str | None,
    actor: dict | None = None,
) -> None:
    """Move one task to another space, into `project_id` there (None: its Inbox). The caller owns the transaction.

    The task keeps its id, labels (matched by name in the destination, created
    there when missing), comments and its place in the Ongoing lane. It
    leaves its section, and goes to the end of the destination project's order.

    This must be the first thing the transaction reads: the task is read
    here, locked, and what follows (the task itself, the labels of the
    destination) is then read as it is after the lock was given, not as it
    was when some earlier statement took the transaction's snapshot.

    Raises LookupError if the task is no longer in the source: another request
    moved or deleted it (a soft-deleted task does not move either).

    The task arrives at its next version, changed by `actor` (the keys of
    `attribution.actor_of`).

    Unlike `move_project` this runs on a request, on the user's own connection:
    the user's MySQL account must have rights on both databases, which is what
    being a member of both spaces means.
    """
    src, dst = _ident(src_db), _ident(dst_db)
    params = {"task": task_id}

    # Lock the task: nothing can be attached to it between the copy and the delete below
    # The lock also decides whether it is deleted: a delete that got here first is seen
    locked = conn.execute(text(
        f"SELECT id FROM {src}.tasks WHERE id = :task AND COALESCE(deleted, 0) = 0 FOR UPDATE"
    ), params).first()
    if not locked:
        raise LookupError(f"task {task_id} is not in {src_db}")

    by, by_params = _changed_by(actor or MAINTENANCE)
    _copy(
        conn, Task.__table__, src, dst, "id = :task", {**params, **by_params, "project": project_id},
        replace={**by, **_status_there(src, dst), "project_id": ":project", "section_id": "NULL"},
    )
    _carry_labels(conn, src, dst, "task_id = :task", params, dst_project=project_id)

    _copy(conn, TaskComment.__table__, src, dst, "task_id = :task", params)
    _copy(conn, TaskPosition.__table__, src, dst, "task_id = :task AND context_type = 'ongoing'", params)

    # At the end of the project it arrives in
    context = {"type": "project", "key": project_id or "inbox"}
    position = conn.execute(text(
        f"SELECT COALESCE(MAX(position) + 1, 0) FROM {dst}.task_positions "
        "WHERE context_type = :type AND context_key = :key"
    ), context).scalar()
    conn.execute(text(
        f"INSERT INTO {dst}.task_positions (id, task_id, context_type, context_key, position, created_at, updated_at) "
        "VALUES (:id, :task, :type, :key, :position, :now, :now)"
    ), {**params, **context, "id": str(uuid.uuid4()), "position": position, "now": utcnow()})

    for table in (task_labels, TaskPosition.__table__, TaskComment.__table__):
        conn.execute(text(f"DELETE FROM {src}.`{table.name}` WHERE task_id = :task"), params)
    conn.execute(text(f"DELETE FROM {src}.tasks WHERE id = :task"), params)


def main() -> None:
    from .database import ControlSession, admin_engine
    from .models import Space

    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--from-space", required=True, help="id or name of the space the project is in")
    parser.add_argument("--to-space", required=True, help="id or name of the destination space")
    parser.add_argument("--project", required=True, action="append", help="id or name of a project; may be repeated")
    args = parser.parse_args()

    with ControlSession() as control:
        def space(value: str) -> Space:
            matches = [s for s in control.query(Space) if value in (s.id, s.name)]
            if len(matches) != 1:
                parser.error(f"{len(matches)} spaces match {value!r}")
            return matches[0]
        source, destination = space(args.from_space), space(args.to_space)

        with admin_engine.begin() as conn:
            for value in args.project:
                ids = [row[0] for row in conn.execute(text(
                    f"SELECT id FROM {_ident(source.db_name)}.projects WHERE id = :value OR name = :value"
                ), {"value": value})]
                if len(ids) != 1:
                    parser.error(f"{len(ids)} projects match {value!r} in {source.name}")
                print(f"{value}: {move_project(conn, source.db_name, destination.db_name, ids[0])}")


if __name__ == "__main__":
    main()
