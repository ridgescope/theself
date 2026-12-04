"""Who makes a request: a person (a session of the web app or of another client) or an agent with a grant."""
from dataclasses import dataclass

from .models import AgentGrant, User

ACTOR_USER = "user"
ACTOR_AGENT = "agent"


@dataclass
class Principal:
    user: User                 # the person, or the owner of the agent's grant
    grant: AgentGrant | None   # None: a session of the person
    actor_type: str            # ACTOR_USER or ACTOR_AGENT
    actor_id: str              # user.id or grant.id: never changes
    actor_name: str            # for display; a snapshot, not an identity

    @classmethod
    def of_user(cls, user: User) -> "Principal":
        return cls(user=user, grant=None, actor_type=ACTOR_USER, actor_id=user.id, actor_name=user.name or user.email)

    @classmethod
    def of_grant(cls, user: User, grant: AgentGrant) -> "Principal":
        return cls(user=user, grant=grant, actor_type=ACTOR_AGENT, actor_id=grant.id, actor_name=grant.name)

    @property
    def is_agent(self) -> bool:
        return self.grant is not None

    @property
    def can_write(self) -> bool:
        return self.grant is None or bool(self.grant.can_write)

    @property
    def can_delete(self) -> bool:
        return self.grant is None or bool(self.grant.can_write and self.grant.can_delete)
