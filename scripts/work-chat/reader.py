"""Local stdio MCP. Install mcp==1.30.0 in a dedicated virtual environment."""
import json
import os
import re
import stat
import time
from pathlib import Path

import httpx
from mcp.server.fastmcp import FastMCP

server = FastMCP("work-chat")
policy = Path.home() / ".config/work-chat/permissions.json"
TOKEN_PATH = Path.home() / ".config/work-chat/discord.token"


def allowed(platform, key, title):
    rules = json.loads(policy.read_text()) if policy.exists() else {}
    decisions = rules.get(platform, {})
    if key in decisions:
        return decisions[key] == "allow"
    if platform == "discord":
        once = Path(policy).parent / "once" / snowflake(key)
        if once.exists() and time.time() < float(once.read_text()) <= time.time() + 900:
            return True
    return bool(re.search(r"true[ _-]*devs", title, re.I))


class CredentialError(Exception):
    pass


def bot_token():
    token = os.getenv("DISCORD_BOT_TOKEN")
    if token:
        return token

    try:
        fd = os.open(TOKEN_PATH, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "r", encoding="utf-8") as token_file:
            info = os.fstat(token_file.fileno())
            if (
                info.st_uid != os.getuid()
                or not stat.S_ISREG(info.st_mode)
                or info.st_mode & 0o077
            ):
                raise CredentialError("Discord token file must be private and owned by you")
            token = token_file.read(4097).strip()
    except FileNotFoundError:
        raise CredentialError("Discord bot is not connected") from None
    except (OSError, UnicodeError):
        raise CredentialError("Unable to read the private Discord token file") from None

    if not token or len(token) > 4096 or any(char.isspace() for char in token):
        raise CredentialError("Invalid Discord bot token file")
    return token


def get(path, **params):
    token = bot_token()
    response = httpx.get("https://discord.com/api/v10" + path, params=params,
                         headers={"Authorization": "Bot " + token}, timeout=15)
    response.raise_for_status()
    return response.json()


def snowflake(value):
    if not re.fullmatch("[0-9]{1,20}", value):
        raise ValueError("Expected a Discord ID")
    return value


@server.tool()
def channels(guild_id: str) -> list[dict]:
    """List allowed text and announcement channels for a Discord server ID."""
    return [{"id": c["id"], "name": c["name"]}
            for c in get(f"/guilds/{snowflake(guild_id)}/channels")
            if c["type"] in (0, 5) and allowed("discord", c["id"], c["name"])]


@server.tool()
def history(channel_id: str, before: str = "", query: str = "") -> dict:
    """Read one Discord page, optionally filtering text. Paginate using next_before."""
    path = "/channels/" + snowflake(channel_id)
    channel = get(path)
    if channel.get("id") != channel_id or channel["type"] not in (0, 5, 10, 11, 12) or not allowed(
            "discord", channel_id, channel.get("name", "")):
        raise ValueError("Chat is outside the approved scope")
    page = get(path + "/messages", limit=100, **({"before": snowflake(before)} if before else {}))
    return {"next_before": page[-1]["id"] if len(page) == 100 else None,
            "messages": [{"author": m["author"]["username"], "text": m["content"],
                          "time": m["timestamp"], "id": m["id"]}
                         for m in page if query.casefold() in m["content"].casefold()]}


if __name__ == "__main__":
    server.run()
