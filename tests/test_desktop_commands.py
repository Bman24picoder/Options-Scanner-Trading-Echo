from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock

import pandas as pd

import desktop_app
import discord_bot
import instant_scan
import scanner_settings


class DesktopCommandsTest(TestCase):
    def test_worker_command_uses_current_python_and_known_service(self):
        command = desktop_app.worker_command("bot")
        self.assertTrue(Path(command[1]).is_file())
        self.assertEqual(command[2:], ["--worker", "bot"])

    def test_bot_registers_scan_in_configured_guild(self):
        import discord
        bot = discord_bot.build_bot(123)
        commands = bot._connection._command_tree.get_commands(guild=discord.Object(id=123))
        self.assertEqual({command.name for command in commands}, {"scan", "scanner", "watchlist", "swing"})

    def test_stock_only_entry_replaces_pair_and_can_be_removed(self):
        with TemporaryDirectory() as directory, mock.patch.object(
                scanner_settings, "DB_FILE", Path(directory) / "settings.db"):
            defaults = {"ABC": {"long": "ABCL", "inverse": "ABCS"}}
            scanner_settings.add_stock("abc")
            self.assertEqual(scanner_settings.effective_watchlist(defaults)[0], {"ABC": {}})
            scanner_settings.set_pair("ABC", "ABCL", "ABCS")
            self.assertEqual(scanner_settings.effective_watchlist(defaults)[0], defaults)
            scanner_settings.set_pair("ABC")
            self.assertEqual(scanner_settings.effective_watchlist(defaults), ({}, {"ABC"}))

    def test_scan_reports_completed_direction_and_avoids_writes(self):
        now = datetime(2025, 6, 4, 15, 20, tzinfo=timezone.utc)
        bars = pd.DataFrame([{"time": pd.Timestamp("2025-06-04T15:15:00Z"),
                              "trend": -1, "volume": 200}])
        with (
            mock.patch.object(instant_scan.scanner, "create_data", return_value=SimpleNamespace()),
            mock.patch.object(instant_scan.scanner, "fetch_data", side_effect=[{"ABC": bars}, {}]) as fetch,
            mock.patch.object(instant_scan.time, "sleep"),
            mock.patch.object(instant_scan, "datetime", wraps=datetime) as clock,
        ):
            clock.now.return_value = now
            rows = instant_scan.scan_now(["ABC"])
        self.assertIn("BEARISH", rows[1])
        self.assertIn("Current", rows[1])
        self.assertIn("15:20", rows[1])
        self.assertTrue(all(call.kwargs["store_history"] is False for call in fetch.call_args_list))
        stale = instant_scan.format_result("ABC", bars, None, now, "CLOSED")
        self.assertIn("stale", stale)
