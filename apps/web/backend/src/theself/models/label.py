from sqlalchemy import Column, String, Table, ForeignKey
from sqlalchemy.orm import relationship
from .base import BaseModel, Base


# The labels a new space starts with, labels of the space (for any task). The space
# keeps its own list afterwards (Settings of the space in the web app).
DEFAULT_LABELS = (
    ("bug", "#e11d48"),     # something is broken
    ("feature", "#059669"), # something new: a capability that is not there yet
    ("docs", "#0284c7"),    # documentation
    ("infra", "#475569"),   # servers, deploys, tooling
    ("urgent", "#dc2626"),  # needs attention before anything else
)


task_labels = Table(
    "task_labels",
    Base.metadata,
    Column("task_id", String(36), ForeignKey("tasks.id"), primary_key=True),
    Column("label_id", String(36), ForeignKey("labels.id"), primary_key=True),
)


class Label(BaseModel):
    __tablename__ = "labels"

    name = Column(String(100), nullable=False)
    color = Column(String(7), nullable=False)  # Hex color
    # NULL: a label of the space, for any task of it. Otherwise a label of that project,
    # for its tasks and those of its subprojects (`label_scope.py`).
    project_id = Column(String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    user_id = Column(String(36), nullable=True)  # creator; users live in the control database

    tasks = relationship("Task", secondary=task_labels, back_populates="labels")
