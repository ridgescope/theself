from sqlalchemy import Boolean, Column, ForeignKey, Integer, String
from .base import BaseModel


class Section(BaseModel):
    """A named group of tasks inside a project."""

    __tablename__ = "sections"

    name = Column(String(255), nullable=False)
    project_id = Column(String(36), ForeignKey("projects.id"), nullable=False)
    # Order among the sections of the project.
    position = Column(Integer, nullable=False, default=0)
    # Whether the section's tasks are hidden in the project view.
    collapsed = Column(Boolean, nullable=False, default=False)
    user_id = Column(String(36), nullable=True)  # creator; users live in the control database
