"""Spaces: one MySQL database per space, one MySQL account per user.

A user's requests run as that user's own MySQL account, which is granted only
the databases of the spaces the user is a member of. MySQL itself therefore
refuses anything outside them, whatever the application code asks for.

An agent's grant for one space has an account of its own, with rights on that
space's database only (and only SELECT when the grant is read-only).

- `provisioner` creates databases, accounts and grants with the admin account.
- `space_session` opens a session on a space as a given user.
- `init_db` brings the control database and every space database up to date.
"""
import hashlib
import hmac
import logging
import re
import threading
import uuid
from collections import OrderedDict

from sqlalchemy import create_engine, func, insert, inspect, select, text, update
from sqlalchemy.engine import Connection, Engine, make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from . import first_project
from .config import settings
from .database import ControlSession, admin_engine, control_engine
from .models import AgentGrant, Base, ControlBase, Membership, SchemaVersion, Space, Status, User
from .models.label import DEFAULT_LABELS, Label
from .models.status import DEFAULT_STATUSES
from .models.task import POSITIONS_CONTEXT_INDEX
from .models.control import GRANT_ACTIVE, GRANT_PROVISIONING, GRANT_REVOKED, GRANT_REVOKING, ORGANIZATION, OWNER, PERSONAL
from .principal import Principal
from .timeutil import utcnow

logger = logging.getLogger(__name__)

# Version of the tables in `Base.metadata`. Raise it together with a function
# in MIGRATIONS (taking the connection, bound to the space, and the database
# name) that brings a database from the previous version to the new one.
#
# A step must be repeatable: the version is recorded after the step, and MySQL
# DDL cannot be rolled back, so a start that dies in between runs it again.
SCHEMA_VERSION = 8


def _column_names(conn: Connection, db_name: str, table: str) -> set[str]:
    return set(conn.execute(text(
        "SELECT COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = :db AND TABLE_NAME = :table"
    ), {"db": db_name, "table": table}).scalars())


def _migrate_to_2(conn: Connection, db_name: str) -> None:
    """Tasks get a version (for edits that must not overwrite each other) and who created and last changed them."""
    wanted = {
        "version": "INT NOT NULL DEFAULT 1",
        **{f"{when}_by_{what}": f"VARCHAR({length}) NULL"
           for when in ("created", "updated") for what, length in (("type", 20), ("id", 36), ("name", 255))},
    }
    existing = _column_names(conn, db_name, "tasks")
    missing = [f"ADD COLUMN `{name}` {definition}" for name, definition in wanted.items() if name not in existing]
    if missing:
        # One statement: all of the missing columns appear, or none
        conn.execute(text(f"ALTER TABLE {_ident(db_name)}.tasks {', '.join(missing)}"))


def _seed_statuses(conn: Connection, db_name: str) -> None:
    """Give a space the statuses it starts with, if it has none. (`conn` is bound to the space.)"""
    statuses = Status.__table__
    if conn.execute(select(func.count()).select_from(statuses)).scalar():
        return
    now = utcnow()
    conn.execute(insert(statuses), [
        {"id": str(uuid.uuid4()), "name": name, "color": color, "position": position, "created_at": now, "updated_at": now}
        for position, (name, color) in enumerate(DEFAULT_STATUSES)
    ])


def _seed_labels(conn: Connection) -> None:
    """Give a new space the labels it starts with, labels of the space. (`conn` is bound to the space.)"""
    labels = Label.__table__
    if conn.execute(select(func.count()).select_from(labels)).scalar():
        return
    now = utcnow()
    conn.execute(insert(labels), [
        {"id": str(uuid.uuid4()), "name": name, "color": color, "project_id": None, "created_at": now, "updated_at": now}
        for name, color in DEFAULT_LABELS
    ])


def _migrate_to_3(conn: Connection, db_name: str) -> None:
    """Tasks get an optional status, and the space the statuses it starts with (the table itself is from `create_all`).

    The foreign key of the new column is added by `_add_missing_constraints`,
    which does not stop the backend if it cannot: the application works without it.
    """
    if "status_id" not in _column_names(conn, db_name, "tasks"):
        conn.execute(text(f"ALTER TABLE {_ident(db_name)}.tasks ADD COLUMN `status_id` VARCHAR(36) NULL"))
    _seed_statuses(conn, db_name)


def _migrate_to_4(conn: Connection, db_name: str) -> None:
    """A label can belong to one project (and its subprojects) instead of the whole space.

    The labels there are stay labels of the space (NULL). The foreign key is
    added by `_add_missing_constraints`.
    """
    if "project_id" not in _column_names(conn, db_name, "labels"):
        conn.execute(text(f"ALTER TABLE {_ident(db_name)}.labels ADD COLUMN `project_id` VARCHAR(36) NULL"))


def _migrate_to_5(conn: Connection, db_name: str) -> None:
    """A project gets a description."""
    if "description" not in _column_names(conn, db_name, "projects"):
        conn.execute(text(f"ALTER TABLE {_ident(db_name)}.projects ADD COLUMN `description` TEXT NULL"))


def _migrate_to_6(conn: Connection, db_name: str) -> None:
    """The timer is gone, and with it the time tracked on tasks: its tables go, data and all."""
    db = _ident(db_name)
    for table in ("pomodoro_sessions", "pomodoro_settings"):
        conn.execute(text(f"DROP TABLE IF EXISTS {db}.`{table}`"))


def _index_names(conn: Connection, db_name: str, table: str) -> set[str]:
    return set(conn.execute(text(
        "SELECT INDEX_NAME FROM information_schema.STATISTICS WHERE TABLE_SCHEMA = :db AND TABLE_NAME = :table"
    ), {"db": db_name, "table": table}).scalars())


def _migrate_to_7(conn: Connection, db_name: str) -> None:
    """What nothing reads any more goes: the ordering of tasks by date and priority, the columns of the
    ClickUp sync and `triaged`, the table of priority names. Orderings get the index they are read by."""
    db = _ident(db_name)
    conn.execute(text(f"DELETE FROM {db}.task_positions WHERE context_type = 'date_priority'"))
    conn.execute(text(f"DROP TABLE IF EXISTS {db}.`priority_configs`"))
    gone = [name for name in ("triaged", "clickup_id", "last_synced_at") if name in _column_names(conn, db_name, "tasks")]
    if gone:
        # One statement: all of them go, or none. An index on a dropped column goes with it.
        conn.execute(text(f"ALTER TABLE {db}.tasks " + ", ".join(f"DROP COLUMN `{name}`" for name in gone)))
    if POSITIONS_CONTEXT_INDEX not in _index_names(conn, db_name, "task_positions"):
        conn.execute(text(
            f"CREATE INDEX `{POSITIONS_CONTEXT_INDEX}` ON {db}.task_positions (context_type, context_key, position)"
        ))


def _migrate_to_8(conn: Connection, db_name: str) -> None:
    """A task has one date, the day to work on it: the deadline, which no view read and the web app
    never showed, goes, with the days agents had put in it."""
    if "deadline" in _column_names(conn, db_name, "tasks"):
        conn.execute(text(f"ALTER TABLE {_ident(db_name)}.tasks DROP COLUMN `deadline`"))


MIGRATIONS: dict[int, callable] = {
    2: _migrate_to_2, 3: _migrate_to_3, 4: _migrate_to_4, 5: _migrate_to_5, 6: _migrate_to_6, 7: _migrate_to_7,
    8: _migrate_to_8,
}


def _foreign_key_exists(conn: Connection, db_name: str, table: str, column: str) -> bool:
    return bool(conn.execute(text(
        "SELECT COUNT(*) FROM information_schema.KEY_COLUMN_USAGE "
        "WHERE TABLE_SCHEMA = :db AND TABLE_NAME = :table AND COLUMN_NAME = :column AND REFERENCED_TABLE_NAME IS NOT NULL"
    ), {"db": db_name, "table": table, "column": column}).scalar())


def _add_missing_constraints(conn: Connection, db_name: str) -> None:
    """Constraints the models declare but a database created before them lacks.

    `create_all` adds missing tables, never a constraint to a table that
    exists. The adopted legacy database got `projects.parent_id` and
    `tasks.section_id` as plain columns, and `tasks.status_id` was added
    to every database by a schema step. Each step first makes the data fit, then adds the
    constraint. This runs on every start and does nothing once the constraints
    are there. A step that fails is logged and tried again on the next start:
    the application works without these constraints, as it did before, and
    must not refuse to start over them.
    """
    db = _ident(db_name)

    def step(what: str, statements: list[str]) -> None:
        try:
            for statement in statements:
                conn.execute(text(statement))
            conn.commit()
        except DBAPIError:
            conn.rollback()
            logger.exception("could not add %s in %s", what, db_name)

    if not _foreign_key_exists(conn, db_name, "projects", "parent_id"):
        step("projects.parent_id foreign key", [
            # a parent that no longer exists: the project becomes top-level
            f"UPDATE {db}.projects p LEFT JOIN {db}.projects parent ON parent.id = p.parent_id "
            "SET p.parent_id = NULL WHERE p.parent_id IS NOT NULL AND parent.id IS NULL",
            f"ALTER TABLE {db}.projects ADD CONSTRAINT fk_projects_parent FOREIGN KEY (parent_id) REFERENCES {db}.projects (id)",
        ])
    if not _foreign_key_exists(conn, db_name, "tasks", "section_id"):
        step("tasks.section_id foreign key", [
            # a section that no longer exists: the task stays in its project, outside sections
            f"UPDATE {db}.tasks t LEFT JOIN {db}.sections s ON s.id = t.section_id "
            "SET t.section_id = NULL WHERE t.section_id IS NOT NULL AND s.id IS NULL",
            f"ALTER TABLE {db}.tasks ADD CONSTRAINT fk_tasks_section FOREIGN KEY (section_id) REFERENCES {db}.sections (id)",
        ])
    if not _foreign_key_exists(conn, db_name, "tasks", "status_id"):
        step("tasks.status_id foreign key", [
            # a status that no longer exists: the task is left without one
            f"UPDATE {db}.tasks t LEFT JOIN {db}.statuses s ON s.id = t.status_id "
            "SET t.status_id = NULL WHERE t.status_id IS NOT NULL AND s.id IS NULL",
            f"ALTER TABLE {db}.tasks ADD CONSTRAINT fk_tasks_status FOREIGN KEY (status_id) "
            f"REFERENCES {db}.statuses (id) ON DELETE SET NULL",
        ])
    if not _foreign_key_exists(conn, db_name, "labels", "project_id"):
        step("labels.project_id foreign key", [
            # a label of a project that no longer exists is on no task that can be seen: it goes
            # (single-table deletes: an alias in a multi-table DELETE needs a default database, and there is none)
            f"DELETE FROM {db}.task_labels WHERE label_id IN (SELECT id FROM {db}.labels "
            f"WHERE project_id IS NOT NULL AND project_id NOT IN (SELECT id FROM {db}.projects))",
            f"DELETE FROM {db}.labels WHERE project_id IS NOT NULL AND project_id NOT IN (SELECT id FROM {db}.projects)",
            f"ALTER TABLE {db}.labels ADD CONSTRAINT fk_labels_project FOREIGN KEY (project_id) "
            f"REFERENCES {db}.projects (id) ON DELETE CASCADE",
        ])

CHARSET = "utf8mb4"
COLLATION = "utf8mb4_0900_ai_ci"
USER_PRIVILEGES = "SELECT, INSERT, UPDATE, DELETE"
READ_PRIVILEGES = "SELECT"
# MySQL accounts of agent grants are this prefix followed by hex digits, 31
# characters in all. Users' accounts start with "u" and the throwaway accounts
# of the MySQL tests with "t": the sweep of orphaned agent accounts
# (`agents.reconcile_grants`) must never match those.
AGENT_DB_USER_PREFIX = "a"
DB_USER_LENGTH = 31
MAX_USER_ENGINES = 100

_NAME = re.compile(r"^[A-Za-z0-9]+$")


def _ident(name: str) -> str:
    """Quote a database or account name. Names are generated here and contain letters and digits only.

    That also keeps `_` and `%` out of them: in GRANT those are wildcards in a
    database name, and a grant on one database would match others.
    """
    if not _NAME.match(name):
        raise ValueError(f"unsafe identifier: {name!r}")
    return f"`{name}`"


def _account(db_user: str) -> str:
    if not _NAME.match(db_user) or not re.match(r"^[A-Za-z0-9.%]+$", settings.db_user_host):
        raise ValueError("unsafe MySQL account")
    return f"'{db_user}'@'{settings.db_user_host}'"


def new_space_db_name() -> str:
    return "space" + uuid.uuid4().hex


def db_password(user_id: str) -> str:
    """Password of a user's MySQL account: derived from the master key, stored nowhere."""
    return hmac.new(settings.space_master_key.encode(), f"db-user:{user_id}".encode(), hashlib.sha256).hexdigest()[:32]


def new_agent_db_user() -> str:
    return AGENT_DB_USER_PREFIX + uuid.uuid4().hex[:DB_USER_LENGTH - len(AGENT_DB_USER_PREFIX)]


def grant_db_password(grant_id: str) -> str:
    """Password of the MySQL account of an agent grant: derived from the master key, stored nowhere."""
    return hmac.new(settings.space_master_key.encode(), f"db-grant:{grant_id}".encode(), hashlib.sha256).hexdigest()[:32]


def grant_privileges(grant: AgentGrant) -> str:
    return USER_PRIVILEGES if grant.can_write else READ_PRIVILEGES


def translated(bind: Engine | Connection, db_name: str | None):
    """`bind` with every space table resolved inside database `db_name`."""
    return bind.execution_options(schema_translate_map={None: db_name})


class Provisioner:
    """Everything that needs the admin account. Tests replace it with a fake."""

    def create_database(self, db_name: str) -> None:
        with admin_engine.begin() as conn:
            conn.execute(text(
                f"CREATE DATABASE IF NOT EXISTS {_ident(db_name)} CHARACTER SET {CHARSET} COLLATE {COLLATION}"
            ))

    def migrate_space(self, db_name: str) -> None:
        """Create missing tables and apply pending migrations in one space database."""
        versions = SchemaVersion.__table__
        with admin_engine.connect() as raw:
            conn = translated(raw, db_name)
            # Asked before `create_all`, which would make the answer "yes" for every database
            had_tables = bool(_column_names(raw, db_name, "tasks"))
            raw.commit()
            Base.metadata.create_all(conn)
            conn.commit()
            version = conn.execute(select(versions.c.version).where(versions.c.id == 1)).scalar()
            if version is None:
                # No version yet. A database that was empty got the current schema from
                # `create_all` just now. One that already had its tables is from before
                # versions were recorded here (or an earlier start died before recording
                # it): its tables may be old, so every step runs, and each is repeatable.
                version = 1 if had_tables else SCHEMA_VERSION
                if not had_tables:
                    # A new space: no migration step runs for it, so it gets its first statuses
                    # and labels here (an existing space keeps the ones it has)
                    _seed_statuses(conn, db_name)
                    _seed_labels(conn)
                conn.execute(insert(versions).values(id=1, version=version))
                conn.commit()
            while version < SCHEMA_VERSION:
                version += 1
                MIGRATIONS[version](conn, db_name)
                conn.execute(update(versions).where(versions.c.id == 1).values(version=version))
                # Per step: MySQL DDL cannot be rolled back, so a finished step must stay recorded
                conn.commit()
            _add_missing_constraints(raw, db_name)

    def seed_first_project(self, space: Space, user: User) -> None:
        """Put the sample project (`first_project`) into a new personal space."""
        with admin_space_session(space) as db:
            first_project.seed(db, user)
            db.commit()

    def ensure_db_user(self, user: User) -> None:
        """Create the user's MySQL account, or reset its password to the derived one."""
        account, password = _account(user.db_user), db_password(user.id)
        with admin_engine.begin() as conn:
            conn.execute(text(f"CREATE USER IF NOT EXISTS {account} IDENTIFIED BY '{password}'"))
            conn.execute(text(f"ALTER USER {account} IDENTIFIED BY '{password}'"))

    def grant(self, user: User, space: Space) -> None:
        with admin_engine.begin() as conn:
            conn.execute(text(f"GRANT {USER_PRIVILEGES} ON {_ident(space.db_name)}.* TO {_account(user.db_user)}"))

    def revoke(self, user: User, space: Space) -> None:
        with admin_engine.begin() as conn:
            self._revoke(conn, user.db_user, space.db_name)
        drop_engine(user.db_user)

    def _revoke(self, conn: Connection, db_user: str, db_name: str) -> None:
        try:
            conn.execute(text(f"REVOKE ALL PRIVILEGES ON {_ident(db_name)}.* FROM {_account(db_user)}"))
        except DBAPIError as error:
            if getattr(error.orig, "args", [None])[0] != 1141:  # ER_NONEXISTING_GRANT: nothing to revoke
                raise

    def granted_databases(self, user: User) -> set[str]:
        with admin_engine.connect() as conn:
            rows = conn.execute(
                text("SELECT Db FROM mysql.db WHERE User = :user AND Host = :host"),
                {"user": user.db_user, "host": settings.db_user_host},
            )
            return {row[0] for row in rows}

    def reconcile(self, control: Session) -> None:
        """Make accounts and grants match the memberships table (the source of truth)."""
        spaces = {space.id: space for space in control.query(Space)}
        for user in control.query(User):
            self.ensure_db_user(user)
            wanted = {
                spaces[m.space_id].db_name
                for m in control.query(Membership).filter(Membership.user_id == user.id)
            }
            granted = self.granted_databases(user)
            with admin_engine.begin() as conn:
                for db_name in granted - wanted:
                    logger.warning("revoking stale grant on %s from %s", db_name, user.db_user)
                    self._revoke(conn, user.db_user, db_name)
                for db_name in wanted:
                    conn.execute(text(f"GRANT {USER_PRIVILEGES} ON {_ident(db_name)}.* TO {_account(user.db_user)}"))
            if granted - wanted:
                drop_engine(user.db_user)

    # --- accounts of agent grants (one per grant for one space) ---

    def create_agent_account(self, grant: AgentGrant) -> None:
        """Create the grant's MySQL account, or reset its password to the derived one. It has no rights yet."""
        account, password = _account(grant.db_user), grant_db_password(grant.id)
        with admin_engine.begin() as conn:
            conn.execute(text(f"CREATE USER IF NOT EXISTS {account} IDENTIFIED BY '{password}'"))
            conn.execute(text(f"ALTER USER {account} IDENTIFIED BY '{password}'"))

    def grant_agent_account(self, grant: AgentGrant, space: Space) -> None:
        """Give the grant's account its rights on the space, and take away any others it has."""
        account = _account(grant.db_user)
        with admin_engine.begin() as conn:
            conn.execute(text(f"REVOKE ALL PRIVILEGES, GRANT OPTION FROM {account}"))
            conn.execute(text(f"GRANT {grant_privileges(grant)} ON {_ident(space.db_name)}.* TO {account}"))

    def drop_agent_account(self, db_user: str) -> None:
        """Take every right from an agent account and drop it. Does nothing if it does not exist.

        The rights go first: DROP USER does not end sessions that are open, and
        a session without rights is refused on its next statement.
        """
        account = _account(db_user)
        with admin_engine.begin() as conn:
            exists = conn.execute(
                text("SELECT COUNT(*) FROM mysql.user WHERE User = :user AND Host = :host"),
                {"user": db_user, "host": settings.db_user_host},
            ).scalar()
            if exists:
                conn.execute(text(f"REVOKE ALL PRIVILEGES, GRANT OPTION FROM {account}"))
                conn.execute(text(f"DROP USER IF EXISTS {account}"))
        drop_engine(db_user)

    def agent_accounts(self) -> dict[str, dict[str, str]]:
        """Every agent account MySQL has: name -> {database: privileges it holds there}."""
        pattern = f"^{AGENT_DB_USER_PREFIX}[0-9a-f]{{{DB_USER_LENGTH - len(AGENT_DB_USER_PREFIX)}}}$"
        parameters = {"host": settings.db_user_host, "pattern": pattern}
        with admin_engine.connect() as conn:
            accounts: dict[str, dict[str, str]] = {
                row[0]: {} for row in conn.execute(
                    text("SELECT User FROM mysql.user WHERE Host = :host AND User REGEXP :pattern"), parameters
                )
            }
            rows = conn.execute(text(
                "SELECT User, Db, Select_priv, Insert_priv, Update_priv, Delete_priv "
                "FROM mysql.db WHERE Host = :host AND User REGEXP :pattern"
            ), parameters)
            for name, db_name, *flags in rows:
                held = [privilege for privilege, flag in zip(("SELECT", "INSERT", "UPDATE", "DELETE"), flags) if flag == "Y"]
                accounts.setdefault(name, {})[db_name] = ", ".join(held)
        return accounts


provisioner = Provisioner()


# --- sessions --------------------------------------------------------------

_engines: "OrderedDict[str, Engine]" = OrderedDict()
_engines_lock = threading.Lock()


def _engine(db_user: str, password: str) -> Engine:
    """Connection pool of one MySQL account, kept by account name (least recently used ones are closed)."""
    with _engines_lock:
        engine = _engines.get(db_user)
        if engine is not None:
            _engines.move_to_end(db_user)
            return engine
        url = make_url(settings.admin_database_url).set(username=db_user, password=password, database=None)
        engine = create_engine(url, pool_size=2, max_overflow=3, pool_pre_ping=True, pool_recycle=1800)
        _engines[db_user] = engine
        while len(_engines) > MAX_USER_ENGINES:
            _, evicted = _engines.popitem(last=False)
            evicted.dispose()
        return engine


def user_engine(user: User) -> Engine:
    """Connection pool of a user's MySQL account."""
    return _engine(user.db_user, db_password(user.id))


def drop_engine(db_user: str) -> None:
    """Close the pooled connections of a MySQL account, e.g. after its rights were revoked.

    A connection a request is using at this moment is not closed: that request
    finishes or is refused by MySQL, and the connection is discarded after it.
    """
    with _engines_lock:
        engine = _engines.pop(db_user, None)
    if engine is not None:
        engine.dispose()


def _session(bind, space: Space) -> Session:
    session = Session(bind=translated(bind, space.db_name), autocommit=False, autoflush=False)
    session.info["space_id"] = space.id
    session.info["db_name"] = space.db_name
    return session


def space_session(who: "Principal | User", space: Space) -> Session:
    """A session on `space`: as the user's MySQL account, or as the account of an agent's grant for that space.

    `session.info` says who is acting: `user_id` (the person, or the owner of
    the grant: time spent is theirs) and `actor_type`, `actor_id`, `actor_name`.
    """
    principal = who if isinstance(who, Principal) else Principal.of_user(who)
    grant = principal.grant
    if grant is not None and grant.db_user:
        if grant.space_id != space.id:
            raise PermissionError("this grant is for another space")
        engine = _engine(grant.db_user, grant_db_password(grant.id))
    else:
        engine = user_engine(principal.user)
    session = _session(engine, space)
    session.info.update(session_info(principal))
    return session


def session_info(principal: Principal) -> dict:
    return {
        "user_id": principal.user.id,
        "actor_type": principal.actor_type,
        "actor_id": principal.actor_id,
        "actor_name": principal.actor_name,
    }


def admin_space_session(space: Space) -> Session:
    """A session on `space` with the admin account: for the scheduler and maintenance, never for a request."""
    return _session(admin_engine, space)


def space_id_of(obj) -> str | None:
    """Id of the space a loaded row belongs to."""
    session = inspect(obj).session
    return session.info.get("space_id") if session is not None else None


# --- creating spaces -------------------------------------------------------

def create_space(control: Session, owner: User, name: str, kind: str) -> Space:
    """Create a space with its database and make `owner` its owner. Commits."""
    space = Space(name=name, kind=kind, db_name=new_space_db_name())
    provisioner.create_database(space.db_name)
    provisioner.migrate_space(space.db_name)
    control.add(space)
    control.flush()
    add_member(control, owner, space, OWNER)
    return space


def lock_space(control: Session, space_id: str) -> Space | None:
    """Lock a space row until the transaction ends.

    Everything that changes who is a member of a space, and with it the MySQL
    grants, takes this lock first: an addition and a removal of the same person
    then run one after the other, never interleaved.
    """
    return control.query(Space).filter(Space.id == space_id).with_for_update().first()


def add_member(control: Session, user: User, space: Space, role: str) -> bool:
    """Make `user` a member of `space` and give the user's MySQL account its rights there.

    Returns False, without committing, if the user is a member already.
    Otherwise commits. The grant is made before the commit, under the lock on
    the space: if it fails nothing is committed, and a membership never exists
    without its grant.
    """
    user_id, space_id = user.id, space.id
    lock_space(control, space_id)
    # A locking read: it sees memberships committed after this transaction started
    if control.query(Membership.id).filter(
        Membership.user_id == user_id, Membership.space_id == space_id
    ).with_for_update().first():
        return False
    control.add(Membership(user_id=user_id, space_id=space_id, role=role))
    control.flush()
    try:
        provisioner.ensure_db_user(user)
        provisioner.grant(user, space)
        control.commit()
    except Exception:
        control.rollback()
        try:
            provisioner.revoke(user, space)
        except Exception:
            logger.exception("could not undo the grant on %s for user %s", space_id, user_id)
        raise
    return True


def remove_member(control: Session, user: User, space: Space, membership: Membership) -> None:
    """Remove a membership and the rights that came with it. Commits.

    The caller holds `lock_space`. The rights are revoked before the commit: if
    that fails the membership stays, and the removal can be tried again.

    The agent grants the user issued for this space go with the membership:
    otherwise a removed member would keep access through a token. Their MySQL
    accounts are dropped before the commit as well, and before the user's own
    rights are touched: whatever fails, the rollback leaves the grants active
    and `agents.reconcile_grants` gives them their accounts back within a
    minute, while the user's rights are only revoked as the last step (nothing
    restores those before the next start).
    """
    grants = control.query(AgentGrant).filter(
        AgentGrant.user_id == user.id, AgentGrant.space_id == space.id,
        AgentGrant.status.in_([GRANT_PROVISIONING, GRANT_ACTIVE, GRANT_REVOKING]),
    ).with_for_update().all()
    now = utcnow()
    for grant in grants:
        grant.status, grant.revoked_at = GRANT_REVOKING, grant.revoked_at or now
    control.delete(membership)
    control.flush()
    try:
        for grant in grants:
            if grant.db_user:
                provisioner.drop_agent_account(grant.db_user)
            grant.status = GRANT_REVOKED
        provisioner.revoke(user, space)
    except Exception:
        control.rollback()
        raise
    try:
        control.commit()
    except Exception:
        control.rollback()
        # The membership stays, so its rights must too
        try:
            provisioner.grant(user, space)
        except Exception:
            logger.exception("could not give %s its rights on %s back after a failed removal", user.id, space.id)
        raise


def personal_space(control: Session, user: User, lock: bool = False) -> Space | None:
    query = control.query(Space).join(Membership, Membership.space_id == Space.id).filter(
        Membership.user_id == user.id, Space.kind == PERSONAL
    ).order_by(Space.created_at, Space.id)
    return (query.with_for_update() if lock else query).first()


def ensure_personal_space(control: Session, user: User) -> Space:
    """The user's personal space, created on the first sign-in.

    Two sign-ins of a new user at the same moment must not create two: the
    user row is locked, and the space is looked up with a locking read, which
    sees what the other sign-in committed while this one waited.
    """
    control.query(User.id).filter(User.id == user.id).with_for_update().first()
    space = personal_space(control, user, lock=True)
    if space:
        control.commit()
        return space
    space = create_space(control, user, "Personal", PERSONAL)
    try:
        provisioner.seed_first_project(space, user)
    except Exception:
        # The space is there and works without the sample project: signing up must not fail over it
        logger.exception("could not add the first project to the personal space of %s", user.id)
    return space


def space_of_member(control: Session, user: User, space_id: str) -> Space | None:
    """The space `space_id`, if `user` is a member of it. A space of others is as absent as one that does not exist."""
    return control.query(Space).join(Membership, Membership.space_id == Space.id).filter(
        Space.id == space_id, Membership.user_id == user.id
    ).first()


def user_spaces(control: Session, user: User) -> list[tuple[Space, str]]:
    """The user's spaces with the user's role in each: the personal space first, then organizations by name."""
    rows = control.query(Space, Membership.role).join(Membership, Membership.space_id == Space.id).filter(
        Membership.user_id == user.id
    ).all()
    return sorted(rows, key=lambda row: (row[0].kind != PERSONAL, row[0].name.lower(), row[0].id))


# --- startup ---------------------------------------------------------------

def _legacy_users_table_exists() -> bool:
    with admin_engine.connect() as conn:
        return bool(conn.execute(
            text("SELECT COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA = :db AND TABLE_NAME = 'users'"),
            {"db": settings.legacy_database},
        ).scalar())


def _adopt_legacy_database(control: Session) -> None:
    """First start after the move to spaces: the old single database becomes its user's personal space.

    The user is copied to the control database and the space is registered;
    the data stays where it is. `_detach_legacy_users` then finishes the job.
    """
    legacy = settings.legacy_database
    if not _legacy_users_table_exists():
        return
    with admin_engine.connect() as conn:
        legacy_users = conn.execute(text(
            f"SELECT id, email, name, picture, token_version, created_at, updated_at FROM {_ident(legacy)}.users"
        )).all()
    if not legacy_users:
        return
    if len(legacy_users) > 1:
        # Every member of a space sees all of it. Rows of several users in one
        # database would become visible to whoever got the space.
        raise RuntimeError(
            f"database {legacy} holds the data of {len(legacy_users)} users; "
            "it cannot become one personal space. Split it by user_id first."
        )

    # Column additions of the time before spaces, for a database restored from an old dump
    from .migrate_project_parent import migrate as add_project_parent
    from .migrate_task_section import migrate as add_task_section
    from .migrate_task_someday import migrate as add_task_someday
    legacy_engine = create_engine(make_url(settings.admin_database_url).set(database=legacy))
    try:
        for step in (add_task_someday, add_project_parent, add_task_section):
            step(legacy_engine)
    finally:
        legacy_engine.dispose()

    logger.warning("adopting database %s as a personal space", legacy)
    row = legacy_users[0]
    owner = User(
        id=row.id, email=row.email.lower(), name=row.name, picture=row.picture,
        token_version=row.token_version, created_at=row.created_at, updated_at=row.updated_at,
    )
    space = Space(name="Personal", kind=PERSONAL, db_name=legacy)
    control.add_all([owner, space])
    control.flush()
    control.add(Membership(user_id=owner.id, space_id=space.id, role=OWNER))
    control.commit()


def _detach_legacy_users(control: Session) -> None:
    """Second half of the adoption: the adopted database stops being special.

    Runs on every start while the old `users` table is still there, so an
    adoption interrupted half-way is finished by the next start. The table is
    dropped last: it is what tells that there is still work to do, and by then
    its rows are safely in the control database.
    """
    legacy = settings.legacy_database
    if not control.query(Space).filter(Space.db_name == legacy).first() or not _legacy_users_table_exists():
        return
    with admin_engine.begin() as conn:
        # Users now live in the control database: drop the foreign keys to the old table
        foreign_keys = conn.execute(text(
            "SELECT TABLE_NAME, CONSTRAINT_NAME FROM information_schema.KEY_COLUMN_USAGE "
            "WHERE TABLE_SCHEMA = :db AND REFERENCED_TABLE_SCHEMA = :db AND REFERENCED_TABLE_NAME = 'users'"
        ), {"db": legacy}).all()
        for table, constraint in foreign_keys:
            conn.execute(text(f"ALTER TABLE {_ident(legacy)}.`{table}` DROP FOREIGN KEY `{constraint}`"))
        # New tables must get the collation of the existing ones, or foreign keys between them are rejected
        collation = conn.execute(text(
            "SELECT TABLE_COLLATION FROM information_schema.TABLES WHERE TABLE_SCHEMA = :db AND TABLE_NAME = 'tasks'"
        ), {"db": legacy}).scalar() or COLLATION
        conn.execute(text(
            f"ALTER DATABASE {_ident(legacy)} CHARACTER SET {collation.split('_')[0]} COLLATE {collation}"
        ))
        # The control account used to own this database; from now on only its user's account may read it
        control_url = make_url(settings.control_database_url)
        provisioner._revoke(conn, control_url.username, legacy)
        conn.execute(text(f"DROP TABLE {_ident(legacy)}.users"))


def _migrate_control() -> None:
    """Columns added to the control database after its first version (`create_all` only creates missing tables)."""
    with control_engine.begin() as conn:
        columns = {column["name"] for column in inspect(conn).get_columns("users")}
        if "google_sub" not in columns:
            conn.execute(text("ALTER TABLE users ADD COLUMN google_sub VARCHAR(255) NULL"))
            conn.execute(text("CREATE UNIQUE INDEX uq_users_google_sub ON users (google_sub)"))
        if "timezone" not in columns:
            conn.execute(text("ALTER TABLE users ADD COLUMN timezone VARCHAR(64) NULL"))
        if "role" not in {column["name"] for column in inspect(conn).get_columns("invitations")}:
            conn.execute(text("ALTER TABLE invitations ADD COLUMN role VARCHAR(20) NOT NULL DEFAULT 'member'"))
        # Left by a short-lived installation-wide administrator role; roles belong to organizations
        if "is_admin" in columns:
            conn.execute(text("ALTER TABLE users DROP COLUMN is_admin"))
        conn.execute(text("DROP TABLE IF EXISTS app_invitations"))


def init_db() -> None:
    """Bring the control database and every space database up to date. Idempotent; runs on every start."""
    control_url = make_url(settings.control_database_url)
    with admin_engine.begin() as conn:
        conn.execute(text(
            f"CREATE DATABASE IF NOT EXISTS {_ident(control_url.database)} CHARACTER SET {CHARSET} COLLATE {COLLATION}"
        ))
        conn.execute(text(
            f"GRANT ALL PRIVILEGES ON {_ident(control_url.database)}.* TO {_account(control_url.username)}"
        ))
    ControlBase.metadata.create_all(bind=control_engine)
    _migrate_control()

    with ControlSession() as control:
        if control.query(Space).count() == 0:
            _adopt_legacy_database(control)
        _detach_legacy_users(control)
        for space in control.query(Space):
            provisioner.migrate_space(space.db_name)
        provisioner.reconcile(control)
        from .agents import reconcile_grants  # agents imports this module
        reconcile_grants(control, full=True)


__all__ = [
    "ORGANIZATION", "PERSONAL", "provisioner", "space_session", "admin_space_session", "space_id_of",
    "create_space", "add_member", "remove_member", "lock_space", "ensure_personal_space", "personal_space", "user_spaces", "init_db", "drop_engine",
]
