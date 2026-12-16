import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx


import work_chat as cli


class WorkChatTests(unittest.TestCase):
    def invoke(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = cli.main(list(args))
        return status, out.getvalue(), err.getvalue()

    def test_allowed_scope_and_paginated_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            policy = Path(tmp) / "permissions.json"
            policy.write_text('{"discord":{"2":"deny"}}')
            page = [
                {
                    "id": str(num),
                    "author": {"username": "test"},
                    "timestamp": "test-date",
                    "content": "unrelated",
                }
                for num in range(200, 100, -1)
            ]
            matching = [{**page[0], "id": "100", "content": "Matching text"}]
            with (
                patch.dict(os.environ, {"DISCORD_BOT_TOKEN": "test"}),
                patch.object(cli.reader, "policy", policy),
                patch.object(cli.reader, "get", side_effect=[
                    {"id": "1", "type": 0, "name": "true-devs-test"},
                    page,
                    {"id": "1", "type": 0, "name": "true-devs-test"},
                    matching,
                    {"id": "2", "type": 0, "name": "true-devs-test"},
                ]) as get,
            ):
                status, out, err = self.invoke("search", "1", "matching")
                self.assertEqual((status, err), (0, ""))
                self.assertEqual(json.loads(out)["messages"][0]["id"], "100")
                self.assertIsNone(json.loads(out)["next_before"])
                self.assertEqual(get.call_args_list[3].kwargs, {"limit": 100, "before": "101"})
                self.assertEqual(
                    self.invoke("history", "2"),
                    (1, "", "Chat is outside the approved scope\n"),
                )
                self.assertEqual(get.call_count, 5)

    def test_lists_guilds_and_continuation(self):
        page = [{"id": str(num), "name": "test"} for num in range(1, 201)]
        with (
            patch.dict(os.environ, {"DISCORD_BOT_TOKEN": "test"}),
            patch.object(cli.reader, "get", return_value=page) as get,
        ):
            status, out, err = self.invoke("guilds")
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(json.loads(out), {"guilds": page, "next_after": "200"})
        get.assert_called_once_with("/users/@me/guilds", limit=200)

    def test_page_bound_is_enforced(self):
        with self.assertRaises(SystemExit) as error, contextlib.redirect_stderr(io.StringIO()):
            cli.parse_args(["history", "1", "--pages", "11"])
        self.assertEqual(error.exception.code, 2)

    def test_does_not_expose_request_details(self):
        with (
            patch.dict(os.environ, {"DISCORD_BOT_TOKEN": "test"}),
            patch.object(cli.reader, "get", side_effect=httpx.ConnectError("private detail")),
        ):
            self.assertEqual(self.invoke("guilds"), (1, "", "Discord request failed\n"))

    def test_credential_file_requires_private_permissions(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            path = Path(tmp) / "discord.token"
            path.write_text("test\n")
            with patch.object(cli.reader, "TOKEN_PATH", path):
                path.chmod(0o644)
                with self.assertRaises(cli.reader.CredentialError):
                    cli.reader.bot_token()
                path.chmod(0o600)
                self.assertEqual(cli.reader.bot_token(), "test")


if __name__ == "__main__":
    unittest.main()
