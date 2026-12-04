"""Add the tasks.section_id column to a database created before sections existed.

`Base.metadata.create_all()` creates the new `sections` table but never adds
columns to existing tables, and the Task model selects every column, so without
this column no task can be read. `init_db()` therefore runs this on every start;
it is a no-op once applied.
"""
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine


def migrate(engine: Engine) -> bool:
    """Returns True if the column was added."""
    with engine.begin() as conn:
        columns = {column["name"] for column in inspect(conn).get_columns("tasks")}
        if "section_id" in columns:
            return False
        conn.execute(text("ALTER TABLE tasks ADD COLUMN section_id VARCHAR(36) NULL"))
        return True
