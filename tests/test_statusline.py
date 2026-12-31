import json
import unittest
from unittest.mock import patch

from codex import statusline


def footer(model, *limits, context=None):
    state = {
        "thread": {"model": model, "usage": {"context": context}},
        "account": {"rate_limits": list(limits)},
    }
    reply = statusline.respond("resources/read", {
        "uri": statusline.URI,
        "_meta": {"com.openai/codex-statusline-state": state},
    })
    row = json.loads(reply["contents"][0]["text"])
    return [item["children"][0] for item in row["children"]]


class StatuslineTests(unittest.TestCase):
    def test_effort_follows_current_model(self):
        self.assertEqual(footer({"display_name": "GPT", "reasoning_level": "high"}), ["GPT high"])
        self.assertEqual(footer({"id": "other"}), ["other"])

    def test_context_used(self):
        self.assertEqual(footer({}, context={"used_percentage": 0}), ["Codex", "Context 0% used"])
        context = {"used_tokens": 123, "context_window_size": 1000}
        self.assertEqual(footer({}, context=context), ["Codex", "Context 12% used"])

    def test_both_limits_count_down_on_each_read(self):
        now = 1_900_000_000
        quota = {
            "limit_id": "codex",
            "primary_limit": {"window_minutes": 300, "used_percent": 25, "resets_at": now + 8100},
            "secondary_limit": {"window_minutes": 10080, "used_percent": 40, "resets_at": now + 76 * 3600},
        }
        other = {"limit_id": "review", "primary_limit": {"used_percent": 10}}
        with patch("time.time", return_value=now):
            self.assertEqual(footer({}, other, quota), ["Codex", "25% used (2h 15m)", "40% used (3d 4h)"])
        with patch("time.time", return_value=now + 2 * 3600):
            self.assertEqual(footer({}, quota), ["Codex", "25% used (15m)", "40% used (3d 2h)"])

    def test_missing_and_expired_resets(self):
        quota = {
            "limit_id": "codex",
            "primary_limit": {"used_percent": 101, "resets_at": 1000},
            "secondary_limit": {"used_percent": 20, "resets_at": None},
        }
        with patch("time.time", return_value=999.5):
            self.assertEqual(footer({}, quota), ["Codex", "101% used (1m)", "20% used"])
        with patch("time.time", return_value=1001):
            self.assertEqual(footer({}, quota), ["Codex", "101% used (0m)", "20% used"])
