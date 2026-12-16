"""Read authorized Discord chats through the local work-chat reader."""

import argparse
import json
import sys

import httpx

import reader


MAX_PAGES = 10
GUILD_PAGE_SIZE = 200


def page_count(value):
    pages = int(value)
    if not 1 <= pages <= MAX_PAGES:
        raise argparse.ArgumentTypeError(f"expected a page count from 1 to {MAX_PAGES}")
    return pages


def guilds(after, pages):
    result = []
    for _ in range(pages):
        params = {"after": after} if after else {}
        page = reader.get("/users/@me/guilds", limit=GUILD_PAGE_SIZE, **params)
        result.extend({"id": reader.snowflake(g["id"]), "name": g["name"]} for g in page)
        if len(page) < GUILD_PAGE_SIZE:
            return {"guilds": result, "next_after": None}
        next_after = max((g["id"] for g in page), key=int)
        if after and int(next_after) <= int(after):
            raise ValueError("Discord guild pagination failed")
        after = next_after
    return {"guilds": result, "next_after": after}


def history(channel_id, before, pages, query):
    messages = []
    for _ in range(pages):
        page = reader.history(channel_id, before or "", query)
        messages.extend(page["messages"])
        next_before = page["next_before"]
        if next_before is None:
            break
        if before and int(reader.snowflake(next_before)) >= int(before):
            raise ValueError("Discord message pagination failed")
        before = reader.snowflake(next_before)
    return {"messages": messages, "next_before": next_before}


def parse_args(argv):
    parser = argparse.ArgumentParser(prog="work-chat", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    discover = commands.add_parser("guilds", help="list Discord servers available to the bot")
    discover.add_argument("--after", type=reader.snowflake, default=None)
    discover.add_argument("--pages", type=page_count, default=1)
    channels = commands.add_parser("channels", help="list authorized channels in a Discord server")
    channels.add_argument("guild_id", type=reader.snowflake)

    for command, help_text, default_pages in (
        ("history", "read recent messages in an authorized Discord channel", 1),
        ("search", "filter recent messages in an authorized Discord channel", 5),
    ):
        read = commands.add_parser(command, help=help_text)
        read.add_argument("channel_id", type=reader.snowflake)
        read.add_argument("--before", type=reader.snowflake, default=None)
        read.add_argument("--pages", type=page_count, default=default_pages)
        if command == "search":
            read.add_argument("query")
        else:
            read.set_defaults(query="")

    args = parser.parse_args(argv)
    if args.command == "search" and not args.query.strip():
        parser.error("search requires a nonempty query")
    return args


def main(argv=None):
    args = parse_args(argv)
    try:
        if args.command == "guilds":
            result = guilds(args.after, args.pages)
        elif args.command == "channels":
            result = reader.channels(args.guild_id)
        else:
            result = history(args.channel_id, args.before, args.pages, args.query)
        print(json.dumps(result))
        return 0
    except reader.CredentialError as error:
        message = str(error)
    except httpx.HTTPStatusError as error:
        message = f"Discord returned HTTP {error.response.status_code}"
    except httpx.RequestError:
        message = "Discord request failed"
    except (ValueError, KeyError, OSError, TypeError, AttributeError) as error:
        message = (
            "Chat is outside the approved scope"
            if error.args == ("Chat is outside the approved scope",)
            else "Unable to read Discord data or work-chat permissions"
        )
    print(message, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
