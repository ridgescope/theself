from sqlalchemy import Column, String, Text, Date, Integer, Boolean, DateTime, ForeignKey, Index, UniqueConstraint
from sqlalchemy.orm import relationship
from .base import BaseModel
from .label import task_labels


class Task(BaseModel):
    __tablename__ = "tasks"

    title = Column(String(500), nullable=False)
    description = Column(Text, nullable=True)
    due_date = Column(Date, nullable=True)
    priority = Column(Integer, nullable=True)  # 1-4
    project_id = Column(String(36), ForeignKey("projects.id"), nullable=True)
    # Section of the project the task is filed under; NULL for a task outside any section.
    section_id = Column(String(36), ForeignKey("sections.id"), nullable=True)
    # An optional state of an open task, one of the statuses of its space ("In progress", "Waiting", ...).
    # NULL for most tasks; cleared when the task is completed.
    status_id = Column(String(36), ForeignKey("statuses.id", ondelete="SET NULL"), nullable=True)
    duration = Column(Integer, nullable=True)  # estimated duration in minutes
    # "Do it some day": scheduled without a date. Mutually exclusive with due_date; never overdue.
    someday = Column(Boolean, default=False, nullable=False, server_default="0")
    completed = Column(Boolean, default=False)
    completed_at = Column(DateTime, nullable=True)
    deleted = Column(Boolean, default=False)
    user_id = Column(String(36), nullable=True)  # creator; users live in the control database

    # Raised by every change of the task itself (not of its place in a list): an
    # edit can say which version it was made from and be refused if the task moved on.
    version = Column(Integer, nullable=False, default=1, server_default="1")
    # Who created the task and who changed it last: a person or an agent. The id
    # (a user id or an agent grant id) is the identity; the name is a snapshot for display.
    created_by_type = Column(String(20), nullable=True)
    created_by_id = Column(String(36), nullable=True)
    created_by_name = Column(String(255), nullable=True)
    updated_by_type = Column(String(20), nullable=True)
    updated_by_id = Column(String(36), nullable=True)
    updated_by_name = Column(String(255), nullable=True)

    project = relationship("Project", back_populates="tasks")
    section = relationship("Section")
    # Joined: every answer about a task says its status
    status = relationship("Status", lazy="joined")
    labels = relationship("Label", secondary=task_labels, back_populates="tasks")
    positions = relationship("TaskPosition", back_populates="task", cascade="all, delete-orphan")


POSITIONS_CONTEXT_INDEX = "ix_task_positions_context"


class TaskPosition(BaseModel):
    __tablename__ = "task_positions"
    __table_args__ = (
        # A task has at most one position in a given ordering context
        UniqueConstraint("task_id", "context_type", "context_key", name="uq_task_positions_task_context"),
        # A context is read in order: the unique key starts with the task and does not serve that
        Index(POSITIONS_CONTEXT_INDEX, "context_type", "context_key", "position"),
    )

    task_id = Column(String(36), ForeignKey("tasks.id"), nullable=False)
    context_type = Column(String(50), nullable=False)  # 'project' or 'ongoing'
    context_key = Column(String(100), nullable=False)  # a project id or 'inbox'; 'ongoing'
    position = Column(Integer, nullable=False)

    task = relationship("Task", back_populates="positions")
