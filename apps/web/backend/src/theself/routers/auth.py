import logging
from datetime import timedelta

import jwt
from authlib.integrations.starlette_client import OAuth
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.config import Config

from .. import agents, spaces
from ..auth import (
    AGENT_READ,
    agent_access,
    create_jwt_token,
    get_current_user,
    get_principal,
)
from ..config import settings
from ..database import get_control_db
from ..models import AgentCredential, AgentGrant, Invitation, Space, User
from ..models.control import GRANT_ACTIVE, GRANT_OAUTH, MEMBER
from ..principal import Principal
from ..schemas import UserResponse
from ..schemas.agent import AgentCreate, AgentCreated, AgentResponse
from ..schemas.user import UserUpdate
from ..timeutil import is_time_zone, utcnow
from .oauth import consent_url, made_here


class GoogleMobileAuthRequest(BaseModel):
    id_token: str


router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

logger = logging.getLogger(__name__)

GOOGLE_CERTS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ("accounts.google.com", "https://accounts.google.com")

# Fetches and caches Google's signing keys; refetches when a token names an unknown key id.
google_jwks_client = jwt.PyJWKClient(GOOGLE_CERTS_URL, cache_keys=True, timeout=5)


def verify_google_id_token(id_token: str) -> dict:
    """Verify a Google ID token locally and return its claims.

    Checks the signature against Google's published keys, the expiry, the
    issuer and that the token was issued for this app. Raises jwt.PyJWTError
    (or a subclass) if any check fails or the keys cannot be fetched.
    """
    signing_key = google_jwks_client.get_signing_key_from_jwt(id_token)
    return jwt.decode(
        id_token,
        signing_key.key,
        algorithms=["RS256"],
        audience=settings.google_client_id,
        issuer=GOOGLE_ISSUERS,
        options={"require": ["exp", "iat", "iss", "aud", "sub"]},
        leeway=30,
    )


def _is_verified(claims: dict) -> bool:
    # Google sends a boolean in ID tokens; tolerate the string form some endpoints use
    return claims.get("email_verified") in (True, "true")


def _session_token(db: Session, claims: dict) -> str:
    """Sign the person of these Google claims in and give the token of the session."""
    user = _login_user(db, claims)
    return create_jwt_token(user.id, user.email, user.token_version)


def _login_user(db: Session, claims: dict) -> User:
    """Authorize the Google account described by `claims` and return its user row, creating it if needed."""
    email = claims.get("email")
    sub = claims.get("sub")
    if not email or not sub:
        raise HTTPException(status_code=400, detail="Email not provided")
    if not _is_verified(claims):
        raise HTTPException(status_code=403, detail="Email not verified")
    email, sub = email.lower(), str(sub)

    # The account is the Google account (`sub`), not the email: an address that
    # is given to another person must not open the previous holder's data.
    user = db.query(User).filter(User.google_sub == sub).first()
    if not user:
        user = db.query(User).filter(User.email == email).first()
        if user and user.google_sub and user.google_sub != sub:
            raise HTTPException(status_code=403, detail="This email belongs to another Google account here")
    invitations = db.query(Invitation).filter(Invitation.email == email).all()
    # Sign-up is open to the allowed emails and to people added to an organization
    if not user and email not in settings.allowed_emails and not invitations:
        raise HTTPException(status_code=403, detail="Access denied")

    if not user:
        user = User(email=email, google_sub=sub)
        db.add(user)
    user.google_sub = sub
    user.name = claims.get("name")
    user.picture = claims.get("picture")
    if user.email != email and not db.query(User.id).filter(User.email == email).first():
        user.email = email  # the Google account changed its address
    # Invitation rows expire with the commits below: keep their ids
    pending = [(invitation.id, invitation.space_id, invitation.role) for invitation in invitations]
    try:
        db.commit()
    except IntegrityError:
        # The same person signing in twice at once: the other request created the row
        db.rollback()
        user = db.query(User).filter(User.google_sub == sub).first()
        if not user:
            raise HTTPException(status_code=409, detail="Sign-in is already in progress; try again")
    user_id = user.id

    spaces.ensure_personal_space(db, user)
    # The email is verified by Google, so invitations sent to it are this person's
    for invitation_id, space_id, role in pending:
        _accept_invitation(db, db.get(User, user_id), invitation_id, space_id, role)
    return db.get(User, user_id)


def _accept_invitation(db: Session, user: User, invitation_id: str, space_id: str, role: str = MEMBER) -> bool:
    """Turn an invitation into a membership. False if it was cancelled in the meantime."""
    # Claim the invitation by deleting it: a cancellation that got there first leaves nothing to delete
    claimed = db.query(Invitation).filter(Invitation.id == invitation_id).delete(synchronize_session=False)
    space = db.get(Space, space_id)
    if not claimed or not space or not spaces.add_member(db, user, space, role):
        db.commit()
        return False
    return True

# Configure OAuth
config = Config(environ={
    "GOOGLE_CLIENT_ID": settings.google_client_id,
    "GOOGLE_CLIENT_SECRET": settings.google_client_secret,
})
oauth = OAuth(config)
oauth.register(
    name="google",
    server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
    client_kwargs={"scope": "openid email profile"},
)


@router.get("/google")
async def login_google(request: Request, oauth_request: str | None = None):
    """Redirect to Google OAuth consent screen.

    `oauth_request`: the sign-in happens in the middle of connecting an
    application (`routers/oauth.py`), and should end on that request's consent
    screen. Only the id of a request this browser made is taken: never an
    address to go to.
    """
    if not settings.google_client_id:
        # Without an OAuth client Google only shows an error page of its own, which says
        # nothing about what to do here: the login page does
        return RedirectResponse(url=f"{settings.frontend_url}/login?error=google_not_configured", status_code=302)

    request.session.pop("auth_continue", None)
    if oauth_request and made_here(request, oauth_request):
        request.session["auth_continue"] = oauth_request

    redirect_uri = request.url_for("auth_callback")
    return await oauth.google.authorize_redirect(request, redirect_uri)


@router.get("/callback")
async def auth_callback(request: Request, db: Session = Depends(get_control_db)):
    """Handle Google OAuth callback."""
    try:
        token = await oauth.google.authorize_access_token(request)
    except Exception:
        logger.exception("Google OAuth callback failed")
        raise HTTPException(status_code=400, detail="Google sign-in failed")

    user_info = token.get("userinfo")
    if not user_info:
        raise HTTPException(status_code=400, detail="Failed to get user info")

    # In a worker thread: a first sign-in creates a database and an account in MySQL, and none of
    # that is async. The token is made there too: the rows of the session are not read on the event loop.
    try:
        jwt_token = await run_in_threadpool(_session_token, db, user_info)
    except HTTPException as refused:
        if refused.status_code != 403:
            raise
        # The browser is on the API's address here: bare JSON would be all the person sees.
        # The login page says who may sign in.
        request.session.pop("auth_continue", None)
        return RedirectResponse(url=f"{settings.frontend_url}/login?error=access_denied", status_code=302)

    redirect_url = settings.frontend_url
    continued = request.session.pop("auth_continue", None)
    if continued:
        if made_here(request, continued):
            redirect_url = consent_url(continued)

    # Create response with cookie
    response = RedirectResponse(url=redirect_url, status_code=302)
    response.set_cookie(
        key="auth_token",
        value=jwt_token,
        httponly=True,
        secure=not settings.is_local,
        samesite="lax",
        domain=None if settings.is_local else settings.cookie_domain,
        max_age=365 * 24 * 60 * 60,  # 1 year
        path="/",
    )

    return response


@router.post("/google/mobile")
def google_mobile_auth(
    request: GoogleMobileAuthRequest,
    db: Session = Depends(get_control_db)
):
    """Exchange a Google ID token for a session token: for a client that signs in with Google itself
    instead of going through the browser redirect."""
    try:
        claims = verify_google_id_token(request.id_token)
    except jwt.PyJWKClientConnectionError:
        logger.exception("Could not fetch Google signing keys")
        raise HTTPException(status_code=503, detail="Could not reach Google to verify the token")
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Invalid Google token")

    return {"token": _session_token(db, claims)}


@router.get("/me", response_model=UserResponse)
@agent_access(AGENT_READ)
async def get_me(current_user: User = Depends(get_current_user)):
    """Get current authenticated user."""
    return current_user


@router.patch("/me", response_model=UserResponse)
def update_me(data: UserUpdate, db: Session = Depends(get_control_db), current_user: User = Depends(get_current_user)):
    """Change one's own account: the time zone of one's calendar days. People only: an agent cannot."""
    name = data.timezone.strip()
    if not is_time_zone(name):
        raise HTTPException(status_code=422, detail=f"Unknown time zone {name!r}: use an IANA name such as Europe/Berlin")
    user = db.get(User, current_user.id)
    user.timezone = name
    db.commit()
    db.refresh(user)
    return user


@router.get("/logout")
async def logout(request: Request):
    """Clear auth cookie."""
    response = RedirectResponse(url=f"{settings.frontend_url}/login", status_code=302)
    response.delete_cookie(
        key="auth_token",
        domain=None if settings.is_local else settings.cookie_domain,
        path="/",
    )
    return response


@router.post("/logout-all", status_code=204)
def logout_everywhere(response: Response, db: Session = Depends(get_control_db), current_user: User = Depends(get_current_user)):
    """Sign out on every device: every session token issued so far stops working, this one included.

    Agent grants stay: they are revoked one by one (`DELETE /auth/agents/{id}`),
    or agents would stop working whenever their owner signs out.
    """
    db.query(User).filter(User.id == current_user.id).update({"token_version": User.token_version + 1})
    db.commit()
    response.delete_cookie(
        key="auth_token",
        domain=None if settings.is_local else settings.cookie_domain,
        path="/",
    )


def _agent_responses(db: Session, grants: list[AgentGrant]) -> list[AgentResponse]:
    """The grants as answers: the names of their spaces and the hints of their tokens are read once for all of them."""
    space_ids = {grant.space_id for grant in grants if grant.space_id}
    names = dict(db.query(Space.id, Space.name).filter(Space.id.in_(space_ids))) if space_ids else {}
    # A connected app has no token to tell it by: its tokens change by the hour
    with_token = [grant.id for grant in grants if grant.kind != GRANT_OAUTH]
    prefixes: dict[str, str] = {}
    if with_token:
        rows = db.query(AgentCredential.grant_id, AgentCredential.prefix).filter(
            AgentCredential.grant_id.in_(with_token)
        ).order_by(AgentCredential.created_at.desc(), AgentCredential.id.desc())
        # the first credential of each grant: later rows of the descending list overwrite the newer ones
        prefixes = {grant_id: prefix for grant_id, prefix in rows}
    return [_agent_fields(grant, names.get(grant.space_id), prefixes.get(grant.id)) for grant in grants]


def _agent_response(db: Session, grant: AgentGrant) -> AgentResponse:
    [response] = _agent_responses(db, [grant])
    return response


def _agent_fields(grant: AgentGrant, space_name: str | None, prefix: str | None) -> AgentResponse:
    return AgentResponse(
        id=grant.id, name=grant.name, kind=grant.kind,
        space_id=grant.space_id, space_name=space_name,
        can_write=bool(grant.can_write), can_delete=bool(grant.can_delete),
        token_hint=f"{agents.TOKEN_MARK}{prefix}" if prefix else None,
        created_at=grant.created_at, last_used_at=grant.last_used_at, expires_at=grant.expires_at,
        resource=grant.resource,
    )


@router.get("/agent", response_model=AgentResponse)
@agent_access(AGENT_READ)
def get_agent(db: Session = Depends(get_control_db), principal: Principal = Depends(get_principal)):
    """The grant the request is made with: what this agent is called, which space it works in, what it may do."""
    if principal.grant is None:
        raise HTTPException(status_code=404, detail="This request is not made by an agent")
    return _agent_response(db, principal.grant)


# --- agent grants: only the person manages them (no other route below is open to agents) ---

@router.get("/agents", response_model=list[AgentResponse])
def list_agents(db: Session = Depends(get_control_db), current_user: User = Depends(get_current_user)):
    """The user's agent grants that work now, oldest first. Secrets are never returned."""
    grants = db.query(AgentGrant).filter(
        AgentGrant.user_id == current_user.id, AgentGrant.status == GRANT_ACTIVE
    ).order_by(AgentGrant.created_at, AgentGrant.id).all()
    return _agent_responses(db, grants)


@router.post("/agents", response_model=AgentCreated, status_code=201)
def create_agent(data: AgentCreate, db: Session = Depends(get_control_db), current_user: User = Depends(get_current_user)):
    """Issue an agent grant. The token is in this answer and nowhere else afterwards."""
    space = None
    if data.space_id:
        space = spaces.space_of_member(db, current_user, data.space_id)
        if not space:
            raise HTTPException(status_code=404, detail="Space not found")
    expires_at = utcnow() + timedelta(days=data.expires_in_days) if data.expires_in_days else None
    try:
        grant, token = agents.issue_grant(
            db, current_user, data.name, space,
            can_write=data.can_write, can_delete=data.can_delete, expires_at=expires_at,
        )
    except agents.NotAMember:
        raise HTTPException(status_code=404, detail="Space not found")
    return AgentCreated(**_agent_response(db, grant).model_dump(), token=token)


@router.delete("/agents/{grant_id}", status_code=204)
def revoke_agent(grant_id: str, db: Session = Depends(get_control_db), current_user: User = Depends(get_current_user)):
    """Revoke a grant: its token stops working at once and its MySQL account is dropped."""
    grant = db.query(AgentGrant).filter(AgentGrant.id == grant_id, AgentGrant.user_id == current_user.id).first()
    if not grant:
        raise HTTPException(status_code=404, detail="Agent access not found")
    agents.revoke_grant(db, grant_id)
