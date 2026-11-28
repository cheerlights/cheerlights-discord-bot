#!/usr/bin/env python

#################################################################################

# CheerLights Discord Server Bot
# Developed by: Jeff Lehman, N8ACL
# Date: 04/18/2023
# Current Version: 8.0
# https://github.com/cheerlights/cheerlights-discord-bot
#
# Changes in 8.0 (rewrite of 6.0):
#   - Config is validated at startup (src/settings.py); secrets can come from environment variables
#   - Database is only used when logging_enabled is true; blocking work runs in worker threads
#   - Webhook/ThingSpeak calls have a timeout, failures are reported to the user and a failed send
#     doesn't start the rate-limit window; ThingSpeak is called over HTTPS
#   - Rate limiter is atomic and is saved to state/rate_limits.json, so it survives restarts

# Questions? Comments? Suggestions? Contact me one of the following ways:
# E-mail: n8acl@qsl.net
# Discord: Ravendos#7364
# Mastodon: @n8acl@mastodon.radio
# Website: https://www.qsl.net/n8acl

#############################
# Import Libraries
import asyncio
import json
import logging
import os
import sys
import threading
import time
from datetime import datetime
from typing import Optional

import discord  # Discord library (py-cord)
import requests
import sqlalchemy

# Our own modules (src/ sits next to this script, which Python puts on sys.path)
from src import db_conn as dbc
from src import db_functions as dbf
from src import settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("cheerlights_bot")

#############################
# Load and validate config (see src/settings.py; secrets may come from environment variables)

BLOCK_LIST_FILE = settings.find_data_file('block_list.json')

try:
    config = settings.load_config()
    settings.validate(config)
except settings.ConfigError as e:
    sys.exit(f"Invalid configuration:{e}")
except (OSError, ValueError) as e:
    sys.exit(f"Could not read the configuration file: {e}")

#############################
# Create Discord Bot
TOKEN = config['discord']['bot_token']
activity = discord.Activity(type=discord.ActivityType.listening, name='/cheerlights')
bot = discord.Bot(debug_guilds=[config['discord']['server_id']], activity=activity, status=discord.Status.online)

#############################
# set database connection (only needed when logging is enabled)

db_engine = None
cheerlights_log = None

if config['logging_enabled']:
    try:
        db_engine = dbc.db_connection(config)
        metadata = sqlalchemy.MetaData()
        metadata.reflect(bind=db_engine)
        cheerlights_log = metadata.tables['cheerlights_logs']
    except Exception as e:
        # Logging is required, so refuse to start rather than silently lose audit rows
        logger.error("Database Connection could not be established: %s", e)
        sys.exit("logging_enabled is true but the database is unavailable. Exiting.")

    logger.info("Database Connection established")
else:
    logger.info("logging_enabled is false, not connecting to a database.")

#############################
# Define Constants and State

CHEERLIGHTS_API_URL = 'https://api.thingspeak.com/channels/1417/field/2/last.json'
HTTP_TIMEOUT = 10  # seconds, for ThingSpeak and webhook calls
BUTTON_TIMEOUT = config['button_timeout']
BUTTONS_PER_ROW = 4

COLOR_PICK = {
    "red" : "#FF0000",
    "green" : "#008000",
    "blue" : "#0000FF",
    "cyan" :"#00FFFF",
    "white" : "#FFFFFF",
    "oldlace" : "#FDF5E6",
    "purple" : "#800080",
    "magenta" : "#FF00FF",
    "yellow" : "#FFFF00",
    "orange" : "#FFA500",
    "pink" : "#FFC0CB"
}

# Reverse lookup, built once: "#FF0000" -> "red"
HEX_TO_COLOR = {hex_code: name for name, hex_code in COLOR_PICK.items()}

# Where the rate limiter is saved so it survives restarts (/app/state in the container; mount a volume there)
RATE_LIMIT_FILE = os.path.join(settings.PROJECT_ROOT, 'state', 'rate_limits.json')

# user_id -> time.time() of their last send (wall clock, so it can be saved to disk).
# Shared between worker threads, so use the lock.
rate_limiter: dict[str, float] = {}
rate_limiter_lock = threading.Lock()

#############################
# Define Functions

def hex_to_int(hex_code: str) -> int:
    """'#FF00FF' -> integer color value for a Discord embed."""

    return int(hex_code.lstrip('#'), 16)

def make_embed(title: str, description: str, color: Optional[str] = None) -> discord.Embed:
    """Build an embed. color is an optional hex string such as '#FF0000'."""

    return discord.Embed(title=title, description=description,
                         color=hex_to_int(color) if color else None)

def user_info(interaction) -> tuple[str, str]:
    """Return (username, user id as a string) for whoever triggered the interaction."""

    return str(interaction.user), str(interaction.user.id)

def use_api() -> str:
    """Pull the latest color (hex string) from the CheerLights API."""

    r = requests.get(CHEERLIGHTS_API_URL, timeout=HTTP_TIMEOUT)
    r.raise_for_status()
    return r.json()['field2']

def send_to_webhook(msg: dict, wh_url: str) -> bool:
    """Post to the CheerLights webhook. Returns True on success, False on any failure."""

    try:
        response = requests.post(
            wh_url, data=json.dumps(msg),
            headers={'Content-Type': 'application/json'},
            auth=(config['wh_user'], config['wh_password']),
            timeout=HTTP_TIMEOUT
        )
        response.raise_for_status()
        return True
    except requests.RequestException as e:
        logger.warning("Webhook request failed: %s", e)
        return False

def log_event(log_message: str, author: str, user_id: str, color: str) -> None:
    """Insert an audit row into cheerlights_logs. Does nothing if logging is disabled or there is no DB."""

    if not config['logging_enabled'] or cheerlights_log is None:
        return

    sql = cheerlights_log.insert()
    values_list = [{
        'application': 'discord',
        'username' : author,
        'userid': user_id,
        'message': log_message,
        'color': color}]

    try:
        dbf.insert_sql(db_engine, sql, values_list)
    except Exception as e:
        # A logging failure must not break the user's command
        logger.error("Failed to write log row: %s", e)

def get_block_list() -> set[str]:
    """Return the set of blocked user IDs (strings). Re-read on every call so edits apply without a restart."""

    with open(BLOCK_LIST_FILE, "r") as read_file:
        blocked_users = json.load(read_file)

    return {user["userid"] for user in blocked_users["block_list"]}

def save_rate_limiter() -> None:
    """Write rate_limiter to RATE_LIMIT_FILE (caller holds the lock). A failure is logged, never raised."""

    tmp_file = RATE_LIMIT_FILE + ".tmp"
    try:
        os.makedirs(os.path.dirname(RATE_LIMIT_FILE), exist_ok=True)
        with open(tmp_file, "w") as write_file:
            json.dump(rate_limiter, write_file)
        os.replace(tmp_file, RATE_LIMIT_FILE)   # atomic: a crash never leaves a half-written file
    except OSError as e:
        logger.warning("Could not save the rate limiter (limits will reset on restart): %s", e)

def load_rate_limiter() -> None:
    """Restore users who are still waiting from the saved file. Missing or bad data just means a fresh start."""

    now = time.time()
    wait = config['msg_wait_time']

    try:
        with open(RATE_LIMIT_FILE, "r") as read_file:
            saved = json.load(read_file)
        if not isinstance(saved, dict):
            raise ValueError("expected a JSON object")
    except FileNotFoundError:
        return
    except (OSError, ValueError) as e:
        logger.warning("Ignoring unreadable rate limiter file %s: %s", RATE_LIMIT_FILE, e)
        return

    restored = {}
    for uid, sent_at in saved.items():
        # keep only users still waiting; skips expired entries, ones dated in the future, and junk values
        if isinstance(sent_at, (int, float)) and 0 <= now - sent_at < wait:
            restored[str(uid)] = float(sent_at)

    with rate_limiter_lock:
        rate_limiter.update(restored)
    logger.info("Restored %d rate-limited user(s)", len(restored))

def reserve_send_slot(user_id: str) -> bool:
    """Atomically claim this user's send slot. Returns False if they are still rate limited.

    set_color runs in worker threads, so check-and-claim happens under a lock:
    two quick clicks from one user can't both pass. Entries older than the wait
    time are dropped first, so rate_limiter only holds users who are waiting.
    The result is saved to disk so a restart doesn't give everyone a free send.
    """

    now = time.time()
    wait = config['msg_wait_time']

    with rate_limiter_lock:
        for uid in [uid for uid, sent_at in rate_limiter.items() if now - sent_at >= wait]:
            del rate_limiter[uid]

        if user_id in rate_limiter:
            return False

        rate_limiter[user_id] = now
        save_rate_limiter()
        return True

def release_send_slot(user_id: str) -> None:
    """Give the slot back (used when the color could not be sent, so a retry isn't penalized)."""

    with rate_limiter_lock:
        rate_limiter.pop(user_id, None)
        save_rate_limiter()

def set_color(color: str, author: str, user_id: str) -> discord.Embed:
    """Send a color to CheerLights on behalf of a user. Returns the embed to show them."""

    color = color.lower()
    color_code = COLOR_PICK[color]

    if user_id in get_block_list():
        log_event("User Blocked", author, user_id, '')
        return make_embed("User Blocked",
            "Sorry, but this user has been blocked from sending colors due to spamming. If this is in error, please contact an Admin.")

    if not reserve_send_slot(user_id):
        return make_embed("Too Fast!",
            f"Slow down there sport! You are trying to send colors way too fast. Please wait {config['msg_wait_time']} seconds before trying again.")

    cl_msg = {'source': 'discord', 'colours': [color], 'username': author}

    if not send_to_webhook(cl_msg, config['cl_wh']):
        # A failed send must not start the rate-limit window
        release_send_slot(user_id)
        log_event(f"command: set_color | status: webhook failed for {color}", author, user_id, color)
        return make_embed("Error",
            "Sorry, the color could not be sent to CheerLights right now. Please try again in a moment.")

    timestamp = datetime.now().strftime("%m/%d/%Y %H:%M:%S")
    log_event(f"command: set_color | status: Set @CheerLights to {color} on {timestamp}", author, user_id, color)

    return make_embed("Setting CheerLights to Color", color, color_code)

#############################
# Define CheerLights Menu Functions

class ColorButton(discord.ui.Button):
    """One palette button; sets the CheerLights color it was created for."""

    def __init__(self, color: str, row: int):
        super().__init__(label=color.title(), row=row, style=discord.ButtonStyle.primary)
        self.color = color

    async def callback(self, interaction):
        user, userid = user_info(interaction)
        await interaction.response.defer(ephemeral=True)
        # set_color does blocking network/DB work: run it in a worker thread, off the event loop
        embed = await asyncio.to_thread(set_color, self.color, user, userid)
        await interaction.followup.send(embed=embed, ephemeral=True)


class ColorSelect(discord.ui.View):
    """Palette built from COLOR_PICK, so buttons and valid colors can't drift apart."""

    def __init__(self):
        super().__init__(timeout=BUTTON_TIMEOUT, disable_on_timeout=True)

        for index, color in enumerate(COLOR_PICK):
            self.add_item(ColorButton(color, row=index // BUTTONS_PER_ROW))


class MainMenu(discord.ui.View):
    """The /cheerlights menu: Get Color and Set Color."""

    def __init__(self):
        super().__init__(timeout=BUTTON_TIMEOUT, disable_on_timeout=True)

    @discord.ui.button(label="Get Color", style=discord.ButtonStyle.primary)
    async def get_color(self, button, interaction):

        await interaction.response.defer(ephemeral=True)

        user, userid = user_info(interaction)

        try:
            color_code = await asyncio.to_thread(use_api)   # blocking HTTP call, keep it off the event loop
            color_name = HEX_TO_COLOR.get(color_code.upper(), color_code)
            embed = make_embed("Current CheerLights Color", color_name, color_code)
        except (requests.RequestException, KeyError, ValueError, AttributeError) as e:
            logger.warning("Get Color failed: %s", e)
            await interaction.followup.send(
                embed=make_embed("Error", "Sorry, the current color could not be retrieved right now. Please try again in a moment."),
                ephemeral=True)
            return

        await asyncio.to_thread(log_event, "Get Color", user, userid, color_name)

        await interaction.followup.send(embed=embed, ephemeral=True)

    @discord.ui.button(label="Set Color", style=discord.ButtonStyle.primary)
    async def open_color_palette(self, button, interaction):
        await interaction.response.defer(ephemeral=True)
        await interaction.followup.send("Set Color", view=ColorSelect(), ephemeral=True)

#############################
# Define Discord Bot Functions

@bot.event
async def on_ready():
    logger.info("%s has connected to Discord!", bot.user.name)

@bot.slash_command()
async def cheerlights(ctx):
    await ctx.respond("CheerLight Commands", view=MainMenu(), ephemeral=True)

#############################
# Main Program

if __name__ == "__main__":
    load_rate_limiter()
    bot.run(TOKEN)
