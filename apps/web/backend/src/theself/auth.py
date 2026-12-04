from datetime import datetime, timedelta, timezone
from typing import Generator, Iterator, Optional
import jwt
from fastapi import Header, Request, HTTPException, Depends
from fastapi.security import APIKeyCookie, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import settings
from . import agents, spaces
from .database import get_control_db
from .models import Space, User
from .principal import Principal

ALGORITHM = "HS256"
TOKEN_EXPIRE_DAYS = 365


def create_jwt_token(user_id: str, email: str, token_version: int) -> str:
    """Create a JWT token for the user."""
    expire = datetime.now(timezone.utc) + timedelta(days=TOKEN_EXPIRE_DAYS)
    payload = {
        "sub": user_id,
        "email": email,
        "token_version": token_version,
        "iat": datetime.now(timezone.utc),
        "exp": expire,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)


def decode_jwt_token(token: str) -> Optional[dict]:
    """Decode and validate a JWT token."""
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM])
        return payload
    except jwt.ExpiredSignatureError:
        return None
    except jwt.InvalidTokenError:
        return None


def get_token_from_request(request: Request) -> Optional[str]:
    """Extract auth token from Authorization header or cookie."""
    # First, check Authorization header (a client that is not a browser)
    # The scheme name is case-insensitive (RFC 9110). A bearer header always
    # decides, even an empty one: a request that presents an agent token must
    # never be served as the person whose cookie happens to come along.
    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header[:7].lower() == "bearer ":
        return auth_header[7:].strip()

    # Fall back to cookie (for web)
    return request.cookies.get("auth_token")


# What an agent may do with a route. A route without a mark is for people only:
# an agent's token gets 403 there, whatever the route does.
AGENT_READ = "read"      # any grant
AGENT_WRITE = "write"    # a grant that can write
AGENT_DELETE = "delete"  # a grant that can write and delete


def agent_access(level: str):
    """Mark a route as open to agents with a grant of this level (`AGENT_*`)."""
    def mark(endpoint):
        endpoint.agent_access = level
        return endpoint
    return mark


def require_write(principal: Principal) -> None:
    if not principal.can_write:
        raise HTTPException(status_code=403, detail="This access is read-only")


def require_delete(principal: Principal) -> None:
    require_write(principal)
    if not principal.can_delete:
        raise HTTPException(status_code=403, detail="This access cannot delete")


def _check_agent_access(request: Request, principal: Principal) -> None:
    route = request.scope.get("route")
    level = getattr(getattr(route, "endpoint", None), "agent_access", None)
    if level is None:
        raise HTTPException(status_code=403, detail="This is not available to agents")
    if level == AGENT_WRITE:
        require_write(principal)
    elif level == AGENT_DELETE:
        require_delete(principal)


# Declared for the OpenAPI document; none of them refuses a request by itself.
# The two are alternatives there, as they are here.
_bearer = HTTPBearer(auto_error=False, description="A session token (JWT) or an agent token (`ts_...`)")
_cookie = APIKeyCookie(name="auth_token", auto_error=False, description="The session cookie of the web apps")
# An ordinary header parameter, not a security scheme: it authenticates nobody
_space_header = Header(
    None, alias="X-Space-Id",
    description="Id of the space the request works on; `all` for listings over every space. "
                "Without it: the personal space (for an agent: the space of its grant).",
)


def get_principal(
    request: Request,
    db: Session = Depends(get_control_db),
    _bearer_token: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
    _cookie_token: Optional[str] = Depends(_cookie),
) -> Principal:
    """Dependency: who makes the request. The Authorization header wins over the cookie."""
    token = get_token_from_request(request)
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")

    if agents.looks_like_token(token):
        found = agents.authenticate(db, token)
        if not found:
            raise HTTPException(status_code=401, detail="Invalid, expired or revoked token")
        principal = Principal.of_grant(*found)
        _check_agent_access(request, principal)
        return principal

    payload = decode_jwt_token(token)
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    user_id = payload.get("sub")
    token_version = payload.get("token_version")

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=401, detail="User not found")

    # Check token version for revocation
    if user.token_version != token_version:
        raise HTTPException(status_code=401, detail="Session revoked")

    return Principal.of_user(user)


def get_current_user(principal: Principal = Depends(get_principal)) -> User:
    """Dependency: the person making the request, or the owner of the agent's grant."""
    return principal.user


# Which space a request works on: a space id, or ALL_SPACES where a listing may
# span every space of the user. Without the header it is the personal space, so
# clients that know nothing about spaces keep working.
#
# An agent with a grant for one space works on that space with or without the
# header (ALL_SPACES is that space too). One with a grant for all spaces must
# name the space: it never falls back to the personal space silently.
SPACE_HEADER = "X-Space-Id"
ALL_SPACES = "all"


def _requested_spaces(request: Request, principal: Principal, control: Session, allow_all: bool) -> list[Space]:
    user, grant = principal.user, principal.grant
    requested = request.headers.get(SPACE_HEADER)
    if requested == ALL_SPACES:
        if not allow_all:
            raise HTTPException(status_code=400, detail="This request works on one space; send its id")
        if grant is not None:
            return [space for space, _role in agents.grant_spaces(control, user, grant)]
        return [space for space, _role in spaces.user_spaces(control, user)]
    if grant is not None and grant.space_id:
        if requested and requested != grant.space_id:
            raise HTTPException(status_code=404, detail="Space not found")
        requested = grant.space_id
    if not requested:
        if grant is not None:
            raise HTTPException(status_code=400, detail={
                "message": f"Name the space in the {SPACE_HEADER} header",
                "spaces": [{"id": space.id, "name": space.name, "kind": space.kind} for space, _role in spaces.user_spaces(control, user)],
            })
        space = spaces.personal_space(control, user)
    else:
        space = spaces.space_of_member(control, user, requested)
    if not space:
        # Also the answer for a space that exists but is not the user's
        raise HTTPException(status_code=404, detail="Space not found")
    return [space]


def get_db(
    request: Request,
    principal: Principal = Depends(get_principal),
    control: Session = Depends(get_control_db),
    _space: Optional[str] = _space_header,
) -> Generator[Session, None, None]:
    """Dependency: a session on the space the request names, connected as the MySQL account of who makes it."""
    [space] = _requested_spaces(request, principal, control, allow_all=False)
    db = spaces.space_session(principal, space)
    try:
        yield db
    finally:
        db.close()


def get_dbs(
    request: Request,
    principal: Principal = Depends(get_principal),
    control: Session = Depends(get_control_db),
    _space: Optional[str] = _space_header,
) -> Generator[Iterator[Session], None, None]:
    """Dependency for listings: the requested spaces (all of the user's for ALL_SPACES), one session after another.

    The value is iterated once. Each session is closed, and its connection
    given back, before the next space is opened: a listing over any number of
    spaces holds one connection of the user's pool at a time.
    """
    requested = _requested_spaces(request, principal, control, allow_all=True)
    opened: list[Session] = []

    def one_by_one() -> Iterator[Session]:
        for space in requested:
            db = spaces.space_session(principal, space)
            opened.append(db)
            try:
                yield db
            finally:
                db.close()

    try:
        yield one_by_one()
    finally:
        for db in opened:
            db.close()
