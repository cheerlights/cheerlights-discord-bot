"""One-off helper: create the logging database (if needed) and the cheerlights_logs table.

Run from the project root:   python -m src.db_create
Reads config.json (and DB_PASSWORD from the environment, if set).
"""
import sys

import sqlalchemy as db
from sqlalchemy import func

from src import db_conn as dbc
from src import settings


def define_tables(metadata):
    """Add the cheerlights_logs table definition to a MetaData object and return the table."""

    return db.Table('cheerlights_logs', metadata,
        db.Column('application', db.String(50)),
        db.Column('username', db.String(500)),
        db.Column('userid', db.String(500)),
        db.Column('message', db.String(500)),
        db.Column('color', db.String(500)),
        db.Column('dt_stamp', db.DateTime, server_default=func.now()),
    )


def create_db(cfg=None):
    """Create the database if it doesn't exist, then the table if it doesn't exist."""

    from sqlalchemy_utils import database_exists, create_database  # only needed for this one-off script

    if cfg is None:
        cfg = settings.load_config()
    settings.validate_database(cfg)

    engine = dbc.db_connection(cfg)

    if database_exists(engine.url):
        print("Database already exists.")
    else:
        print("Creating Database....")
        create_database(engine.url)

    print("Creating Tables....")
    metadata = db.MetaData()
    define_tables(metadata)
    metadata.create_all(engine)  # skips tables that already exist

    print("Done.")


def main():
    try:
        create_db()
    except Exception as e:
        sys.exit(f"Could not create the database: {e}")


if __name__ == "__main__":
    main()
