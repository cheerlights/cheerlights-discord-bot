"""Load and validate config.json, with environment variables for the secrets.

Secrets (bot token, webhook credentials, DB password) can be supplied through
environment variables instead of being stored in config.json. A non-empty
environment variable always wins over the file value.
"""
import json
import os

from src.db_conn import DRIVERS

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))   # /app in the container

# environment variable -> location of the value inside the config dict
ENV_OVERRIDES = {
    'DISCORD_BOT_TOKEN': ('discord', 'bot_token'),
    'CHEERLIGHTS_WEBHOOK_USER': ('wh_user',),
    'CHEERLIGHTS_WEBHOOK_PASSWORD': ('wh_password',),
    'DB_PASSWORD': ('database', 'credentials', 'password'),
}


class ConfigError(Exception):
    """The configuration is missing something or has a bad value (message lists every problem)."""


def _get(cfg, *path):
    """Return the value at cfg[path[0]][path[1]]..., or None if any step is missing."""

    for key in path:
        if not isinstance(cfg, dict) or key not in cfg:
            return None
        cfg = cfg[key]
    return cfg


def _set(cfg, path, value):
    for key in path[:-1]:
        cfg = cfg.setdefault(key, {})
    cfg[path[-1]] = value


def find_data_file(name):
    """Locate config.json or block_list.json.

    In the container both are bind-mounted next to the bot (/app/<name>). In the
    development tree the single copy lives in data/<name>. The first one that
    exists wins; if neither exists the project-root path is returned, so the
    error message names the place the file is normally expected.
    """

    for folder in (PROJECT_ROOT, os.path.join(PROJECT_ROOT, 'data')):
        candidate = os.path.join(folder, name)
        if os.path.exists(candidate):
            return candidate

    return os.path.join(PROJECT_ROOT, name)


def load_config(config_file=None):
    """Read the JSON config file and apply environment-variable overrides. Does not validate.

    config_file: path to read; by default find_data_file('config.json').
    """

    with open(config_file or find_data_file('config.json'), "r") as read_file:
        cfg = json.load(read_file)

    for env_name, path in ENV_OVERRIDES.items():
        value = os.environ.get(env_name)
        if value:
            _set(cfg, path, value)

    return cfg


def _missing(cfg, *path):
    """Problem text if cfg[path] is missing/empty, else None."""

    value = _get(cfg, *path)
    if value is None or (isinstance(value, str) and not value.strip()):
        name = '.'.join(path)
        env_name = next((env for env, p in ENV_OVERRIDES.items() if p == path), None)
        hint = f" (or set {env_name})" if env_name else ""
        return f"missing or empty: {name}{hint}"


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def database_problems(cfg):
    """List of problems with the 'database' section (empty list if it is fine)."""

    rdbms_type = _get(cfg, 'database', 'rdbms_type')

    if rdbms_type not in DRIVERS:
        return [f"database.rdbms_type must be one of {', '.join(DRIVERS)} (got {rdbms_type!r})"]

    # SQLite only needs a file path; the others need a full set of credentials
    required = ('db',) if rdbms_type == 'sqlite' else ('username', 'password', 'host', 'db')

    return [p for p in (_missing(cfg, 'database', 'credentials', key) for key in required) if p]


def bot_problems(cfg):
    """List of problems with everything the bot needs (database only if logging is enabled)."""

    problems = []

    if not isinstance(_get(cfg, 'logging_enabled'), bool):
        problems.append("logging_enabled must be true or false")

    msg_wait_time = _get(cfg, 'msg_wait_time')
    if not _is_number(msg_wait_time) or msg_wait_time < 0:
        problems.append("msg_wait_time must be a number >= 0 (seconds)")

    button_timeout = _get(cfg, 'button_timeout')
    if not _is_number(button_timeout) or button_timeout <= 0:
        problems.append("button_timeout must be a number > 0 (seconds)")

    for path in (('discord', 'bot_token'), ('discord', 'server_id'),
                 ('cl_wh',), ('wh_user',), ('wh_password',)):
        problem = _missing(cfg, *path)
        if problem:
            problems.append(problem)

    if _get(cfg, 'logging_enabled') is True:
        problems.extend(database_problems(cfg))

    return problems


def _raise_if(problems):
    if problems:
        raise ConfigError("\n - " + "\n - ".join(problems))


def validate(cfg):
    """Raise ConfigError listing every problem with the bot configuration."""

    _raise_if(bot_problems(cfg))


def validate_database(cfg):
    """Raise ConfigError listing every problem with the database configuration."""

    _raise_if(database_problems(cfg))
