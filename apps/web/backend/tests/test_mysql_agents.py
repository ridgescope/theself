"""What only MySQL can show about agent grants: the grant's own account reaches one space and nothing else.

Like test_mysql_spaces.py these use the local MySQL container through the
admin account and are skipped without it. The control database is SQLite
(conftest), except where two transactions must really block each other.

Agent accounts made here carry a prefix of their own: the development backend
shares this MySQL server and sweeps the accounts with the real prefix that it
knows no grant for.
"""
import threading
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

from theself import agents, spaces
from theself.config import settings
from theself.database import admin_engine
from theself.models import AgentCredential, AgentGrant, ControlBase, Membership, Project, Space, User
from theself.models.control import GRANT_PROVISIONING, GRANT_REVOKED, GRANT_REVOKING, MEMBER, OWNER
from theself.principal import Principal
from theself.timeutil import utcnow

from test_mysql_spaces import mysql, pytestmark  # noqa: F401  (the fixture, and the skip without MySQL)

DENIED = (1142, 1044, 1045)  # command denied on the table; access denied to the database; access denied to the account


@pytest.fixture
def world(mysql, db, monkeypatch):
    """Users and spaces that exist both in MySQL and in the control database, and grants on them."""
    prefix = "x" + uuid.uuid4().hex[:5]
    monkeypatch.setattr(spaces, "AGENT_DB_USER_PREFIX", prefix)

    class World:
        def user(self) -> User:
            user = mysql.user()
            db.add(user)
            db.commit()
            return user

        def space(self, *members: User) -> Space:
            space = mysql.space(*members)
            db.add(space)
            db.add_all([Membership(user_id=member.id, space_id=space.id, role=OWNER) for member in members])
            db.commit()
            return space

        def grant(self, user: User, space: Space | None, **rights) -> AgentGrant:
            grant, _token = agents.issue_grant(db, user, "agent", space, **rights)
            return grant

        def session(self, grant: AgentGrant, space: Space):
            return spaces.space_session(Principal.of_grant(db.get(User, grant.user_id), grant), space)

        def accounts(self) -> dict:
            return spaces.provisioner.agent_accounts()

    yield World()

    for db_user in spaces.provisioner.agent_accounts():
        spaces.provisioner.drop_agent_account(db_user)


def _refused(run) -> bool:
    try:
        run()
    except DBAPIError as error:
        return error.orig.args[0] in DENIED
    return False


def test_grant_account_reads_and_writes_its_space_only(world):
    alice = world.user()
    org, personal = world.space(alice), world.space(alice)
    grant = world.grant(alice, org)

    assert world.accounts() == {grant.db_user: {org.db_name: "SELECT, INSERT, UPDATE, DELETE"}}
    with world.session(grant, org) as db:
        db.add(Project(name="by agent", position=0))
        db.commit()
        assert [project.name for project in db.query(Project)] == ["by agent"]

        # The owner is a member of `personal` too; the grant's account still is not let in
        for statement in (
            f"SELECT name FROM {personal.db_name}.projects",
            f"INSERT INTO {personal.db_name}.projects (id, name, position) VALUES ('x', 'planted', 0)",
            f"SELECT a.id FROM {org.db_name}.projects a JOIN {personal.db_name}.projects b ON 1 = 1",
            "SELECT User FROM mysql.user",
            f"DROP TABLE {org.db_name}.projects",
            f"ALTER TABLE {org.db_name}.projects ADD COLUMN x INT",
        ):
            # refused for lack of rights, not for any other reason (such as a statement that is wrong anyway)
            assert _refused(lambda: db.execute(text(statement))), statement
            db.rollback()

    # and the application refuses to open another space with it before MySQL does
    with pytest.raises(PermissionError):
        world.session(grant, personal)
    with spaces.space_session(alice, personal) as db:
        assert db.query(Project).count() == 0


def test_read_only_grant_cannot_write_at_the_database(world):
    alice = world.user()
    org = world.space(alice)
    grant = world.grant(alice, org, can_write=False)

    assert world.accounts() == {grant.db_user: {org.db_name: "SELECT"}}
    with world.session(grant, org) as db:
        assert db.query(Project).count() == 0
        for statement in (
            f"INSERT INTO {org.db_name}.projects (id, name, position) VALUES ('x', 'planted', 0)",
            f"UPDATE {org.db_name}.projects SET name = 'x'",
            f"DELETE FROM {org.db_name}.projects",
        ):
            assert _refused(lambda: db.execute(text(statement))), statement
            db.rollback()


def test_read_only_token_reads_everything_through_the_api(world, client, db, real_auth):
    """No listing writes on the way: a SELECT-only account serves every read."""
    alice = world.user()
    org = world.space(alice)
    with spaces.space_session(alice, org) as session:
        session.add(Project(name="P", position=0))
        session.commit()
    _grant, token = agents.issue_grant(db, alice, "reader", org, can_write=False)
    headers = {"Authorization": f"Bearer {token}"}

    for path in ("/tasks", "/tasks?completed=false", "/projects", "/sections", "/labels", "/search?q=x",
                 "/tasks/positions?context_type=project&context_key=inbox", "/spaces", "/auth/me"):
        response = client.get(f"/api/v1{path}", headers=headers)
        assert response.status_code == 200, (path, response.text)
    assert [project["name"] for project in client.get("/api/v1/projects", headers=headers).json()] == ["P"]
    assert client.post("/api/v1/projects", json={"name": "x"}, headers=headers).status_code == 403


def test_revoke_refuses_a_connection_that_is_already_open(world, db):
    alice = world.user()
    org = world.space(alice)
    grant = world.grant(alice, org)

    session = world.session(grant, org)
    try:
        assert session.query(Project).count() == 0  # the connection is taken and stays with this session
        agents.revoke_grant(db, grant.id)

        assert db.get(AgentGrant, grant.id).status == GRANT_REVOKED
        assert world.accounts() == {}
        assert _refused(lambda: session.execute(text(f"SELECT COUNT(*) FROM {org.db_name}.projects")))
        session.rollback()
        assert _refused(lambda: session.execute(text(
            f"INSERT INTO {org.db_name}.projects (id, name, position) VALUES ('x', 'planted', 0)"
        )))
    finally:
        session.close()
    # and no new connection can be made
    assert _refused(lambda: world.session(grant, org).execute(text("SELECT 1")))


@pytest.mark.parametrize("step", ["create_agent_account", "grant_agent_account"])
def test_failure_after_a_step_of_issuing_leaves_no_account(world, db, monkeypatch, step):
    alice = world.user()
    org = world.space(alice)
    real = getattr(spaces.provisioner, step)

    def fail(*args):
        real(*args)
        raise RuntimeError("the connection broke after MySQL did it")
    monkeypatch.setattr(spaces.provisioner, step, fail)

    with pytest.raises(RuntimeError):
        world.grant(alice, org)
    assert world.accounts() == {} and db.query(AgentGrant).count() == 0 and db.query(AgentCredential).count() == 0


def test_crash_while_issuing_is_cleaned_up_by_the_reconciler(world, db, monkeypatch):
    """The process dies after CREATE USER: a PROVISIONING row and an account without rights are left."""
    alice = world.user()
    org = world.space(alice)

    monkeypatch.setattr(agents, "_activate", lambda control, grant_id: spaces.provisioner.create_agent_account(control.get(AgentGrant, grant_id)))
    grant = world.grant(alice, org)
    assert grant.status == GRANT_PROVISIONING and world.accounts() == {grant.db_user: {}}

    agents.reconcile_grants(db)  # an issue may still be running
    assert list(world.accounts()) == [grant.db_user]
    db.query(AgentGrant).update({"created_at": utcnow() - agents.PROVISIONING_GRACE * 2})
    db.commit()
    agents.reconcile_grants(db)
    assert world.accounts() == {} and db.query(AgentGrant).count() == 0 and db.query(AgentCredential).count() == 0


def test_failure_after_drop_user_is_finished_by_the_reconciler(world, db, monkeypatch):
    alice = world.user()
    org = world.space(alice)
    grant = world.grant(alice, org)
    real = spaces.provisioner.drop_agent_account

    def fail(db_user):
        real(db_user)
        raise RuntimeError("the connection broke after MySQL did it")
    with monkeypatch.context() as patch:
        patch.setattr(spaces.provisioner, "drop_agent_account", fail)
        with pytest.raises(RuntimeError):
            agents.revoke_grant(db, grant.id)
    db.rollback()
    assert db.get(AgentGrant, grant.id).status == GRANT_REVOKING and world.accounts() == {}

    agents.reconcile_grants(db)
    db.expire_all()
    assert db.get(AgentGrant, grant.id).status == GRANT_REVOKED


def test_reconciler_restores_what_is_missing_and_drops_what_is_nobodys(world, db):
    alice = world.user()
    org, other = world.space(alice), world.space(alice)
    writer, reader = world.grant(alice, org), world.grant(alice, org, can_write=False)
    orphan = spaces.new_agent_db_user()
    with admin_engine.begin() as conn:
        conn.execute(text(f"DROP USER {spaces._account(writer.db_user)}"))
        conn.execute(text(f"GRANT SELECT, INSERT ON {other.db_name}.* TO {spaces._account(reader.db_user)}"))
        conn.execute(text(f"GRANT DELETE ON {org.db_name}.* TO {spaces._account(reader.db_user)}"))
        conn.execute(text(f"CREATE USER {spaces._account(orphan)} IDENTIFIED BY 'x'"))
        conn.execute(text(f"GRANT SELECT ON {org.db_name}.* TO {spaces._account(orphan)}"))
    spaces.drop_engine(writer.db_user)

    agents.reconcile_grants(db)

    assert world.accounts() == {
        writer.db_user: {org.db_name: "SELECT, INSERT, UPDATE, DELETE"},
        reader.db_user: {org.db_name: "SELECT"},
    }
    with world.session(writer, org) as session:
        assert session.query(Project).count() == 0
    # the accounts of people (and the throwaway ones of these tests) are not agent accounts
    assert spaces.provisioner.granted_databases(alice) == {org.db_name, other.db_name}


def test_removed_member_loses_the_grant_account(world, db):
    alice, bob = world.user(), world.user()
    org = world.space(alice)
    assert spaces.add_member(db, bob, org, MEMBER)
    bobs, alices = world.grant(bob, org), world.grant(alice, org)

    membership = db.query(Membership).filter(Membership.user_id == bob.id, Membership.space_id == org.id).one()
    spaces.remove_member(db, bob, org, membership)

    assert world.accounts() == {alices.db_user: {org.db_name: "SELECT, INSERT, UPDATE, DELETE"}}
    assert db.get(AgentGrant, bobs.id).status == GRANT_REVOKED
    assert _refused(lambda: world.session(bobs, org).execute(text("SELECT 1")))


# --- with a control database in MySQL: two transactions that must wait for each other ---

@pytest.fixture
def mysql_control(mysql):
    name = "testcontrol" + uuid.uuid4().hex
    with admin_engine.begin() as conn:
        conn.execute(text(f"CREATE DATABASE {name} CHARACTER SET {spaces.CHARSET} COLLATE {spaces.COLLATION}"))
    engine = create_engine(make_url(settings.admin_database_url).set(database=name))
    ControlBase.metadata.create_all(engine)
    yield sessionmaker(bind=engine, autoflush=False)
    engine.dispose()
    with admin_engine.begin() as conn:
        conn.execute(text(f"DROP DATABASE {name}"))


def test_issue_waits_for_a_removal_in_progress_and_then_refuses(world, mysql, mysql_control):
    """Issuing a grant and removing its owner from the space at the same moment: the grant must not survive."""
    bob, space = mysql.user(), mysql.space()
    with mysql_control() as control:
        control.add_all([bob, space])
        control.flush()
        control.add(Membership(user_id=bob.id, space_id=space.id, role=MEMBER))
        control.commit()
        bob_id, space_id = bob.id, space.id

    removing, outcome = mysql_control(), {}
    spaces.lock_space(removing, space_id)  # the removal holds the space

    def issue():
        with mysql_control() as control:
            try:
                agents.issue_grant(control, control.get(User, bob_id), "agent", control.get(Space, space_id))
                outcome["result"] = "issued"
            except agents.NotAMember:
                outcome["result"] = "refused"

    thread = threading.Thread(target=issue)
    thread.start()
    thread.join(timeout=1)
    assert thread.is_alive(), "the issue did not wait for the lock on the space"

    membership = removing.query(Membership).filter(Membership.user_id == bob_id).one()
    spaces.remove_member(removing, removing.get(User, bob_id), removing.get(Space, space_id), membership)
    removing.close()
    thread.join(timeout=10)

    assert outcome == {"result": "refused"}
    with mysql_control() as control:
        assert control.query(AgentGrant).count() == 0
    assert world.accounts() == {}


def test_removal_waits_for_an_issue_in_progress_and_then_revokes_it(world, mysql, mysql_control, monkeypatch):
    bob, space = mysql.user(), mysql.space()
    with mysql_control() as control:
        control.add_all([bob, space])
        control.flush()
        control.add(Membership(user_id=bob.id, space_id=space.id, role=MEMBER))
        control.commit()
        bob_id, space_id = bob.id, space.id

    account_made, go_on = threading.Event(), threading.Event()
    real = spaces.provisioner.grant_agent_account

    def slow_grant(grant, space):
        real(grant, space)
        account_made.set()
        go_on.wait(timeout=10)
    monkeypatch.setattr(spaces.provisioner, "grant_agent_account", slow_grant)

    def issue():
        with mysql_control() as control:
            agents.issue_grant(control, control.get(User, bob_id), "agent", control.get(Space, space_id))

    def remove():
        with mysql_control() as control:
            spaces.lock_space(control, space_id)
            membership = control.query(Membership).filter(Membership.user_id == bob_id).with_for_update().one()
            spaces.remove_member(control, control.get(User, bob_id), control.get(Space, space_id), membership)

    issuing, removing = threading.Thread(target=issue), threading.Thread(target=remove)
    issuing.start()
    assert account_made.wait(timeout=10)
    removing.start()
    removing.join(timeout=1)
    assert removing.is_alive(), "the removal did not wait for the issue"
    go_on.set()
    issuing.join(timeout=10)
    removing.join(timeout=10)

    with mysql_control() as control:
        assert [grant.status for grant in control.query(AgentGrant)] == [GRANT_REVOKED]
        assert control.query(Membership).count() == 0
    assert world.accounts() == {}
