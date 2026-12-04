from sqlalchemy import Column, String, Integer, ForeignKey, Text
from sqlalchemy.orm import relationship
from .base import BaseModel


class Project(BaseModel):
    __tablename__ = "projects"

    name = Column(String(255), nullable=False)
    # Optional plain-text project description, edited by the user (or when the user explicitly asks).
    description = Column(Text, nullable=True)
    # Order among siblings: the projects that share the same parent_id.
    position = Column(Integer, nullable=False, default=0)
    # Parent project of a subproject; NULL for a top-level project.
    # Only one level of nesting exists: a subproject never has subprojects.
    parent_id = Column(String(36), ForeignKey("projects.id"), nullable=True)
    user_id = Column(String(36), nullable=True)  # creator; users live in the control database

    tasks = relationship("Task", back_populates="project")
