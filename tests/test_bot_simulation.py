#!/usr/bin/env python
"""Offline simulation of cheerlights_bot.py and src/db_conn.py.

SAFE BY DESIGN: copies the bot into a scratch workspace with its own test
config (SQLite DB, fake token, webhook/ThingSpeak pointed at a local stub
HTTP server). The live config.json, SQL Server, Discord and the real
CheerLights webhook are never used.

Run:  python tests/test_bot_simulation.py [workspace_dir]
"""
import asyncio
import base64
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

PROJECT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
WS = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp(prefix="clbot_sim_")
os.makedirs(WS, exist_ok=True)

WH_USER, WH_PASS = "testuser", "testpass"

# ---------------------------------------------------------------- stub server
STUB = {}

def reset_stub():
    STUB.update(webhook_status=200, webhook_delay=0, api_status=200, api_delay=0,
                api_body={"field2": "#00FFFF"}, posts=[])

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _reply(self, status, body=b"{}"):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        STUB["posts"].append((json.loads(self.rfile.read(length)), self.headers.get("Authorization")))
        time.sleep(STUB["webhook_delay"])
        try:
            self._reply(STUB["webhook_status"])
        except OSError:
            pass  # client timed out and hung up

    def do_GET(self):
        time.sleep(STUB["api_delay"])
        try:
            self._reply(STUB["api_status"], json.dumps(STUB["api_body"]).encode())
        except OSError:
            pass

server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{server.server_address[1]}"

# ------------------------------------------------------------------ workspace
ENV_NAMES = ("DISCORD_BOT_TOKEN", "CHEERLIGHTS_WEBHOOK_USER", "CHEERLIGHTS_WEBHOOK_PASSWORD", "DB_PASSWORD")
RUN_CALLS = []   # tokens passed to Bot.run: importing the bot must never call it

class Skip(Exception):
    pass

def make_env(logging_enabled=True, db_path=None, blocked=("999",), mutate=None, env=None, data_dir=False):
    """Fresh workspace + freshly imported bot module. Returns (bot, db_path).

    mutate: function applied to the config dict before it is written.
    data_dir: put config.json / block_list.json in <workspace>/data/ only (like the dev tree), not next to the bot (like the container).
    env: environment variables to set while the bot module is imported (secret vars are cleared otherwise).
    """
    reset_stub()
    del RUN_CALLS[:]
    shutil.rmtree(WS, ignore_errors=True)
    os.makedirs(WS)
    shutil.copytree(os.path.join(PROJECT, "src"), os.path.join(WS, "src"),
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(os.path.join(PROJECT, "cheerlights_bot.py"), WS)

    real_db = os.path.join(WS, "test.db")
    config = {
        "logging_enabled": logging_enabled, "msg_wait_time": 30, "button_timeout": 15,
        "discord": {"bot_token": "fake-token", "server_id": "1"},
        "cl_wh": BASE + "/webhook", "wh_user": WH_USER, "wh_password": WH_PASS,
        "database": {"rdbms_type": "sqlite",
                     "credentials": {"username": "", "password": "", "host": "",
                                     "db": db_path or "test.db"}},
    }
    if mutate:
        mutate(config)
    files_dir = os.path.join(WS, "data") if data_dir else WS   # data_dir: the real dev-tree layout
    os.makedirs(files_dir, exist_ok=True)
    with open(os.path.join(files_dir, "config.json"), "w") as f:
        json.dump(config, f)
    with open(os.path.join(files_dir, "block_list.json"), "w") as f:
        json.dump({"block_list": [{"userid": u, "username": "x"} for u in blocked]}, f)

    import sqlalchemy as db
    engine = db.create_engine("sqlite:///" + real_db)
    meta = db.MetaData()
    db.Table('cheerlights_logs', meta,   # same columns as src/db_create.py
             db.Column('application', db.String(50)), db.Column('username', db.String(500)),
             db.Column('userid', db.String(500)), db.Column('message', db.String(500)),
             db.Column('color', db.String(500)),
             db.Column('dt_stamp', db.DateTime, server_default=db.func.now()))
    meta.create_all(engine)

    import discord
    discord.Bot.run = lambda self, token: RUN_CALLS.append(token)   # safety net: never connect to Discord

    asyncio.set_event_loop(asyncio.new_event_loop())   # asyncio.run() in earlier tests clears it
    os.chdir(WS)
    if WS not in sys.path:
        sys.path.insert(0, WS)

    saved_env = {name: os.environ.pop(name, None) for name in ENV_NAMES}
    os.environ.update(env or {})
    try:
        spec = importlib.util.spec_from_file_location("bot_under_test", os.path.join(WS, "cheerlights_bot.py"))
        bot = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bot)
    finally:
        for name in ENV_NAMES:
            os.environ.pop(name, None)
            if saved_env[name] is not None:
                os.environ[name] = saved_env[name]

    bot.CHEERLIGHTS_API_URL = BASE + "/api"
    bot.HTTP_TIMEOUT = 1
    return bot, real_db

def log_rows(db_path):
    import sqlalchemy as db
    with db.create_engine("sqlite:///" + db_path).connect() as c:
        return c.execute(db.text("SELECT application, username, userid, message, color FROM cheerlights_logs")).fetchall()

class FakeUser:
    id = 111
    def __str__(self):
        return "tester"

class FakeInteraction:
    def __init__(self):
        self.user = FakeUser()
        self.sent = []
        async def defer(**kw): pass
        async def send(*a, **kw): self.sent.append(kw)
        self.response = SimpleNamespace(defer=defer)
        self.followup = SimpleNamespace(send=send)

def expect_basic_auth(header):
    assert header == "Basic " + base64.b64encode(f"{WH_USER}:{WH_PASS}".encode()).decode(), header

# ---------------------------------------------------------------------- tests
def test_color_select_layout():
    bot, _ = make_env()
    async def run():
        view = bot.ColorSelect()
        assert [b.label for b in view.children] == [c.title() for c in bot.COLOR_PICK]
        assert [b.row for b in view.children] == [0]*4 + [1]*4 + [2]*3
        assert all(isinstance(b, bot.ColorButton) for b in view.children)
    asyncio.run(run())

def test_set_color_success_then_rate_limited():
    bot, db_path = make_env()
    e = bot.set_color("cyan", "tester", "111")
    assert e.title == "Setting CheerLights to Color" and e.description == "cyan"
    assert len(STUB["posts"]) == 1
    payload, auth = STUB["posts"][0]
    assert payload == {"source": "discord", "colours": ["cyan"], "username": "tester"}
    expect_basic_auth(auth)
    rows = log_rows(db_path)
    assert len(rows) == 1 and rows[0][0] == "discord" and rows[0][4] == "cyan"
    assert rows[0][3].startswith("command: set_color | status: Set @CheerLights to cyan on ")
    e2 = bot.set_color("red", "tester", "111")
    assert e2.title == "Too Fast!" and len(STUB["posts"]) == 1

def test_rate_limit_expires_and_prunes_stale_entries():
    bot, _ = make_env()
    assert bot.set_color("red", "tester", "111").title == "Setting CheerLights to Color"
    bot.rate_limiter["222"] = time.time() - 100             # long expired
    bot.rate_limiter["111"] -= 31                           # msg_wait_time is 30 -> expired
    assert bot.set_color("red", "tester", "111").title == "Setting CheerLights to Color"
    assert len(STUB["posts"]) == 2
    assert "222" not in bot.rate_limiter and "111" in bot.rate_limiter

def test_rate_limit_survives_a_restart():
    bot, _ = make_env()
    assert bot.set_color("red", "tester", "111").title == "Setting CheerLights to Color"
    with open(bot.RATE_LIMIT_FILE) as f:
        assert list(json.load(f)) == ["111"]
    bot.rate_limiter.clear()                                # what a restart does to the in-memory state
    bot.load_rate_limiter()
    assert "111" in bot.rate_limiter
    assert bot.set_color("red", "tester", "111").title == "Too Fast!" and len(STUB["posts"]) == 1

def test_failed_send_is_removed_from_the_saved_limiter():
    bot, _ = make_env()
    STUB["webhook_status"] = 500
    assert bot.set_color("red", "tester", "111").title == "Error"
    with open(bot.RATE_LIMIT_FILE) as f:
        assert json.load(f) == {}

def test_load_rate_limiter_ignores_expired_future_and_bad_data():
    bot, _ = make_env()
    os.makedirs(os.path.dirname(bot.RATE_LIMIT_FILE), exist_ok=True)
    now = time.time()
    with open(bot.RATE_LIMIT_FILE, "w") as f:
        json.dump({"old": now - 100, "future": now + 1000, "ok": now - 5, "bad": "x"}, f)
    bot.load_rate_limiter()
    assert set(bot.rate_limiter) == {"ok"}
    for text in ("not json", "[1, 2]", ""):
        bot.rate_limiter.clear()
        with open(bot.RATE_LIMIT_FILE, "w") as f:
            f.write(text)
        bot.load_rate_limiter()
        assert bot.rate_limiter == {}
    os.remove(bot.RATE_LIMIT_FILE)
    bot.load_rate_limiter()                                 # missing file: fresh start, no error
    assert bot.rate_limiter == {}

def test_unwritable_state_file_does_not_break_set_color():
    bot, _ = make_env()
    bot.RATE_LIMIT_FILE = os.path.join(WS, "test.db", "state", "rate_limits.json")   # parent is a file
    assert bot.set_color("red", "tester", "111").title == "Setting CheerLights to Color"
    assert bot.set_color("red", "tester", "111").title == "Too Fast!"       # still limited in memory

def test_rate_limit_is_per_user():
    bot, _ = make_env()
    assert bot.set_color("red", "a", "111").title == "Setting CheerLights to Color"
    assert bot.set_color("red", "b", "222").title == "Setting CheerLights to Color"
    assert bot.set_color("red", "a", "111").title == "Too Fast!"
    assert len(STUB["posts"]) == 2

def test_logging_disabled_writes_no_rows():
    bot, db_path = make_env(logging_enabled=False)          # DB is up, logging is off
    assert bot.set_color("red", "tester", "111").title == "Setting CheerLights to Color"
    assert bot.set_color("red", "bad", "999").title == "User Blocked"
    assert log_rows(db_path) == []

async def ticks_while(coro):
    """Count 50 ms event-loop ticks that happen while coro runs. A blocked loop yields ~0."""
    task = asyncio.ensure_future(coro)
    ticks = 0
    while not task.done():
        await asyncio.sleep(0.05)
        ticks += 1
    await task
    return ticks

def test_slow_webhook_does_not_block_event_loop():
    bot, _ = make_env()
    STUB["webhook_delay"] = 0.8          # slower than the loop tick, faster than HTTP_TIMEOUT (1 s)
    async def run():
        inter = FakeInteraction()
        ticks = await ticks_while(bot.ColorSelect().children[0].callback(inter))
        assert inter.sent[0]["embed"].title == "Setting CheerLights to Color"
        assert ticks >= 8, f"event loop was blocked (only {ticks} ticks in ~0.8 s)"
    asyncio.run(run())

def test_slow_api_does_not_block_event_loop():
    bot, _ = make_env()
    STUB["api_delay"] = 0.8
    async def run():
        inter = FakeInteraction()
        ticks = await ticks_while(bot.MainMenu().children[0].callback(inter))
        assert inter.sent[0]["embed"].description == "cyan"
        assert ticks >= 8, f"event loop was blocked (only {ticks} ticks in ~0.8 s)"
    asyncio.run(run())

def test_different_users_are_handled_in_parallel():
    bot, _ = make_env()
    bot.HTTP_TIMEOUT = 5                 # this test needs a delay longer than the usual 1 s test timeout
    STUB["webhook_delay"] = 1.0          # in parallel ~1 s; one after the other would be >= 2 s
    class User2(FakeUser):
        id = 222
    async def run():
        i1, i2 = FakeInteraction(), FakeInteraction()
        i2.user = User2()
        view = bot.ColorSelect()
        start = time.time()
        await asyncio.gather(view.children[0].callback(i1), view.children[1].callback(i2))
        elapsed = time.time() - start
        assert i1.sent[0]["embed"].title == i2.sent[0]["embed"].title == "Setting CheerLights to Color"
        assert elapsed < 1.8, f"requests were serialized ({elapsed:.2f}s for two 1.0 s calls)"
    asyncio.run(run())

def test_concurrent_clicks_from_one_user_send_only_once():
    bot, _ = make_env()
    STUB["webhook_delay"] = 0.4          # keep the first send in flight while the second click arrives
    async def run():
        i1, i2 = FakeInteraction(), FakeInteraction()
        view = bot.ColorSelect()
        await asyncio.gather(view.children[0].callback(i1), view.children[1].callback(i2))
        titles = sorted([i1.sent[0]["embed"].title, i2.sent[0]["embed"].title])
        assert titles == ["Setting CheerLights to Color", "Too Fast!"], titles
        assert len(STUB["posts"]) == 1
    asyncio.run(run())

def test_button_callback_sends_color():
    bot, _ = make_env()
    async def run():
        view = bot.ColorSelect()
        btn = view.children[5]                      # Oldlace
        inter = FakeInteraction()
        await btn.callback(inter)
        assert inter.sent[0]["embed"].description == "oldlace"
        assert STUB["posts"][0][0]["colours"] == ["oldlace"]
    asyncio.run(run())

def test_blocked_user():
    bot, db_path = make_env(blocked=("999",))
    e = bot.set_color("red", "bad", "999")
    assert e.title == "User Blocked" and STUB["posts"] == []
    rows = log_rows(db_path)
    assert len(rows) == 1 and rows[0][3] == "User Blocked" and rows[0][4] == ""

def test_block_list_is_a_set():
    bot, _ = make_env(blocked=("999", "888"))
    assert bot.get_block_list() == {"999", "888"}

def test_webhook_failure_reports_error_and_allows_retry():
    bot, db_path = make_env()
    STUB["webhook_status"] = 500
    e = bot.set_color("red", "tester", "111")
    assert e.title == "Error"
    STUB["webhook_status"] = 200
    e = bot.set_color("red", "tester", "111")           # immediate retry must not be rate limited
    assert e.title == "Setting CheerLights to Color", e.title
    msgs = [r[3] for r in log_rows(db_path)]
    assert "webhook failed for red" in msgs[0] and msgs[1].startswith("command: set_color | status: Set @")

def test_webhook_timeout():
    bot, _ = make_env()
    STUB["webhook_delay"] = 3
    start = time.time()
    e = bot.set_color("red", "tester", "111")
    assert e.title == "Error" and time.time() - start < 2.5

def test_get_color_success_and_unmapped():
    bot, db_path = make_env()
    async def run():
        view = bot.MainMenu()
        inter = FakeInteraction()
        await view.children[0].callback(inter)
        e = inter.sent[0]["embed"]
        assert e.title == "Current CheerLights Color" and e.description == "cyan"
        STUB["api_body"] = {"field2": "#123456"}
        inter = FakeInteraction()
        await view.children[0].callback(inter)
        assert inter.sent[0]["embed"].description == "#123456"
    asyncio.run(run())
    rows = log_rows(db_path)
    assert [r[4] for r in rows] == ["cyan", "#123456"] and rows[0][3] == "Get Color"

def test_get_color_api_failure():
    bot, db_path = make_env()
    STUB["api_status"] = 500
    async def run():
        inter = FakeInteraction()
        await bot.MainMenu().children[0].callback(inter)
        assert inter.sent[0]["embed"].title == "Error"
    asyncio.run(run())
    assert log_rows(db_path) == []

def test_db_down_with_logging_enabled_exits():
    try:
        make_env(logging_enabled=True, db_path="/nonexistent_dir_xyz/x.db")
    except SystemExit as e:
        assert "database is unavailable" in str(e)
    else:
        raise AssertionError("expected SystemExit")

def test_db_down_with_logging_disabled_still_works():
    bot, _ = make_env(logging_enabled=False, db_path="/nonexistent_dir_xyz/x.db")
    assert bot.cheerlights_log is None
    bot.log_event("m", "a", "1", "red")          # no-op, must not raise
    assert bot.set_color("red", "tester", "111").title == "Setting CheerLights to Color"

def test_log_insert_failure_is_swallowed():
    bot, db_path = make_env()
    original = bot.dbf.insert_sql        # src.db_functions is shared via sys.modules: restore it
    bot.dbf.insert_sql = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db gone"))
    try:
        assert bot.set_color("red", "tester", "111").title == "Setting CheerLights to Color"
    finally:
        bot.dbf.insert_sql = original

def test_db_conn_escapes_password_and_rejects_unknown_type():
    bot, _ = make_env()
    from sqlalchemy.engine import make_url
    pw = "p@ss:w/rd#1"
    cfg = {"database": {"rdbms_type": "mssql",
                        "credentials": {"username": "u", "password": pw, "host": "h", "db": "d"}}}
    engine = bot.dbc.db_connection(cfg)
    assert engine.url.drivername == "mssql+pymssql" and engine.url.password == pw
    assert make_url(engine.url.render_as_string(hide_password=False)).password == pw
    cfg["database"]["rdbms_type"] = "oracle"
    try:
        bot.dbc.db_connection(cfg)
    except ValueError as e:
        assert "oracle" in str(e)
    else:
        raise AssertionError("expected ValueError")

def test_find_data_file_prefers_root_then_data_then_names_the_root():
    bot, _ = make_env()                                    # files next to the bot, like the container
    s = bot.settings
    root_cfg, data_cfg = os.path.join(WS, "config.json"), os.path.join(WS, "data", "config.json")
    assert s.find_data_file("config.json") == root_cfg
    os.makedirs(os.path.join(WS, "data"), exist_ok=True)
    shutil.copy(root_cfg, data_cfg)
    assert s.find_data_file("config.json") == root_cfg     # both exist: root wins
    os.remove(root_cfg)
    assert s.find_data_file("config.json") == data_cfg     # only data/ exists: dev-tree layout
    os.remove(data_cfg)
    assert s.find_data_file("config.json") == root_cfg     # neither: error messages name the usual place

def test_bot_works_with_config_only_in_data_dir():
    bot, db_path = make_env(data_dir=True, blocked=("999",))
    assert not os.path.exists(os.path.join(WS, "config.json"))
    assert not os.path.exists(os.path.join(WS, "block_list.json"))
    assert bot.BLOCK_LIST_FILE == os.path.join(WS, "data", "block_list.json")
    assert bot.set_color("red", "bad", "999").title == "User Blocked"
    assert bot.set_color("red", "tester", "111").title == "Setting CheerLights to Color"

def test_missing_config_exits_with_a_clear_message():
    try:
        make_env(mutate=lambda c: None, data_dir=True)     # build a valid env first...
    except SystemExit:
        raise AssertionError("valid config should load")
    os.remove(os.path.join(WS, "data", "config.json"))
    spec = importlib.util.spec_from_file_location("bot_missing_cfg", os.path.join(WS, "cheerlights_bot.py"))
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except SystemExit as e:
        assert "Could not read the configuration file" in str(e) and "config.json" in str(e)
    else:
        raise AssertionError("expected SystemExit")

def test_config_example_is_complete_and_valid():
    bot, _ = make_env()
    with open(os.path.join(PROJECT, "config.example.json")) as f:
        example = json.load(f)
    bot.settings.validate(example)                          # every required key is present (placeholders are non-empty)
    assert example["database"]["rdbms_type"] in bot.dbc.DRIVERS
    live_shaped = {"logging_enabled", "msg_wait_time", "button_timeout", "discord", "cl_wh", "wh_user", "wh_password", "database"}
    assert set(example) == live_shaped and set(example["discord"]) == {"bot_token", "server_id"}
    assert set(example["database"]["credentials"]) == {"username", "password", "host", "db"}

def test_thingspeak_url_uses_https():
    with open(os.path.join(PROJECT, "cheerlights_bot.py")) as f:
        source = f.read()
    assert "CHEERLIGHTS_API_URL = 'https://api.thingspeak.com/" in source

def test_importing_the_bot_does_not_start_it():
    make_env()
    assert RUN_CALLS == []

def test_settings_lists_every_problem():
    bot, _ = make_env()
    bad = {"logging_enabled": "yes", "msg_wait_time": -1, "button_timeout": 0,
           "discord": {"bot_token": "  "}, "cl_wh": "", "wh_user": "u",
           "database": {"rdbms_type": "oracle"}}
    try:
        bot.settings.validate(bad)
    except bot.settings.ConfigError as e:
        msg = str(e)
        for expected in ("logging_enabled", "msg_wait_time", "button_timeout", "discord.bot_token",
                         "DISCORD_BOT_TOKEN", "discord.server_id", "cl_wh", "wh_password",
                         "CHEERLIGHTS_WEBHOOK_PASSWORD"):
            assert expected in msg, f"{expected!r} not reported in: {msg}"
    else:
        raise AssertionError("expected ConfigError")

def test_settings_database_rules():
    bot, _ = make_env()
    s = bot.settings
    base = {"logging_enabled": True, "msg_wait_time": 30, "button_timeout": 15,
            "discord": {"bot_token": "t", "server_id": "1"}, "cl_wh": "http://x", "wh_user": "u", "wh_password": "p"}
    # sqlite only needs a file path
    s.validate({**base, "database": {"rdbms_type": "sqlite", "credentials": {"db": "x.db"}}})
    # the others need everything, and the DB_PASSWORD hint is shown
    try:
        s.validate({**base, "database": {"rdbms_type": "mssql", "credentials": {"username": "u", "host": "h", "db": "d"}}})
    except s.ConfigError as e:
        assert "database.credentials.password" in str(e) and "DB_PASSWORD" in str(e)
    else:
        raise AssertionError("expected ConfigError")
    # logging disabled -> no database section needed at all
    s.validate({**base, "logging_enabled": False})

def test_settings_environment_overrides_file():
    bot, _ = make_env()
    saved = {n: os.environ.pop(n, None) for n in ENV_NAMES}
    os.environ.update({"DISCORD_BOT_TOKEN": "env-token", "DB_PASSWORD": "env-db-pass",
                       "CHEERLIGHTS_WEBHOOK_USER": "env-user", "CHEERLIGHTS_WEBHOOK_PASSWORD": "env-pass"})
    try:
        cfg = bot.settings.load_config(os.path.join(WS, "config.json"))
    finally:
        for n in ENV_NAMES:
            os.environ.pop(n, None)
            if saved[n] is not None:
                os.environ[n] = saved[n]
    assert cfg["discord"]["bot_token"] == "env-token" and cfg["database"]["credentials"]["password"] == "env-db-pass"
    assert cfg["wh_user"] == "env-user" and cfg["wh_password"] == "env-pass"

def test_bot_exits_on_invalid_config():
    try:
        make_env(mutate=lambda c: c["discord"].update(bot_token=""))
    except SystemExit as e:
        assert "Invalid configuration" in str(e) and "discord.bot_token" in str(e)
    else:
        raise AssertionError("expected SystemExit")

def test_bot_token_can_come_from_environment():
    bot, _ = make_env(mutate=lambda c: c["discord"].update(bot_token=""), env={"DISCORD_BOT_TOKEN": "env-token"})
    assert bot.TOKEN == "env-token"

def test_bot_does_not_connect_to_db_when_logging_disabled():
    bot, _ = make_env(logging_enabled=False)          # DB exists, but must not be opened
    assert bot.db_engine is None and bot.cheerlights_log is None

def test_helpers():
    bot, _ = make_env()
    assert bot.HEX_TO_COLOR["#00FFFF"] == "cyan" and len(bot.HEX_TO_COLOR) == len(bot.COLOR_PICK)
    assert bot.hex_to_int("#FF00FF") == 0xFF00FF
    plain = bot.make_embed("t", "d")
    colored = bot.make_embed("t", "d", "#FF0000")
    assert plain.title == "t" and plain.description == "d" and plain.colour is None
    assert colored.colour.value == 0xFF0000
    assert bot.user_info(FakeInteraction()) == ("tester", "111")

def test_db_functions_helpers():
    bot, db_path = make_env()
    dbf, engine, table = bot.dbf, bot.db_engine, bot.cheerlights_log
    dbf.insert_sql(engine, table.insert(), [{"application": "t", "username": "u", "userid": "1", "message": "m", "color": "red"}])
    assert [tuple(r) for r in log_rows(db_path)] == [("t", "u", "1", "m", "red")]     # committed, visible to a new connection
    dbf.exec_sql(engine, "UPDATE cheerlights_logs SET color = 'blue'")                # raw strings are accepted
    assert [r[0] for r in dbf.select_sql(engine, "SELECT color FROM cheerlights_logs")] == ["blue"]
    # a failure part-way through rolls the whole call back: row 1 is valid, row 2 violates NOT NULL
    import sqlalchemy as db
    strict = db.Table("strict", db.MetaData(), db.Column("a", db.String, nullable=False))
    strict.create(engine)
    try:
        dbf.insert_sql(engine, strict.insert(), [{"a": "ok"}, {"a": None}])
    except db.exc.IntegrityError:
        pass
    else:
        raise AssertionError("expected IntegrityError")
    assert dbf.select_sql(engine, "SELECT * FROM strict") == []

def test_db_create_table_definition():
    make_env()
    import sqlalchemy as db
    from src import db_create
    table = db_create.define_tables(db.MetaData())
    assert table.name == "cheerlights_logs"
    assert [c.name for c in table.columns] == ["application", "username", "userid", "message", "color", "dt_stamp"]

def test_create_db_is_idempotent_on_sqlite():
    bot, _ = make_env()
    import types
    import sqlalchemy as db
    from src import db_create

    stubbed = False
    try:
        import sqlalchemy_utils  # noqa: F401
    except ImportError:
        # Not installed here: stand in for the two functions (SQLite only) so OUR logic is still exercised.
        # This does not test the real library.
        stub = types.ModuleType("sqlalchemy_utils")
        stub.database_exists = lambda url: os.path.exists(url.database)
        stub.create_database = lambda url: open(url.database, "a").close()
        sys.modules["sqlalchemy_utils"] = stub
        stubbed = True
        print("  (test_create_db: using a stand-in for sqlalchemy_utils)")

    try:
        cfg = {"database": {"rdbms_type": "sqlite", "credentials": {"db": "created.db"}}}
        db_create.create_db(cfg)
        db_create.create_db(cfg)       # second run must not fail
        engine = bot.dbc.db_connection(cfg)
        assert db.inspect(engine).has_table("cheerlights_logs")

        try:                           # invalid config is reported before anything is created
            db_create.create_db({"database": {"rdbms_type": "mssql", "credentials": {"db": "d"}}})
        except bot.settings.ConfigError as e:
            assert "database.credentials.username" in str(e)
        else:
            raise AssertionError("expected ConfigError")
    finally:
        if stubbed:
            del sys.modules["sqlalchemy_utils"]

# --------------------------------------------------------------------- runner
if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_")]
    failed = 0
    skipped = 0
    for name, fn in tests:
        try:
            fn()
            print("PASS", name)
        except Skip as why:
            skipped += 1
            print("SKIP", name, f"({why})")
        except Exception:
            failed += 1
            print("FAIL", name)
            traceback.print_exc()
    print(f"\n{len(tests) - failed - skipped}/{len(tests)} passed, {skipped} skipped, {failed} failed")
    sys.exit(1 if failed else 0)
