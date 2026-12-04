"""Users from the command line, for a new installation and for local development.

A fresh database has nobody to sign in as, and sign-in is otherwise Google only.

    uv run python -m theself.users create --email you@example.com [--name "Your Name"]
    uv run python -m theself.users token --email you@example.com
    uv run python -m theself.users first-project --email you@example.com

`create` brings the databases up to date (as the backend does on start), then
creates the user with a personal space, or, for a user who exists, makes sure
the personal space is there. A later Google sign-in with the same email is
the same account: the user has no Google account yet, and the first sign-in
attaches it.

`token` prints a session token for the user: set it as the `auth_token` cookie
of the web app (or send it as `Authorization: Bearer <token>`). It is valid
until "Sign out everywhere" (Settings) or for a year.

`first-project` puts the sample project ("My First Project", `first_project.py`)
into the personal space of a user who has none: a new personal space gets it by
itself, a space from before it existed, or one whose owner deleted it, does not.
"""
import argparse

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import first_project, spaces
from .auth import create_jwt_token
from .models import Project, Space, User


def create_user(control: Session, email: str, name: str | None = None) -> tuple[User, Space, bool]:
    """The user of this email with a personal space; True if the user was created here. Commits."""
    email = email.strip().lower()
    user = control.query(User).filter(User.email == email).first()
    created = user is None
    if created:
        user = User(email=email, name=name)
        control.add(user)
        try:
            control.commit()
        except IntegrityError:
            # created by a sign-in at this very moment
            control.rollback()
            user = control.query(User).filter(User.email == email).one()
            created = False
    space = spaces.ensure_personal_space(control, user)
    return user, space, created


def add_first_project(control: Session, user: User) -> bool:
    """Put the sample project into the user's personal space; False if a project of that name is there. Commits."""
    space = spaces.ensure_personal_space(control, user)
    with spaces.admin_space_session(space) as db:
        if db.query(Project.id).filter(Project.name == first_project.PROJECT_NAME).first():
            return False
        first_project.seed(db, user)
        db.commit()
    return True


def main() -> None:
    from .database import ControlSession

    parser = argparse.ArgumentParser(description="Users of this installation")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="create a user with a personal space")
    create.add_argument("--email", required=True)
    create.add_argument("--name")
    token = commands.add_parser("token", help="print a session token of a user (the auth_token cookie)")
    token.add_argument("--email", required=True)
    sample = commands.add_parser("first-project", help="put the sample project into a user's personal space")
    sample.add_argument("--email", required=True)
    args = parser.parse_args()

    if args.command == "create":
        spaces.init_db()
    with ControlSession() as control:
        if args.command == "create":
            user, space, created = create_user(control, args.email, args.name)
            print(f"{'created' if created else 'exists'}: {user.email} (personal space {space.id})")
            return
        user = control.query(User).filter(User.email == args.email.strip().lower()).first()
        if not user:
            raise SystemExit(f"no user {args.email}; create it first: python -m theself.users create --email {args.email}")
        if args.command == "first-project":
            added = add_first_project(control, user)
            print(f"{'added' if added else 'already there'}: {first_project.PROJECT_NAME} ({user.email})")
            return
        print(create_jwt_token(user.id, user.email, user.token_version))


if __name__ == "__main__":
    main()
