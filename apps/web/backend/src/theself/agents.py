"""Agent grants: access to a user's data for an LLM agent, with a token of its own.

A grant is the stable identity of one connected agent; a credential is a secret
it presents. A grant for one space gets a MySQL account with rights on that
space's database only, so MySQL itself keeps the agent out of everything else.
A grant for all spaces works as its owner's account.

MySQL account statements commit on their own, outside the control-database
transaction. The grant therefore carries its state: it is written as
PROVISIONING and committed before the account is made, and as REVOKING before
the account is dropped. Only ACTIVE authenticates, and `reconcile_grants`
(on start and every minute) finishes whatever a failure left half-way.

Command line, for local agents and tests:

    uv run python -m theself.agents create --user <email> --space <name|id> --name <name> [--read-only] [--can-delete]
    uv run python -m theself.agents list --user <email>
    uv run python -m theself.agents revoke --id <grant id>
"""
import argparse
import hashlib
import hmac
import logging
import secrets
import string
import uuid
from datetime import datetime, timedelta

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from . import spaces
from .models import AgentCredential, AgentGrant, Membership, Space, User
from .models.control import (
    CREDENTIAL_ACCESS, CREDENTIAL_PERSONAL, CREDENTIAL_REFRESH, GRANT_ACTIVE, GRANT_OAUTH, GRANT_PERSONAL,
    GRANT_PROVISIONING, GRANT_REVOKED, GRANT_REVOKING,
)
from .timeutil import utcnow

logger = logging.getLogger(__name__)

TOKEN_MARK = "ts_"
PREFIX_LENGTH = 8
SECRET_LENGTH = 43  # base62: about 256 bits
_ALPHABET = string.ascii_letters + string.digits

# A grant still PROVISIONING after this long was abandoned by a failure: its token was never shown
PROVISIONING_GRACE = timedelta(minutes=1)
LAST_USED_RESOLUTION = timedelta(minutes=1)
# A connected app (an OAuth grant) nobody used for this long is revoked: its owner
# cannot be expected to remember it, and each one may hold a MySQL account
OAUTH_IDLE = timedelta(days=90)
# Secrets of OAuth grants come and go (an access token an hour). A dead access token is forgotten
# after this long. A replaced refresh token is kept for as long as its grant lives: presenting it
# again is the sign of a stolen one, however late; it goes this long after the grant was revoked.
DEAD_SECRETS_KEPT = timedelta(days=1)


def unused_too_long(grant: AgentGrant, now: datetime) -> bool:
    """A connected app nobody used for `OAUTH_IDLE`. The sweep revokes it within a minute; until then it must not be revived."""
    return grant.kind == GRANT_OAUTH and (grant.last_used_at or grant.created_at) < now - OAUTH_IDLE


class NotAMember(Exception):
    """The owner is not a member of the space the grant is asked for."""


def looks_like_token(value: str) -> bool:
    return value.startswith(TOKEN_MARK)


def _new_token() -> tuple[str, str]:
    """A new token and its prefix (the part that finds the credential row)."""
    body = "".join(secrets.choice(_ALPHABET) for _ in range(PREFIX_LENGTH + SECRET_LENGTH))
    return TOKEN_MARK + body, body[:PREFIX_LENGTH]


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# As long as a hash, and the hash of nothing: no token compares equal to it
_NO_HASH = "0" * 64


def _is_member(control: Session, user_id: str, space_id: str) -> bool:
    """A locking read: it sees a removal committed while this transaction waited for the space lock."""
    return control.query(Membership.id).filter(
        Membership.user_id == user_id, Membership.space_id == space_id
    ).with_for_update().first() is not None


def add_credential(
    control: Session, grant_id: str, type: str, expires_at: datetime | None = None,
) -> tuple[AgentCredential, str]:
    """A new secret of a grant. Flushes; the caller commits. The token is returned once and stored nowhere."""
    token, prefix = _new_token()
    credential = AgentCredential(grant_id=grant_id, type=type, prefix=prefix, secret_hash=_hash(token), expires_at=expires_at)
    control.add(credential)
    control.flush()
    return credential, token


def find_credential(control: Session, token: str) -> AgentCredential | None:
    """The credential a token is the secret of, whatever its type and state."""
    body = token[len(TOKEN_MARK):]
    if not looks_like_token(token) or len(body) != PREFIX_LENGTH + SECRET_LENGTH:
        return None
    credential = control.query(AgentCredential).filter(AgentCredential.prefix == body[:PREFIX_LENGTH]).first()
    # Compare even without a row, and with something of the same length (a comparison of unequal
    # lengths returns at once): a wrong prefix and a wrong secret take the same time
    if not hmac.compare_digest(credential.secret_hash if credential else _NO_HASH, _hash(token)) or not credential:
        return None
    return credential


def issue_grant(
    control: Session, user: User, name: str, space: Space | None,
    can_write: bool = True, can_delete: bool = False, expires_at: datetime | None = None,
) -> tuple[AgentGrant, str]:
    """Create a personal grant and its token. Commits. The token is returned once and stored nowhere.

    `space` None: every space of the user, as the user's own MySQL account.
    Raises NotAMember if the user is not (or, by the time the lock is held, no
    longer) a member of `space`.
    """
    grant, token, _none = _issue(control, user, name, space, can_write, can_delete, expires_at)
    return grant, token


def issue_oauth_grant(
    control: Session, user: User, name: str, space: Space | None, can_write: bool, can_delete: bool,
    *, grant_id: str, client_id: str, resource: str, access_expires_at: datetime,
) -> tuple[AgentGrant, str, str]:
    """Create the grant of a connected app with its access token and its refresh token. Commits.

    `grant_id` is chosen by the caller, who has already written it down next to
    the authorization code: whatever happens here, the grant can be found by it.
    The grant and both secrets are written together, so a grant never exists
    without the refresh token that keeps it alive. Raises NotAMember as `issue_grant` does.
    """
    return _issue(
        control, user, name, space, can_write, can_delete, None,
        kind=GRANT_OAUTH, grant_id=grant_id, client_id=client_id, resource=resource,
        credential_type=CREDENTIAL_ACCESS, token_expires_at=access_expires_at, with_refresh=True,
    )


def _issue(
    control: Session, user: User, name: str, space: Space | None,
    can_write: bool, can_delete: bool, expires_at: datetime | None,
    *, kind: str = GRANT_PERSONAL, grant_id: str | None = None, client_id: str | None = None, resource: str | None = None,
    credential_type: str = CREDENTIAL_PERSONAL, token_expires_at: datetime | None = None, with_refresh: bool = False,
) -> tuple[AgentGrant, str, str | None]:
    user_id, space_id = user.id, space.id if space else None
    token, prefix = _new_token()
    refresh_token = None

    if space_id:
        spaces.lock_space(control, space_id)
        if not _is_member(control, user_id, space_id):
            control.rollback()
            raise NotAMember()
    grant = AgentGrant(
        id=grant_id or str(uuid.uuid4()), user_id=user_id, name=name, kind=kind, client_id=client_id, resource=resource, space_id=space_id,
        can_write=can_write, can_delete=bool(can_write and can_delete), expires_at=expires_at,
        db_user=spaces.new_agent_db_user() if space_id else None,
        status=GRANT_PROVISIONING if space_id else GRANT_ACTIVE,
    )
    control.add(grant)
    control.flush()
    control.add(AgentCredential(
        grant_id=grant.id, type=credential_type, prefix=prefix, secret_hash=_hash(token),
        expires_at=token_expires_at or expires_at,
    ))
    if with_refresh:
        _credential, refresh_token = add_credential(control, grant.id, CREDENTIAL_REFRESH)
    control.commit()
    if not space_id:
        return grant, token, refresh_token

    # The row is committed: from here a failure leaves a trace `reconcile_grants` cleans up
    grant_id = grant.id
    try:
        _activate(control, grant_id)
    except Exception:
        control.rollback()
        try:
            _discard(control, grant_id)
        except Exception:
            control.rollback()
            logger.exception("could not clean up after the failed grant %s; the reconciler will", grant_id)
        raise
    return control.get(AgentGrant, grant_id), token, refresh_token


def _activate(control: Session, grant_id: str) -> None:
    """PROVISIONING -> ACTIVE: make the MySQL account under the space lock. Commits."""
    grant = control.get(AgentGrant, grant_id)
    spaces.lock_space(control, grant.space_id)
    grant = control.query(AgentGrant).filter(AgentGrant.id == grant_id).with_for_update().populate_existing().one()
    # The owner may have been removed from the space between the two transactions
    if grant.status != GRANT_PROVISIONING or not _is_member(control, grant.user_id, grant.space_id):
        raise NotAMember()
    space = control.get(Space, grant.space_id)
    spaces.provisioner.create_agent_account(grant)
    spaces.provisioner.grant_agent_account(grant, space)
    grant.status = GRANT_ACTIVE
    control.commit()


def _discard(control: Session, grant_id: str) -> None:
    """Remove a grant that never became active, with its account. Commits."""
    grant = control.query(AgentGrant).filter(AgentGrant.id == grant_id).with_for_update().populate_existing().first()
    if not grant or grant.status != GRANT_PROVISIONING:
        control.rollback()
        return
    if grant.db_user:
        spaces.provisioner.drop_agent_account(grant.db_user)
    control.query(AgentCredential).filter(AgentCredential.grant_id == grant_id).delete(synchronize_session=False)
    control.delete(grant)
    control.commit()


def mark_revoking(control: Session, grant_id: str) -> bool:
    """The first half of a revocation, for the caller to commit (with whatever else must hold together with it):
    the grant becomes REVOKING and its secrets are revoked, so nothing of it authenticates any more.
    False: there is no such grant, or it is revoked already. `finish_revoking` (or the reconciler) does the rest."""
    grant = control.query(AgentGrant).filter(AgentGrant.id == grant_id).with_for_update().populate_existing().first()
    if not grant or grant.status == GRANT_REVOKED:
        return False
    now = utcnow()
    grant.status, grant.revoked_at = GRANT_REVOKING, grant.revoked_at or now
    control.query(AgentCredential).filter(
        AgentCredential.grant_id == grant_id, AgentCredential.revoked_at.is_(None)
    ).update({"revoked_at": now}, synchronize_session=False)
    return True


def revoke_grant(control: Session, grant_id: str) -> None:
    """End a grant. Commits twice: REVOKING first, so the token stops working before MySQL is touched."""
    if not mark_revoking(control, grant_id):
        control.rollback()
        return
    control.commit()
    finish_revoking(control, grant_id)


def finish_revoking(control: Session, grant_id: str) -> None:
    """REVOKING -> REVOKED: drop the MySQL account. Commits."""
    grant = control.query(AgentGrant).filter(AgentGrant.id == grant_id).with_for_update().populate_existing().first()
    if not grant or grant.status != GRANT_REVOKING:
        control.rollback()
        return
    if grant.db_user:
        spaces.provisioner.drop_agent_account(grant.db_user)
    grant.status = GRANT_REVOKED
    control.commit()


def authenticate(control: Session, token: str) -> tuple[User, AgentGrant] | None:
    """The owner and the grant a token belongs to, or None if it does not open anything (any more)."""
    credential = find_credential(control, token)
    if not credential:
        return None
    now = utcnow()
    if credential.type not in (CREDENTIAL_PERSONAL, CREDENTIAL_ACCESS) or credential.revoked_at:
        return None
    if credential.expires_at and credential.expires_at <= now:
        return None
    grant = control.get(AgentGrant, credential.grant_id)
    if not grant or grant.status != GRANT_ACTIVE or (grant.expires_at and grant.expires_at <= now):
        return None
    user = control.get(User, grant.user_id)
    if not user:
        return None
    if grant.space_id and not control.query(Membership.id).filter(
        Membership.user_id == user.id, Membership.space_id == grant.space_id
    ).first():
        return None

    if not grant.last_used_at or now - grant.last_used_at >= LAST_USED_RESOLUTION:
        # The age is checked again by the statement itself: of several requests
        # at once one writes. Core update: `updated_at` is for changes of the
        # grant, not for its use.
        grants = AgentGrant.__table__
        control.execute(grants.update().where(
            grants.c.id == grant.id,
            or_(grants.c.last_used_at.is_(None), grants.c.last_used_at <= now - LAST_USED_RESOLUTION),
        ).values(last_used_at=now, updated_at=grant.updated_at))
        control.commit()
    return user, grant


def grant_spaces(control: Session, user: User, grant: AgentGrant) -> list[tuple[Space, str]]:
    """The spaces a grant opens, with the owner's role in each."""
    rows = spaces.user_spaces(control, user)
    return [row for row in rows if not grant.space_id or row[0].id == grant.space_id]


def reconcile_grants(control: Session, full: bool = False) -> None:
    """Make grants and their MySQL accounts agree. Runs on every start (`full`) and every minute.

    - PROVISIONING for longer than a minute: a failed issue; removed with its account
    - REVOKING: a failed revoke; finished
    - ACTIVE but expired, or its owner is no longer a member of its space: revoked
    - ACTIVE, of a connected app (OAuth), and unused for `OAUTH_IDLE`: revoked
    - dead secrets of OAuth grants (access tokens that ran out; everything of a grant revoked a day ago): forgotten
    - ACTIVE without its account or with other rights than it should have: restored
      (`full` also resets every password to the derived one)
    - an agent account in MySQL that no live grant names: dropped (left by a
      failure between CREATE USER and the commit)

    Each grant is handled on its own: one that fails is logged and tried again
    the next time.
    """
    now = utcnow()

    def each(query, action) -> None:
        for (grant_id,) in query.all():
            try:
                action(grant_id)
            except Exception:
                control.rollback()
                logger.exception("could not reconcile agent grant %s", grant_id)

    ids = control.query(AgentGrant.id)
    each(ids.filter(AgentGrant.status == GRANT_PROVISIONING, AgentGrant.created_at < now - PROVISIONING_GRACE),
         lambda grant_id: _discard(control, grant_id))
    each(ids.filter(AgentGrant.status == GRANT_REVOKING), lambda grant_id: finish_revoking(control, grant_id))

    member = control.query(Membership.id).filter(
        Membership.user_id == AgentGrant.user_id, Membership.space_id == AgentGrant.space_id
    ).exists()
    each(ids.filter(AgentGrant.status == GRANT_ACTIVE, or_(
        AgentGrant.expires_at <= now,
        AgentGrant.space_id.isnot(None) & ~member,
        (AgentGrant.kind == GRANT_OAUTH) & (func.coalesce(AgentGrant.last_used_at, AgentGrant.created_at) < now - OAUTH_IDLE),
    )), lambda grant_id: revoke_grant(control, grant_id))
    control.rollback()

    try:
        dead = AgentCredential.__table__
        ended = control.query(AgentGrant.id).filter(
            AgentGrant.status == GRANT_REVOKED, AgentGrant.revoked_at < now - DEAD_SECRETS_KEPT
        )
        control.execute(dead.delete().where(or_(
            (dead.c.type == CREDENTIAL_ACCESS) & (dead.c.expires_at < now - DEAD_SECRETS_KEPT),
            dead.c.type.in_([CREDENTIAL_ACCESS, CREDENTIAL_REFRESH]) & dead.c.grant_id.in_(ended),
        )).execution_options(synchronize_session=False))
        control.commit()
    except Exception:
        control.rollback()
        logger.exception("could not forget the dead secrets of OAuth grants")

    try:
        accounts = spaces.provisioner.agent_accounts()
    except Exception:
        logger.exception("could not list the agent accounts of MySQL")
        return

    def restore(grant_id: str) -> None:
        grant = control.query(AgentGrant).filter(AgentGrant.id == grant_id).with_for_update().populate_existing().first()
        if not grant or grant.status != GRANT_ACTIVE:
            control.rollback()
            return
        space = control.get(Space, grant.space_id)
        held = accounts.get(grant.db_user)
        if full or held is None:
            spaces.provisioner.create_agent_account(grant)
        if held != {space.db_name: spaces.grant_privileges(grant)}:
            if held is not None:
                logger.warning("restoring the rights of agent account %s", grant.db_user)
            spaces.provisioner.grant_agent_account(grant, space)
            spaces.drop_engine(grant.db_user)
        control.rollback()

    each(ids.filter(AgentGrant.status == GRANT_ACTIVE, AgentGrant.db_user.isnot(None)), restore)

    # Read after the accounts were listed: a grant issued in between has a row but was not listed, never the reverse
    live = {name for (name,) in control.query(AgentGrant.db_user).filter(
        AgentGrant.db_user.isnot(None), AgentGrant.status != GRANT_REVOKED
    )}
    control.rollback()
    for db_user in set(accounts) - live:
        try:
            logger.warning("dropping agent account %s: no grant names it", db_user)
            spaces.provisioner.drop_agent_account(db_user)
        except Exception:
            logger.exception("could not drop the orphaned agent account %s", db_user)


def reconcile_grants_job() -> None:
    """Scheduler entry point."""
    from .database import ControlSession
    with ControlSession() as control:
        try:
            reconcile_grants(control)
        except Exception:
            control.rollback()
            logger.exception("agent grants were not reconciled")


# --- command line ------------------------------------------------------------

def _find_space(control: Session, user: User, name_or_id: str) -> Space:
    matches = [space for space, _role in spaces.user_spaces(control, user) if name_or_id in (space.id, space.name)]
    if len(matches) != 1:
        raise SystemExit(f"{len(matches)} spaces of {user.email} match {name_or_id!r}")
    return matches[0]


def main() -> None:
    from .database import ControlSession

    parser = argparse.ArgumentParser(description="Agent grants")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="issue a grant and print its token")
    create.add_argument("--user", required=True, help="email of the owner")
    create.add_argument("--space", help="name or id of the space; without it the grant covers every space of the user")
    create.add_argument("--name", required=True)
    create.add_argument("--read-only", action="store_true")
    create.add_argument("--can-delete", action="store_true")
    listing = commands.add_parser("list", help="list the grants of a user")
    listing.add_argument("--user", required=True)
    revoke = commands.add_parser("revoke", help="revoke a grant")
    revoke.add_argument("--id", required=True)
    args = parser.parse_args()

    with ControlSession() as control:
        if args.command == "revoke":
            revoke_grant(control, args.id)
            return
        user = control.query(User).filter(User.email == args.user.lower()).first()
        if not user:
            raise SystemExit(f"no user {args.user}")
        if args.command == "list":
            for grant in control.query(AgentGrant).filter(AgentGrant.user_id == user.id).order_by(AgentGrant.created_at):
                space = control.get(Space, grant.space_id).name if grant.space_id else "all spaces"
                rights = "read" + (", write" if grant.can_write else "") + (", delete" if grant.can_delete else "")
                print(f"{grant.id}  {grant.status:12}  {space:20}  {rights:20}  {grant.name}")
            return
        space = _find_space(control, user, args.space) if args.space else None
        _grant, token = issue_grant(
            control, user, args.name, space, can_write=not args.read_only, can_delete=args.can_delete,
        )
        print(token)


if __name__ == "__main__":
    main()
