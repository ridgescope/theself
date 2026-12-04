"""Control-plane models: who the users are and which spaces they can open.

These tables live in the control database. The data a space holds (projects,
tasks, ...) lives in that space's own database and uses `Base` from `.base`.
"""
import uuid

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase

from ..timeutil import utcnow

PERSONAL = "personal"
ORGANIZATION = "organization"

OWNER = "owner"
MEMBER = "member"


class ControlBase(DeclarativeBase):
    pass


class ControlModel(ControlBase):
    __abstract__ = True

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)


def _new_db_user() -> str:
    # MySQL account names are at most 32 characters
    return "u" + uuid.uuid4().hex[:30]


class User(ControlModel):
    __tablename__ = "users"

    email = Column(String(255), unique=True, nullable=False, index=True)
    name = Column(String(255), nullable=True)
    picture = Column(String(500), nullable=True)
    # Google's stable id of the account (the `sub` claim). An email can be given
    # to another person; the account here stays with the Google account it was
    # created by. NULL until the first sign-in after this column was added.
    google_sub = Column(String(255), unique=True, nullable=True)
    token_version = Column(Integer, nullable=False, default=1)
    # IANA time zone of the user's calendar days ("today", "overdue"); NULL until chosen,
    # and then DEFAULT_TIMEZONE counts (`timeutil.zone_of`)
    timezone = Column(String(64), nullable=True)
    # The MySQL account this user's requests run as. It is granted exactly the
    # databases of the spaces the user is a member of.
    db_user = Column(String(32), unique=True, nullable=False, default=_new_db_user)


class Space(ControlModel):
    """A separate database of projects and tasks: one person's, or an organization's."""

    __tablename__ = "spaces"

    name = Column(String(255), nullable=False)
    kind = Column(String(20), nullable=False)  # PERSONAL or ORGANIZATION
    db_name = Column(String(64), unique=True, nullable=False)


class Membership(ControlModel):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("user_id", "space_id", name="uq_memberships_user_space"),)

    user_id = Column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    space_id = Column(String(36), ForeignKey("spaces.id"), nullable=False, index=True)
    # OWNER: an administrator of the space (manages its members). MEMBER: everyone else.
    role = Column(String(20), nullable=False)


class Invitation(ControlModel):
    """A person added to an organization by email before their first sign-in."""

    __tablename__ = "invitations"
    __table_args__ = (UniqueConstraint("space_id", "email", name="uq_invitations_space_email"),)

    space_id = Column(String(36), ForeignKey("spaces.id"), nullable=False, index=True)
    email = Column(String(255), nullable=False, index=True)
    invited_by = Column(String(36), ForeignKey("users.id"), nullable=False)
    # The role the person gets in the space on their first sign-in
    role = Column(String(20), nullable=False, default=MEMBER, server_default=MEMBER)


# How an agent grant came to be
GRANT_PERSONAL = "personal"  # issued by its owner in Settings (or by the CLI)
GRANT_OAUTH = "oauth"        # a consent given to an OAuth client

# Life of an agent grant. MySQL account statements commit on their own and are
# not part of a control-database transaction, so the state is kept explicitly:
# only ACTIVE authenticates, and `agents.reconcile_grants` finishes what a
# failure left in PROVISIONING or REVOKING.
GRANT_PROVISIONING = "provisioning"
GRANT_ACTIVE = "active"
GRANT_REVOKING = "revoking"
GRANT_REVOKED = "revoked"

CREDENTIAL_PERSONAL = "personal"
CREDENTIAL_ACCESS = "access"
CREDENTIAL_REFRESH = "refresh"


class AgentGrant(ControlModel):
    """An agent's access to the owner's data: the stable identity of one connected agent.

    Its id is the actor id recorded on what the agent creates and changes. A
    grant for one space has a MySQL account of its own with rights on that
    space's database only; a grant for all spaces works as its owner's account.
    """

    __tablename__ = "agent_grants"

    user_id = Column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    kind = Column(String(20), nullable=False, default=GRANT_PERSONAL)
    # NULL: every space of the owner
    space_id = Column(String(36), ForeignKey("spaces.id"), nullable=True, index=True)
    can_write = Column(Boolean, nullable=False, default=False)
    can_delete = Column(Boolean, nullable=False, default=False)
    # The MySQL account of a grant for one space; NULL for a grant for all spaces
    db_user = Column(String(32), unique=True, nullable=True)
    status = Column(String(20), nullable=False, default=GRANT_PROVISIONING, index=True)
    # For GRANT_OAUTH: the client and the resource address the consent was given for
    client_id = Column(String(255), nullable=True)
    resource = Column(String(500), nullable=True)
    expires_at = Column(DateTime, nullable=True)
    last_used_at = Column(DateTime, nullable=True)
    revoked_at = Column(DateTime, nullable=True)


class AgentCredential(ControlModel):
    """A secret presented in a request. Only its hash is stored."""

    __tablename__ = "agent_credentials"

    grant_id = Column(String(36), ForeignKey("agent_grants.id"), nullable=False, index=True)
    type = Column(String(20), nullable=False)
    # The first characters of the secret after "ts_": finds the row, and shows the owner which token it is
    prefix = Column(String(16), unique=True, nullable=False)
    secret_hash = Column(String(64), nullable=False)  # SHA-256 of the whole token, hex
    expires_at = Column(DateTime, nullable=True)
    revoked_at = Column(DateTime, nullable=True)
    # For CREDENTIAL_REFRESH: the credential that replaced this one
    replaced_by = Column(String(36), nullable=True)


class OAuthClient(ControlModel):
    """An OAuth client entered here by hand (the CLI of `oauth.py`).

    Clients that identify themselves with a metadata document (their client id
    is its address) are not stored: the document is read when they ask.
    """

    __tablename__ = "oauth_clients"

    client_id = Column(String(255), unique=True, nullable=False)
    name = Column(String(255), nullable=False)
    # The addresses a code may be sent back to, one per line; compared exactly
    redirect_uris = Column(Text, nullable=False)


# Life of an authorization request
OAUTH_PENDING = "pending"    # waits for the person's answer
OAUTH_APPROVED = "approved"  # a code was sent to the client
OAUTH_DENIED = "denied"
OAUTH_USED = "used"          # the code was exchanged for tokens
OAUTH_REPLAYED = "replayed"  # the code was presented a second time: what it gave is revoked


class OAuthRequest(ControlModel):
    """An authorization request of an OAuth client, kept from the moment it is accepted
    until its code is exchanged: through a sign-in, the consent screen and the redirect back.

    Its id is in the address of the consent screen. It is bound to the browser
    that made the request (the session cookie lists it), so a link to somebody
    else's request opens nothing.
    """

    __tablename__ = "oauth_requests"

    client_id = Column(String(255), nullable=False)
    client_name = Column(String(255), nullable=False)
    redirect_uri = Column(String(1000), nullable=False)
    state = Column(Text, nullable=True)
    code_challenge = Column(String(128), nullable=False)
    resource = Column(String(500), nullable=False)
    scope = Column(String(500), nullable=True)
    status = Column(String(20), nullable=False, default=OAUTH_PENDING)
    # The request can be answered until then
    expires_at = Column(DateTime, nullable=False, index=True)

    # The answer: who gave it and what they allowed
    user_id = Column(String(36), ForeignKey("users.id"), nullable=True)
    space_id = Column(String(36), ForeignKey("spaces.id"), nullable=True)  # NULL: every space
    can_write = Column(Boolean, nullable=False, default=False)
    can_delete = Column(Boolean, nullable=False, default=False)
    # The code sent to the client: SHA-256 of it, hex. Good once, for a minute.
    code_hash = Column(String(64), unique=True, nullable=True)
    code_expires_at = Column(DateTime, nullable=True)
    # The grant the code is exchanged for, written down when the code is claimed (before the grant
    # is made): a second presentation of the code finds what to revoke
    grant_id = Column(String(36), nullable=True)
