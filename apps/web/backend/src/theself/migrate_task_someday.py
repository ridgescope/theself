"""Add the tasks.someday column to a database created before it existed.

`Base.metadata.create_all()` never adds columns to existing tables, and the
Task model selects every column, so without this column no task can be read.
`init_db()` therefore runs this on every start; it is a no-op once applied.
"""
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine


def migrate(engine: Engine) -> bool:
    """Returns True if the column was added."""
    with engine.begin() as conn:
        columns = {column["name"] for column in inspect(conn).get_columns("tasks")}
        if "someday" in columns:
            return False
        conn.execute(text("ALTER TABLE tasks ADD COLUMN someday BOOLEAN NOT NULL DEFAULT 0"))
        return True
