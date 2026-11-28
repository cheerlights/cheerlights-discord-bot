"""Small helpers around a SQLAlchemy engine. Each call runs in its own transaction."""
from sqlalchemy import text


def _statement(sql):
    """Accept either a SQLAlchemy statement or a raw SQL string."""

    return text(sql) if isinstance(sql, str) else sql


def insert_sql(engine, sql, values_list):
    """Execute an insert with a list of value dicts and commit."""

    with engine.begin() as connection:  # commits on success, rolls back on error
        connection.execute(_statement(sql), values_list)


def exec_sql(engine, sql):
    """Execute an update/insert/delete statement and commit. Returns nothing."""

    with engine.begin() as connection:
        connection.execute(_statement(sql))


def select_sql(engine, sql):
    """Execute a select and return all rows."""

    with engine.connect() as connection:
        return connection.execute(_statement(sql)).fetchall()
