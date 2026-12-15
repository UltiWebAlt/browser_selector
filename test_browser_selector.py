import json
import tempfile
import unittest
from pathlib import Path

from browser_selector import (
    ABSENT,
    DEFAULT_BROWSERS,
    PROFILE_REQUIRED_KINDS,
    browser_kind,
    build_exec_command,
    chooser_button_height,
    discover_profiles,
    entry_label,
    load_config,
    profile_hint,
    resolve_entries,
    save_entries,
)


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
            load_config(path, profiles={})
            browsers, icon_size, options = load_config(path, profiles={})
            self.assertEqual(
                {key: options[key] for key in ("urls", "new_window", "profile_directory")},
                {"urls": [], "new_window": False, "profile_directory": "Default"},
            )
            self.assertEqual(
                options["entries"],
                [{"entry": p, "profile": None} for p in DEFAULT_BROWSERS if browser_kind(p) not in PROFILE_REQUIRED_KINDS],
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


class ProfileDiscoveryTests(unittest.TestCase):
    def test_discovers_dirs_with_preferences_and_reads_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            for name in ("dashboard", "Profile 1", "NotAProfile"):
                (data / name).mkdir()
            (data / "dashboard" / "Preferences").write_text("{}", encoding="utf-8")
            (data / "Profile 1" / "Preferences").write_text("{}", encoding="utf-8")
            (data / "Local State").write_text(
                json.dumps({"profile": {"info_cache": {"dashboard": {"name": "Personal"}}}}),
                encoding="utf-8",
            )
            self.assertEqual(
                discover_profiles(data),
                {"dashboard": "Personal", "Profile 1": "Profile 1"},
            )


class EntryResolutionTests(unittest.TestCase):
    profiles = {"dashboard": "Personal", "Profile 1": "Person 1"}

    def test_absent_entries_fall_back_to_browsers(self):
        entries, dropped = resolve_entries(["/x/brave-browser.desktop"], ABSENT, self.profiles)
        self.assertEqual(entries, [])
        self.assertEqual(len(dropped), 1)
        self.assertIn("must name a profile", dropped[0])

    def test_entries_survive_with_profile(self):
        entries, dropped = resolve_entries(
            ["/x/brave-browser.desktop"],
            [{"entry": "/x/brave-browser.desktop", "profile": "Profile 1"}],
            self.profiles,
        )
        self.assertEqual(
            entries, [{"entry": "/x/brave-browser.desktop", "profile": "Profile 1"}]
        )
        self.assertEqual(dropped, [])

    def test_entry_with_deleted_profile_is_dropped(self):
        entries, dropped = resolve_entries(
            ["/x/brave-browser.desktop"],
            [{"entry": "/x/brave-browser.desktop", "profile": "Gone"}],
            self.profiles,
        )
        self.assertEqual(entries, [])
        self.assertEqual(len(dropped), 1)
        self.assertIn("Gone", dropped[0])


class EntryLaunchTests(unittest.TestCase):
    def test_profile_entry_reuses_braves_window_selection(self):
        self.assertEqual(
            build_exec_command("brave %U", ["https://example.com"], profile="Profile 1"),
            ["brave", "--profile-directory=Profile 1", "https://example.com"],
        )

    def test_entry_without_profile_is_unchanged(self):
        self.assertEqual(
            build_exec_command("brave %U", ["https://example.com"]),
            ["brave", "https://example.com"],
        )

    def test_profile_name_with_spaces_stays_one_argument(self):
        self.assertEqual(
            build_exec_command("brave %U", ["https://example.com"], profile="Work Account"),
            ["brave", "--profile-directory=Work Account", "https://example.com"],
        )


class FakeDesktopEntry:
    def __init__(self, path):
        self.path = path

    def getName(self):
        return Path(self.path).stem


class FakeDesktopEntryModule:
    DesktopEntry = FakeDesktopEntry


class EntryLabelTests(unittest.TestCase):
    profiles = {"Profile 1": "Person 1"}

    def test_profiled_entry_shows_profile_under_name(self):
        self.assertEqual(
            entry_label(
                "/x/brave-browser.desktop", "Profile 1", self.profiles, FakeDesktopEntryModule
            ),
            "brave-browser\nPerson 1",
        )

    def test_plain_entry_shows_no_profile(self):
        self.assertEqual(
            entry_label("/x/opera.desktop", None, self.profiles, FakeDesktopEntryModule),
            "opera",
        )


class ExplicitConfigTests(unittest.TestCase):
    def test_saved_entries_are_loaded_without_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({"entries": []}), encoding="utf-8")
            self.assertEqual(load_config(path, profiles={})[2]["entries"], [])

    def test_absent_entries_do_not_become_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({"browsers": ["/x/opera.desktop"]}), encoding="utf-8")
            entries = load_config(path, profiles={})[2]["entries"]
            self.assertEqual(entries, [{"entry": "/x/opera.desktop", "profile": None}])

    def test_unprofiled_brave_cannot_bypass_profile_selection(self):
        self.assertEqual(resolve_entries([], [
            {"entry": "/x/brave-browser.desktop", "profile": None},
        ], {"dashboard": "Personal"})[0], [])

    def test_unprofiled_firefox_and_zen_cannot_bypass_profile_selection(self):
        # A fresh install has no entries key, so the fallback must not invent
        # unprofiled Firefox/Zen buttons: plain launches of either route by
        # install-default/last-profile state into a running instance.
        for path in ("/x/firefox.desktop", "/x/zen.desktop"):
            with self.subTest(path=path):
                kept, dropped = resolve_entries([], [
                    {"entry": path, "profile": None},
                ], {"default-release": "default-release"})
                self.assertEqual(kept, [])
                self.assertEqual(len(dropped), 1)
                self.assertIn("must name a profile", dropped[0])

    def test_profiled_firefox_entry_survives(self):
        kept, dropped = resolve_entries([], [
            {"entry": "/x/firefox.desktop", "profile": "default-release"},
        ], {"default-release": "default-release"})
        self.assertEqual(kept, [{"entry": "/x/firefox.desktop", "profile": "default-release"}])
        self.assertEqual(dropped, [])


class SaveEntriesTests(unittest.TestCase):
    def test_saving_preserves_other_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(
                json.dumps({"browsers": ["/x/a.desktop"], "icon_size": [48, 48]}),
                encoding="utf-8",
            )
            save_entries(path, [{"entry": "/x/a.desktop", "profile": "Profile 1"}])
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["browsers"], ["/x/a.desktop"])
            self.assertEqual(data["entries"], [{"entry": "/x/a.desktop", "profile": "Profile 1"}])


class ProfiledBrowserLaunchTests(unittest.TestCase):
    url = "https://example.com/"

    def test_firefox_and_zen_profiled_entries_use_dash_P_name(self):
        self.assertEqual(
            build_exec_command(
                "/usr/lib/firefox/firefox %u", [self.url],
                profile="Infrastructure", browser_kind_name="firefox",
            ),
            ["/usr/lib/firefox/firefox", "-P", "Infrastructure", self.url],
        )
        self.assertEqual(
            build_exec_command(
                "/opt/zen-browser-bin/zen-bin %u", [self.url],
                profile="Default (release)", browser_kind_name="zen",
            ),
            ["/opt/zen-browser-bin/zen-bin", "-P", "Default (release)", self.url],
        )

    def test_chromium_browsers_profiled_entries_use_profile_directory(self):
        cases = [
            ("/usr/bin/microsoft-edge-stable %U", "microsoft-edge"),
            ("/usr/bin/vivaldi-stable %U", "vivaldi"),
            ("opera %U", "opera"),
        ]
        for template, kind in cases:
            with self.subTest(kind=kind):
                executable = template.split(" ")[0]
                self.assertEqual(
                    build_exec_command(
                        template, [self.url],
                        profile="Default", browser_kind_name=kind,
                    ),
                    [executable, "--profile-directory=Default", self.url],
                )


class ProfileHintTests(unittest.TestCase):
    def test_single_profile_hint_points_at_the_browser(self):
        self.assertEqual(
            profile_hint("Firefox", 1),
            "Create a new profile in Firefox to use multiple profiles",
        )

    def test_no_profiles_hint_points_at_the_browser(self):
        self.assertIn("No profiles found in Zen", profile_hint("Zen", 0))

    def test_multiple_profiles_need_no_hint(self):
        self.assertIsNone(profile_hint("Brave", 3))


class ChooserButtonHeightTests(unittest.TestCase):
    def test_unprofiled_buttons_keep_one_line_height(self):
        self.assertEqual(chooser_button_height(48, False, 15), 72)

    def test_profiled_buttons_reserve_a_second_text_line(self):
        # Two text lines under the icon must not be clipped by the fixed size.
        self.assertEqual(chooser_button_height(48, True, 15), 87)

    def test_larger_icons_grow_from_the_icon_size(self):
        self.assertEqual(chooser_button_height(64, False, 15), 88)
        self.assertEqual(chooser_button_height(64, True, 15), 103)


if __name__ == "__main__":
    unittest.main()
