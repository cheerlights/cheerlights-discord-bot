import os

import sqlalchemy
from sqlalchemy.engine import URL

# rdbms_type (from config.json) -> SQLAlchemy driver name.
# SQLAlchemy imports the driver lazily, so only the one in use must be installed.
DRIVERS = {
    'mssql': 'mssql+pymssql',            # SQL Server
    'mysql': 'mysql+pymysql',            # MySQL/MariaDB
    'postgresql': 'postgresql+psycopg2', # PostgreSQL
    'sqlite': 'sqlite',                  # SQLite
}


def db_connection(cfg):
    """Build a SQLAlchemy engine from the 'database' section of the config.

    cfg: parsed config dict (see src/settings.py: load_config).
    """

    rdbms_type = cfg['database']['rdbms_type']
    creds = cfg['database']['credentials']

    try:
        drivername = DRIVERS[rdbms_type]
    except KeyError:
        raise ValueError(
            f"Unsupported rdbms_type '{rdbms_type}'. Use one of: {', '.join(DRIVERS)}"
        ) from None

    if rdbms_type == 'sqlite':
        # 'db' is a file path (relative paths are resolved from the project root)
        db_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', creds['db']))
        db_uri = URL.create(drivername, database=db_path)
    else:
        # URL.create escapes special characters (@ : /) in the password
        db_uri = URL.create(
            drivername,
            username=creds['username'],
            password=creds['password'],
            host=creds['host'],
            database=creds['db'],
        )

    return sqlalchemy.create_engine(db_uri)
