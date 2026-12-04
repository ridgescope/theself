"""Add the projects.parent_id column to a database created before subprojects existed.

`Base.metadata.create_all()` never adds columns to existing tables, and the
Project model selects every column, so without this column no project can be
read. `init_db()` therefore runs this on every start; it is a no-op once applied.
"""
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine


def migrate(engine: Engine) -> bool:
    """Returns True if the column was added."""
    with engine.begin() as conn:
        columns = {column["name"] for column in inspect(conn).get_columns("projects")}
        if "parent_id" in columns:
            return False
        conn.execute(text("ALTER TABLE projects ADD COLUMN parent_id VARCHAR(36) NULL"))
        return True
