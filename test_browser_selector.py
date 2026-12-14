import json
import tempfile
import unittest
from pathlib import Path

from browser_selector import build_exec_command, load_config


class BuildExecCommandTests(unittest.TestCase):
    def test_firefox_and_zen_receive_the_url(self):
        url = "https://example.com/path?query=value"
        for executable in ("/usr/lib/firefox/firefox", "/opt/zen-browser-bin/zen-bin"):
            with self.subTest(executable=executable):
                self.assertEqual(
                    build_exec_command(f"{executable} %u", [url]),
                    [executable, url],
                )

    def test_expands_embedded_single_url_placeholder(self):
        self.assertEqual(
            build_exec_command("browser --url=%u", ["https://example.com"]),
            ["browser", "--url=https://example.com"],
        )

    def test_expands_multiple_urls(self):
        self.assertEqual(
            build_exec_command("browser %U", ["https://one.example", "https://two.example"]),
            ["browser", "https://one.example", "https://two.example"],
        )


class LoadConfigTests(unittest.TestCase):
    def test_missing_options_default_to_current_behaviour(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            load_config(path)
            browsers, icon_size, options = load_config(path)
            self.assertEqual(
                options,
                {"urls": [], "new_window": False, "profile_directory": "Default"},
            )

    def test_urls_must_be_a_list_of_strings(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({"urls": "https://example.com"}), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_config(path)

    def test_new_window_must_be_a_bool(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({"new_window": "yes"}), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_config(path)


class LaunchFlagTests(unittest.TestCase):
    options = {
        "urls": ["http://localhost:4000/ui"],
        "new_window": True,
        "profile_directory": "dashboard",
    }

    def test_configured_urls_are_appended_after_clicked_url(self):
        self.assertEqual(
            build_exec_command("brave %U", ["https://example.com"], self.options),
            [
                "brave",
                "--profile-directory=dashboard",
                "--new-window",
                "https://example.com",
                "http://localhost:4000/ui",
            ],
        )

    def test_no_url_launch_adds_no_dashboard_tabs(self):
        self.assertEqual(
            build_exec_command("brave %U", [], self.options, append_urls=[]),
            ["brave", "--profile-directory=dashboard", "--new-window"],
        )

    def test_no_url_launch_with_default_append_still_lists_dashboard_urls(self):
        self.assertEqual(
            build_exec_command("brave %U", [], self.options),
            ["brave", "--profile-directory=dashboard", "--new-window", "http://localhost:4000/ui"],
        )

    def test_default_options_leave_command_unchanged(self):
        self.assertEqual(
            build_exec_command("brave %U", ["https://example.com"]),
            ["brave", "https://example.com"],
        )

    def test_profile_only_applies_to_brave(self):
        self.assertEqual(
            build_exec_command(
                "/usr/lib/firefox/firefox %u",
                ["https://example.com"],
                self.options,
                apply_options=False,
                append_urls=[],
            ),
            ["/usr/lib/firefox/firefox", "https://example.com"],
        )


if __name__ == "__main__":
    unittest.main()
