"""Spaces and their members. Everything here works on the control database."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import agents, spaces
from ..auth import AGENT_READ, agent_access, get_current_user, get_principal
from ..database import get_control_db
from ..models import Invitation, Membership, Space, User
from ..models.control import ORGANIZATION, OWNER
from ..principal import Principal
from ..schemas.space import (
    MemberAdd,
    MemberResponse,
    RoleUpdate,
    SpaceCreate,
    SpaceResponse,
    SpaceUpdate,
)

router = APIRouter(prefix="/api/v1/spaces", tags=["spaces"])


def _space_response(space: Space, role: str) -> SpaceResponse:
    return SpaceResponse(id=space.id, name=space.name, kind=space.kind, role=role)


def _membership_or_404(db: Session, space_id: str, user: User) -> tuple[Space, Membership]:
    row = db.query(Space, Membership).join(Membership, Membership.space_id == Space.id).filter(
        Space.id == space_id, Membership.user_id == user.id
    ).first()
    if not row:
        raise HTTPException(status_code=404, detail="Space not found")
    return row


def _organization_owned_by(db: Session, space_id: str, user: User) -> Space:
    """The organization `space_id`, if `user` is one of its owners."""
    space, membership = _membership_or_404(db, space_id, user)
    if space.kind != ORGANIZATION:
        raise HTTPException(status_code=400, detail="A personal space has no members to manage")
    if membership.role != OWNER:
        raise HTTPException(status_code=403, detail="Only an administrator of the organization can do this")
    return space


def _refuse_taken_name(db: Session, user: User, name: str, space_id: str | None = None) -> None:
    """409 if another space of `user` already has this name (compared as agents compare it, without case).

    Agents name spaces by name (`mcp_server/resolve.py`): two of one name would make that
    name useless to them.
    """
    wanted = name.strip().casefold()
    for space, _role in spaces.user_spaces(db, user):
        if space.id != space_id and space.name.strip().casefold() == wanted:
            raise HTTPException(status_code=409, detail=f"You already have a space named {space.name!r}")


@router.get("", response_model=list[SpaceResponse])
@agent_access(AGENT_READ)
def list_spaces(db: Session = Depends(get_control_db), principal: Principal = Depends(get_principal)):
    """The user's spaces: the personal one first, then organizations by name. An agent sees the spaces of its grant."""
    if principal.grant is not None:
        rows = agents.grant_spaces(db, principal.user, principal.grant)
    else:
        rows = spaces.user_spaces(db, principal.user)
    return [_space_response(space, role) for space, role in rows]


@router.post("", response_model=SpaceResponse, status_code=201)
def create_organization(data: SpaceCreate, db: Session = Depends(get_control_db), current_user: User = Depends(get_current_user)):
    """Create an organization; its creator becomes its owner."""
    _refuse_taken_name(db, current_user, data.name)
    space = spaces.create_space(db, current_user, data.name, ORGANIZATION)
    return _space_response(space, OWNER)


@router.patch("/{space_id}", response_model=SpaceResponse)
def rename_organization(space_id: str, data: SpaceUpdate, db: Session = Depends(get_control_db), current_user: User = Depends(get_current_user)):
    """Rename an organization (an administrator of it only). A personal space keeps its name."""
    space = _organization_owned_by(db, space_id, current_user)
    _refuse_taken_name(db, current_user, data.name, space_id)
    space.name = data.name
    db.commit()
    return _space_response(space, OWNER)


@router.get("/{space_id}/members", response_model=list[MemberResponse])
def list_members(space_id: str, db: Session = Depends(get_control_db), current_user: User = Depends(get_current_user)):
    """Members of a space, then the people added by email who have not signed in yet."""
    _membership_or_404(db, space_id, current_user)
    members = db.query(User, Membership.role).join(Membership, Membership.user_id == User.id).filter(
        Membership.space_id == space_id
    ).order_by(User.email).all()
    invitations = db.query(Invitation).filter(Invitation.space_id == space_id).order_by(Invitation.email).all()
    return [
        MemberResponse(user_id=user.id, email=user.email, name=user.name, picture=user.picture, role=role)
        for user, role in members
    ] + [
        MemberResponse(user_id=None, email=invitation.email, role=invitation.role, pending=True)
        for invitation in invitations
    ]


@router.post("/{space_id}/members", response_model=MemberResponse, status_code=201)
def add_member(space_id: str, data: MemberAdd, db: Session = Depends(get_control_db), current_user: User = Depends(get_current_user)):
    """Add a person to an organization by email, as an administrator of it or as a member.

    Someone who already has an account becomes a member at once. Otherwise the
    email is remembered, and the person becomes a member on their first sign-in.
    """
    space = _organization_owned_by(db, space_id, current_user)
    email = data.email.strip().lower()

    user = db.query(User).filter(User.email == email).first()
    if user:
        if not spaces.add_member(db, user, space, data.role):
            raise HTTPException(status_code=409, detail="This person is already a member")
        return MemberResponse(user_id=user.id, email=user.email, name=user.name, picture=user.picture, role=data.role)

    if db.query(Invitation).filter(Invitation.space_id == space_id, Invitation.email == email).first():
        raise HTTPException(status_code=409, detail="This person has already been added")
    db.add(Invitation(space_id=space_id, email=email, invited_by=current_user.id, role=data.role))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="This person has already been added")
    return MemberResponse(user_id=None, email=email, role=data.role, pending=True)


@router.delete("/{space_id}/members/{user_id}", status_code=204)
def remove_member(space_id: str, user_id: str, db: Session = Depends(get_control_db), current_user: User = Depends(get_current_user)):
    """Remove a member, or leave: an owner removes anyone, a member removes only themselves.

    The database stops accepting that person's account for this space at once.
    """
    space, _ = _membership_or_404(db, space_id, current_user)
    if space.kind != ORGANIZATION:
        raise HTTPException(status_code=400, detail="A personal space has no members to manage")

    # From here on the members cannot change under us: read them again, locked
    spaces.lock_space(db, space_id)
    members = {
        m.user_id: m
        for m in db.query(Membership).filter(Membership.space_id == space_id).with_for_update().populate_existing()
    }
    mine = members.get(current_user.id)
    if not mine:
        raise HTTPException(status_code=404, detail="Space not found")
    if mine.role != OWNER and user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Only an administrator of the organization can do this")
    membership = members.get(user_id)
    if not membership:
        raise HTTPException(status_code=404, detail="Member not found")
    if membership.role == OWNER and sum(m.role == OWNER for m in members.values()) == 1:
        raise HTTPException(status_code=400, detail="An organization needs at least one administrator")
    spaces.remove_member(db, db.get(User, user_id), space, membership)


@router.patch("/{space_id}/members/{user_id}", response_model=MemberResponse)
def change_member_role(space_id: str, user_id: str, data: RoleUpdate, db: Session = Depends(get_control_db), current_user: User = Depends(get_current_user)):
    """Make a member an administrator of the organization, or an ordinary member again."""
    _organization_owned_by(db, space_id, current_user)

    # From here on the members cannot change under us: read them again, locked
    spaces.lock_space(db, space_id)
    members = {
        m.user_id: m
        for m in db.query(Membership).filter(Membership.space_id == space_id).with_for_update().populate_existing()
    }
    if getattr(members.get(current_user.id), "role", None) != OWNER:
        raise HTTPException(status_code=403, detail="Only an administrator of the organization can do this")
    membership = members.get(user_id)
    if not membership:
        raise HTTPException(status_code=404, detail="Member not found")
    if membership.role == OWNER and data.role != OWNER and sum(m.role == OWNER for m in members.values()) == 1:
        raise HTTPException(status_code=400, detail="An organization needs at least one administrator")
    membership.role = data.role
    db.commit()
    user = db.get(User, user_id)
    return MemberResponse(user_id=user.id, email=user.email, name=user.name, picture=user.picture, role=data.role)


@router.patch("/{space_id}/invitations/{email}", response_model=MemberResponse)
def change_invited_role(space_id: str, email: str, data: RoleUpdate, db: Session = Depends(get_control_db), current_user: User = Depends(get_current_user)):
    """Change the role a person will get on their first sign-in."""
    _organization_owned_by(db, space_id, current_user)
    invitation = db.query(Invitation).filter(
        Invitation.space_id == space_id, Invitation.email == email.strip().lower()
    ).first()
    if not invitation:
        raise HTTPException(status_code=404, detail="Invitation not found")
    invitation.role = data.role
    db.commit()
    return MemberResponse(user_id=None, email=invitation.email, role=invitation.role, pending=True)


@router.delete("/{space_id}/invitations/{email}", status_code=204)
def cancel_invitation(space_id: str, email: str, db: Session = Depends(get_control_db), current_user: User = Depends(get_current_user)):
    _organization_owned_by(db, space_id, current_user)
    invitation = db.query(Invitation).filter(
        Invitation.space_id == space_id, Invitation.email == email.strip().lower()
    ).first()
    if not invitation:
        raise HTTPException(status_code=404, detail="Invitation not found")
    db.delete(invitation)
    db.commit()
