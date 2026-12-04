"""Shared test setup: an isolated SQLite database and an authenticated user.

The real databases (MySQL) are never touched here. One in-memory SQLite database
stands in for the control database and for every space: the control dependency
is overridden, `spaces.space_session` returns a SQLite session, and the
provisioner (which creates MySQL databases, accounts and grants) is replaced by
a fake that records what it was asked to do. The lifespan hook does not run
because the TestClient is not used as a context manager.

What only MySQL can show - that one user's account cannot read another user's
space - is tested in test_mysql_spaces.py against the local MySQL container.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from theself import spaces
from theself.auth import get_principal
from theself.config import settings
from theself.database import get_control_db
from theself.main import app
from theself.models import Base, ControlBase, Membership, Space, User
from theself.models.control import OWNER, PERSONAL
from theself.principal import Principal

# The real ones, for the tests that run against MySQL
REAL_PROVISIONER = spaces.provisioner
REAL_SPACE_SESSION = spaces.space_session

engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

TEST_USER_EMAIL = "user@example.com"


class FakeProvisioner:
    """Records provisioning calls instead of touching MySQL."""

    def __init__(self):
        self.calls: list[tuple] = []
        # agent accounts as MySQL would hold them: name -> {database: privileges}
        self.accounts: dict[str, dict[str, str]] = {}

    def create_database(self, db_name):
        self.calls.append(("create_database", db_name))

    def migrate_space(self, db_name):
        self.calls.append(("migrate_space", db_name))

    def seed_first_project(self, space, user):
        self.calls.append(("seed_first_project", user.email, space.name))

    def ensure_db_user(self, user):
        self.calls.append(("ensure_db_user", user.email))

    def grant(self, user, space):
        self.calls.append(("grant", user.email, space.name))

    def revoke(self, user, space):
        self.calls.append(("revoke", user.email, space.name))

    def create_agent_account(self, grant):
        self.calls.append(("create_agent_account", grant.db_user))
        self.accounts.setdefault(grant.db_user, {})

    def grant_agent_account(self, grant, space):
        self.calls.append(("grant_agent_account", grant.db_user, space.name, spaces.grant_privileges(grant)))
        self.accounts[grant.db_user] = {space.db_name: spaces.grant_privileges(grant)}

    def drop_agent_account(self, db_user):
        self.calls.append(("drop_agent_account", db_user))
        self.accounts.pop(db_user, None)

    def agent_accounts(self):
        return {name: dict(held) for name, held in self.accounts.items()}


class CurrentUser:
    """Who the requests are made as; tests switch it with `as_user`."""

    email = TEST_USER_EMAIL


def _override_get_control_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


def _override_get_principal():
    db = TestingSessionLocal()
    try:
        user = db.query(User).filter(User.email == CurrentUser.email).first()
        db.expunge(user)
        return Principal.of_user(user)
    finally:
        db.close()


def _sqlite_space_session(who, space):
    principal = who if isinstance(who, Principal) else Principal.of_user(who)
    session = TestingSessionLocal()
    session.info["space_id"] = space.id
    session.info["db_name"] = space.db_name
    session.info.update(spaces.session_info(principal))
    return session


def add_user(email: str, name: str = "Test User") -> None:
    """A user with a personal space, as sign-up leaves them."""
    db = TestingSessionLocal()
    user = User(email=email, name=name)
    space = Space(name="Personal", kind=PERSONAL, db_name="personal" + email.split("@")[0])
    db.add_all([user, space])
    db.flush()
    db.add(Membership(user_id=user.id, space_id=space.id, role=OWNER))
    db.commit()
    db.close()


@pytest.fixture(autouse=True)
def setup_database(monkeypatch):
    ControlBase.metadata.create_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    add_user(TEST_USER_EMAIL)

    monkeypatch.setattr(spaces, "provisioner", FakeProvisioner())
    monkeypatch.setattr(spaces, "space_session", _sqlite_space_session)
    monkeypatch.setattr(CurrentUser, "email", TEST_USER_EMAIL)
    monkeypatch.setattr(settings, "allowed_email", "")
    app.dependency_overrides[get_control_db] = _override_get_control_db
    app.dependency_overrides[get_principal] = _override_get_principal
    yield
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    ControlBase.metadata.drop_all(bind=engine)


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def db():
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def user(db):
    return db.query(User).filter(User.email == TEST_USER_EMAIL).first()


@pytest.fixture
def as_user(monkeypatch):
    """Make the following requests as another (existing) user."""
    def switch(email: str) -> None:
        monkeypatch.setattr(CurrentUser, "email", email)
    return switch


@pytest.fixture
def real_auth():
    """Requests are authenticated for real: by a session token (JWT) or an agent token, as in production.

    Without this fixture every request is made as `CurrentUser`, whatever it carries.
    """
    app.dependency_overrides.pop(get_principal)


@pytest.fixture
def provisioner():
    return spaces.provisioner
