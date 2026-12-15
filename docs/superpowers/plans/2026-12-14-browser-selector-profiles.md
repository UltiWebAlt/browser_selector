# Browser Selector Profile Entries Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Browser Selector's buttons are configured browser-and-profile entries, so an unconfigured profile (notably the Infrastructure Dashboard's "Personal") can never receive a URL.

**Architecture:** New optional `entries` list in `~/.config/browser-selector/config.json`, each `{entry, profile}`. Buttons build from `entries` when present, otherwise from `browsers` as today. Profiles are discovered from Brave's user-data dir and surfaced by a gear settings panel that writes `entries` back. Launches pass `--profile-directory` only, no `--new-window`.

**Tech Stack:** Python 3, PyQt5, pyxdg, `unittest`.

**Spec:** `/home/rb/Projects/WebstormProjects/deepinfra-poc/docs/superpowers/specs/2026-12-14-browser-selector-profiles-design.md`

## Global Constraints

- Config keys today: `browsers`, `icon_size`, `urls`, `new_window`, `profile_directory`. New key: `entries`.
- Brave user-data dir: `$XDG_CONFIG_HOME/BraveSoftware/Brave-Browser`, default `~/.config/BraveSoftware/Brave-Browser`. A profile is a subdirectory containing `Preferences`; its display name is `Local State` → `profile.info_cache[<dir>].name`, falling back to the directory name.
- Launch shape: `--profile-directory=<dir>` inserted after the executable, only when the entry has a profile. Never add `--new-window` for profile launches.
- Absent `entries` must reproduce today's behaviour exactly (existing 11 tests stay green).
- Never print `Local State` or `Preferences` contents; report profile names and directories only.
- Commit style: Conventional Commits; no `--no-verify`, no `--no-gpg-sign`.

## Review Focus

- Config with `entries: []` (empty list) shows zero buttons and blocks launching — must be distinguishable from the absent key.
- An entry pointing at a deleted profile directory must not launch that profile.
- A profile name containing spaces or non-ASCII must round-trip through the dropdown and into `--profile-directory`.
- Two entries for the same browser with different profiles must both render, with distinct labels.
- Saving from the gear must not discard keys the panel does not edit (`browsers`, `icon_size`, `urls`).

---

### Task 1: Entries + profile discovery

**Files:**
- Modify: `browser_selector.py`
- Test: `test_browser_selector.py`

**Interfaces:**
- Produces:
  - `BRAVE_DATA_DIR: Path`
  - `discover_profiles(data_dir=BRAVE_DATA_DIR) -> dict[str, str]` mapping profile directory → display name.
  - `resolve_entries(browsers, entries, profiles) -> tuple[list[dict], list[str]]` returning kept entries (`{"entry": str, "profile": str | None}`) and dropped-entry descriptions.
  - `load_config(config_path, profiles=None) -> (browsers, icon_size, options)` where `options["entries"]` is `None` when the key is absent, else the resolved list.

- [ ] **Step 1: Write the failing tests**

```python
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

    def test_absent_entries_are_none(self):
        entries, dropped = resolve_entries(["/x/brave-browser.desktop"], None, self.profiles)
        self.assertIsNone(entries)
        self.assertEqual(dropped, [])

    def test_entries_survive_with_profile(self):
        entries, dropped = resolve_entries(
            ["/x/brave-browser.desktop"],
            [{"entry": "/x/brave-browser.desktop", "profile": "Profile 1"}],
            self.profiles,
        )
        self.assertEqual(entries, [{"entry": "/x/brave-browser.desktop", "profile": "Profile 1"}])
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m unittest test_browser_selector -v`
Expected: FAIL — `ImportError: cannot import name 'discover_profiles'`.

- [ ] **Step 3: Implement**

Add `BRAVE_DATA_DIR` built from `XDG_CONFIG_HOME`. `discover_profiles` lists subdirectories containing `Preferences`, reads `Local State` once, and falls back to the directory name. `resolve_entries` returns `(None, [])` for `None`, else keeps entries whose `entry` is a non-empty string and whose `profile` is `None` or a discovered directory, dropping the rest with a message naming the profile. `load_config` gains `profiles=None`; when `profiles` is `None` it calls `discover_profiles()`, validates `entries` is a list of objects with string `entry` and optional string-or-null `profile`, then resolves. `main()` passes resolved entries through unchanged.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m unittest test_browser_selector -v`
Expected: PASS — 14 tests.

- [ ] **Step 5: Commit**

```bash
git add browser_selector.py test_browser_selector.py
git commit -m "feat(config): resolve browser profile entries"
```

---

### Task 2: Launch from an entry, no forced window

**Files:**
- Modify: `browser_selector.py`
- Test: `test_browser_selector.py`

**Interfaces:**
- Consumes: Task 1's entry dicts.
- Produces: `build_exec_command(exec_template, urls, options=None, apply_options=True, append_urls=None, profile=None)` — inserts `--profile-directory=<profile>` after the executable when `profile` is truthy, and never adds `--new-window` in that case.

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m unittest test_browser_selector -v`
Expected: FAIL — `unexpected keyword argument 'profile'`.

- [ ] **Step 3: Implement**

Extend `build_exec_command` with `profile=None`. When `profile` is truthy, insert `--profile-directory=<profile>` after the executable and skip the `new_window` flag entirely. In `buttonClicked`, accept the entry dict instead of the path string: read `DesktopEntry(entry["entry"]).getExec()`, pass `profile=entry["profile"]`, and keep `apply_options` off for entries without a profile.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m unittest test_browser_selector -v`
Expected: PASS — 17 tests.

- [ ] **Step 5: Commit**

```bash
git add browser_selector.py test_browser_selector.py
git commit -m "feat(launch): target a configured profile without forcing a window"
```

---

### Task 3: Entry buttons with profile names, and the gear panel

**Files:**
- Modify: `browser_selector.py`
- Test: `test_browser_selector.py`

**Interfaces:**
- Consumes: Task 1 entries, Task 2 launch.
- Produces: `entry_label(entry_path, profile, profiles, DesktopEntry) -> str` returning `"Brave\nPerson 1"` for a profiled entry and `"Brave"` otherwise; `save_entries(config_path, entries) -> None` rewriting only the `entries` key.

- [ ] **Step 1: Write the failing tests**

```python
class EntryLabelTests(unittest.TestCase):
    profiles = {"Profile 1": "Person 1"}

    def test_profiled_entry_shows_profile_under_name(self):
        self.assertEqual(
            entry_label("/x/brave-browser.desktop", "Profile 1", self.profiles, FakeDesktopEntry),
            "brave-browser\nPerson 1",
        )

    def test_plain_entry_shows_no_profile(self):
        self.assertEqual(
            entry_label("/x/opera.desktop", None, self.profiles, FakeDesktopEntry),
            "opera",
        )


class SaveEntriesTests(unittest.TestCase):
    def test_saving_preserves_other_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({"browsers": ["/x/a.desktop"], "icon_size": [48, 48]}), encoding="utf-8")
            save_entries(path, [{"entry": "/x/a.desktop", "profile": "Profile 1"}])
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["browsers"], ["/x/a.desktop"])
            self.assertEqual(data["entries"], [{"entry": "/x/a.desktop", "profile": "Profile 1"}])
```

with `FakeDesktopEntry` a stub class exposing `DesktopEntry(path).getName()` returning the basename without `.desktop`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m unittest test_browser_selector -v`
Expected: FAIL — `ImportError: cannot import name 'entry_label'`.

- [ ] **Step 3: Implement**

`entry_label` joins the desktop-entry name and the discovered profile name with a newline. `save_entries` reads the config, sets `entries`, writes it back with `indent=2`. In `build_selector_class`, iterate entries (or the `browsers` fallback) building one button each with the two-line label and a `Browser — Profile` tooltip; add a gear `QToolButton` at the end of the heading row that opens a `QDialog` listing every entry with a `QComboBox` of `[(None, "No profile")] + sorted(profiles.items())`, saving through `save_entries` on accept.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m unittest test_browser_selector -v`
Expected: PASS — 19 tests.

- [ ] **Step 5: Commit**

```bash
git add browser_selector.py test_browser_selector.py
git commit -m "feat(ui): show profile per entry and edit it from a gear panel"
```

---

### Task 4: Configure the live selector for Person 1 only

**Files:**
- Modify: `~/.config/browser-selector/config.json`

**Interfaces:**
- Consumes: Task 1's `entries` schema.

- [ ] **Step 1: Write the config**

```json
{
  "browsers": ["/usr/share/applications/brave-browser.desktop", "/usr/share/applications/microsoft-edge.desktop", "/usr/share/applications/vivaldi-stable.desktop", "/usr/share/applications/opera.desktop", "/usr/share/applications/firefox.desktop", "/usr/share/applications/zen.desktop"],
  "icon_size": [48, 48],
  "entries": [
    {"entry": "/usr/share/applications/brave-browser.desktop", "profile": "Profile 1"},
    {"entry": "/usr/share/applications/microsoft-edge.desktop", "profile": null},
    {"entry": "/usr/share/applications/vivaldi-stable.desktop", "profile": null},
    {"entry": "/usr/share/applications/opera.desktop", "profile": null},
    {"entry": "/usr/share/applications/firefox.desktop", "profile": null},
    {"entry": "/usr/share/applications/zen.desktop", "profile": null}
  ]
}
```

- [ ] **Step 2: Confirm the dashboard is not reachable**

Run: `.venv/bin/python -c "from browser_selector import *; from pathlib import Path; p,_,o=load_config(CONFIG_PATH); print([e['profile'] for e in o['entries']])"`
Expected: `['Profile 1', None, None, None, None, None]` — no `dashboard`.

- [ ] **Step 3: Commit**

Config lives outside the repo; record the change in the ledger and the session summary instead.

---

### Task 5: Live verification

**Files:** none.

- [ ] **Step 1: Open a link with the Person 1 entry**

Run: `xdg-open https://example.com` and choose the **Brave / Person 1** button.
Expected: tab joins an existing `Profile 1` window if one is open, else a new window opens; the dashboard window's tabs are unchanged.

- [ ] **Step 2: Confirm which profile Brave used**

Open `brave://version` in the resulting window.
Expected: `Profile Path …/Brave-Browser/Profile 1`.

- [ ] **Step 3: Prove the exception is opt-in**

Add `{"entry": "/usr/share/applications/brave-browser.desktop", "profile": "dashboard"}` via the gear, relaunch the selector.
Expected: a new button reads **Brave / Personal**, and choosing it puts the tab in the dashboard window.

- [ ] **Step 4: Record evidence**

Note the observed tab counts and `Profile Path` for both windows.
