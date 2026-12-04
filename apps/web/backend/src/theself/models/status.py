from sqlalchemy import Column, Integer, String

from .base import BaseModel

# The statuses a space starts with. A space keeps its own list (Settings of the
# space in the web app): these are only what is there before anybody edits it.
DEFAULT_STATUSES = (
    ("In progress", "#2563eb"),  # being worked on right now
    ("Waiting", "#d97706"),      # paused: a decision or an answer is awaited
    ("Review", "#0d9488"),       # the work is done and wants a check before it is closed
    ("Blocked", "#dc2626"),      # cannot move on: something outside is in the way
)


class Status(BaseModel):
    """A state an open task can be in, besides open and done: "In progress", "Waiting", ...

    Optional: most tasks have none. Each space has its own list; a task has at
    most one, and loses it when it is completed.
    """

    __tablename__ = "statuses"

    name = Column(String(100), nullable=False)
    color = Column(String(7), nullable=False)  # Hex color
    # Order in pickers and in the space's settings
    position = Column(Integer, nullable=False, default=0)
    user_id = Column(String(36), nullable=True)  # creator; users live in the control database
