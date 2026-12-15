#!/usr/bin/env python3
"""
Original creator: https://www.reddit.com/user/AiwendilH/
https://www.reddit.com/r/linux/comments/2lgokr/looking_for_an_app_that_lets_you_choose_web/

Requires Python 3, pyqt5 and pyxdg. Original was Python 2, pyqt4 and pyxdg.
I ported it to Python 3 and relevant dependencies.

This has been tested and used on both Wayland and x11 without any issues.
It should work on any Linux desktop environment that supports .desktop files
and has the required dependencies installed.
"""

import importlib
import configparser
import json
import os
import shlex
import subprocess
import sys
from functools import partial
from pathlib import Path

DEFAULT_BROWSERS = [
    "/usr/share/applications/brave-browser.desktop",
    "/usr/share/applications/microsoft-edge.desktop",
    "/usr/share/applications/vivaldi-stable.desktop",
    "/usr/share/applications/opera.desktop",
    "/usr/share/applications/firefox.desktop",
]
DEFAULT_ICON_SIZE = [48, 48]
OPTION_DEFAULTS = {"urls": [], "new_window": False, "profile_directory": "Default"}
# Distinguishes "entries key absent" (fall back to browsers) from an explicitly
# empty list (no buttons), which `or` would otherwise collapse together.
ABSENT = object()
# Browsers whose plain (unprofiled) launch picks a profile by itself: Brave
# picks a window that was never configured here, and Firefox/Zen plain
# launches route by install-default/last-profile state, landing in whichever
# profile instance is running. Entries for these must name a profile.
PROFILE_REQUIRED_KINDS = {"brave", "firefox", "zen"}
CONFIG_PATH = (
    Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    / "browser-selector"
    / "config.json"
)
REQUIRED_MODULES = [("PyQt5", "PyQt5"), ("xdg", "pyxdg")]
BRAVE_DATA_DIR = (
    Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    / "BraveSoftware"
    / "Brave-Browser"
)


def discover_profiles(data_dir=BRAVE_DATA_DIR):
    profiles = {}
    if not data_dir.is_dir():
        return profiles
    names = {}
    try:
        state = json.loads((data_dir / "Local State").read_text(encoding="utf-8"))
        names = state.get("profile", {}).get("info_cache", {})
    except (OSError, ValueError, AttributeError):
        names = {}
    for child in sorted(data_dir.iterdir()):
        if child.name != "System Profile" and child.is_dir() and (child / "Preferences").is_file():
            name = names.get(child.name, {}).get("name")
            profiles[child.name] = name if isinstance(name, str) and name else child.name
    return profiles



def browser_kind(path):
    name = Path(path).name.lower()
    for key in ("brave", "microsoft-edge", "vivaldi", "opera", "firefox", "zen"):
        if key in name:
            return key
    return None


def discover_browser_profiles(path):
    kind = browser_kind(path)
    config = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    dirs = {"brave": config / "BraveSoftware/Brave-Browser", "microsoft-edge": config / "microsoft-edge", "vivaldi": config / "vivaldi", "opera": config / "opera"}
    if kind in dirs:
        return discover_profiles(dirs[kind])
    ini = {"firefox": config / "mozilla/firefox/profiles.ini", "zen": config / "zen/profiles.ini"}.get(kind)
    if kind == "firefox" and not ini.is_file():
        ini = Path.home() / ".mozilla/firefox/profiles.ini"
    if not ini or not ini.is_file():
        return {}
    parser = configparser.RawConfigParser(interpolation=None)
    try:
        parser.read(ini, encoding="utf-8")
        result = {}
        for section in parser.sections():
            if not section.startswith("Profile"):
                continue
            name = parser.get(section, "Name", fallback="")
            location = parser.get(section, "Path", fallback="")
            if not name or not location:
                continue
            location = Path(location)
            if parser.get(section, "IsRelative", fallback="1") == "1":
                location = ini.parent / location
            if location.is_dir():
                result[name] = name
        return result
    except (OSError, configparser.Error):
        return {}


def profiles_for(path, profiles):
    # Support the original flat Brave map for existing callers.
    return profiles.get(path, {}) if path in profiles and isinstance(profiles[path], dict) else (profiles if not any(isinstance(v, dict) for v in profiles.values()) else {})

def resolve_entries(browsers, entries, profiles):
    if entries is ABSENT:
        entries = [{"entry": path, "profile": None} for path in browsers]
    kept = []
    dropped = []
    for entry in entries:
        if not isinstance(entry, dict):
            dropped.append(f"{entry!r}: not an entry object")
            continue
        path = entry.get("entry")
        profile = entry.get("profile")
        if not isinstance(path, str) or not path:
            dropped.append(f"{entry!r}: missing browser path")
        elif profile is None and browser_kind(path) in PROFILE_REQUIRED_KINDS:
            dropped.append(f"{path}: {browser_kind(path)} entries must name a profile")
        elif profile is not None and profile not in profiles_for(path, profiles):
            dropped.append(f"{path}: profile {profile!r} not found")
        else:
            kept.append({"entry": path, "profile": profile})
    return kept, dropped



def ensure_default_config(config_path):
    if config_path.exists():
        return
    config_path.parent.mkdir(parents=True, exist_ok=True)
    with config_path.open("w", encoding="utf-8") as config_file:
        json.dump(
            {"browsers": DEFAULT_BROWSERS, "icon_size": DEFAULT_ICON_SIZE},
            config_file,
            indent=2,
        )
        config_file.write("\n")


def load_config(config_path, profiles=None):
    ensure_default_config(config_path)
    with config_path.open("r", encoding="utf-8") as config_file:
        config_data = json.load(config_file)
    browsers = config_data.get("browsers", DEFAULT_BROWSERS)
    icon_size = config_data.get("icon_size", DEFAULT_ICON_SIZE)
    if (
        not isinstance(icon_size, list)
        or len(icon_size) != 2
        or not all(isinstance(value, int) and value > 0 for value in icon_size)
    ):
        raise ValueError(
            f"Invalid icon_size in {config_path}. Expected two positive integers."
        )
    if not isinstance(browsers, list) or not all(isinstance(path, str) for path in browsers):
        raise ValueError(f"Invalid browsers list in {config_path}. Expected a list of paths.")
    options = dict(OPTION_DEFAULTS)
    for key in options:
        if key in config_data:
            options[key] = config_data[key]
    urls = options["urls"]
    if not isinstance(urls, list) or not all(isinstance(url, str) for url in urls):
        raise ValueError(
            f"Invalid urls in {config_path}. Expected a list of URLs."
        )
    if not isinstance(options["new_window"], bool):
        raise ValueError(f"Invalid new_window in {config_path}. Expected true or false.")
    if not isinstance(options["profile_directory"], str) or not options["profile_directory"]:
        raise ValueError(
            f"Invalid profile_directory in {config_path}. Expected a profile directory name."
        )
    if profiles is None:
        profiles = {path: discover_browser_profiles(path) for path in browsers}
    entries, dropped = resolve_entries(browsers, config_data.get("entries", ABSENT), profiles)
    for problem in dropped:
        print(f"Ignoring entry in {config_path}: {problem}", file=sys.stderr)
    # An explicitly empty list means "no buttons", which must survive the
    # `or` fallbacks below; None means the key is absent.
    options["entries"] = (
        entries if "entries" in config_data else [{"entry": path, "profile": None} for path in browsers if browser_kind(path) not in PROFILE_REQUIRED_KINDS]
    )
    options["profiles"] = profiles
    return browsers, icon_size, options


def runtime_dependency_errors():
    missing = []
    for module_name, package_name in REQUIRED_MODULES:
        try:
            importlib.import_module(module_name)
        except ModuleNotFoundError:
            missing.append(package_name)
    if missing:
        missing_deps = ", ".join(sorted(set(missing)))
        return (
            "Missing dependencies: "
            f"{missing_deps}\nInstall with: python3 -m pip install {missing_deps}"
        )
    return None


def resolve_browser_entries(browser_paths):
    valid_entries = []
    missing_paths = []
    for browser_path in browser_paths:
        if Path(browser_path).is_file():
            valid_entries.append(browser_path)
        else:
            missing_paths.append(browser_path)
    if not valid_entries:
        missing_text = "\n".join(missing_paths) if missing_paths else "(none configured)"
        raise RuntimeError(
            "No usable browser desktop entries found.\n"
            "Configure valid .desktop file paths in:\n"
            f"{CONFIG_PATH}\n\nMissing paths:\n{missing_text}"
        )
    return valid_entries, missing_paths


def build_exec_command(
    exec_template, urls, options=None, apply_options=True, append_urls=None, profile=None, browser_kind_name=None
):
    options = OPTION_DEFAULTS if options is None else options
    append_urls = options["urls"] if append_urls is None else append_urls
    command = []
    saw_url_placeholder = False
    for token in shlex.split(exec_template):
        if token == "%u":
            saw_url_placeholder = True
            if urls:
                command.append(urls[0])
        elif token == "%U":
            saw_url_placeholder = True
            command.extend(urls)
        elif token in ("%f", "%F", "%d", "%D", "%n", "%N", "%i", "%c", "%k", "%v", "%m"):
            continue
        elif token == "%%":
            command.append("%")
        elif token.startswith("%"):
            continue
        else:
            # Although the desktop-entry specification requires URI field codes
            # to be separate arguments, a number of third-party entries use
            # forms such as ``--url=%u``.  Expand those too so selecting a
            # browser never silently drops the link.
            if "%u" in token:
                saw_url_placeholder = True
                if urls:
                    command.append(token.replace("%u", urls[0]))
            elif "%U" in token:
                saw_url_placeholder = True
                if urls:
                    command.extend(token.replace("%U", url) for url in urls)
            else:
                command.append(token)
    if urls and not saw_url_placeholder:
        command.extend(urls)
    command.extend(append_urls)
    if profile:
        # Brave picks the window for that profile itself; forcing --new-window
        # would open a second window next to an existing one.
        command[1:1] = (["-P", profile] if browser_kind_name in ("firefox", "zen") else [f"--profile-directory={profile}"])
    elif apply_options:
        profile = options["profile_directory"]
        flags = []
        if profile != OPTION_DEFAULTS["profile_directory"]:
            flags.append(f"--profile-directory={profile}")
        if options["new_window"]:
            flags.append("--new-window")
        if flags:
            command[1:1] = flags
    return command


def entry_label(entry_path, profile, profiles, DesktopEntry):
    name = DesktopEntry.DesktopEntry(entry_path).getName()
    if not profile:
        return name
    return f"{name}\n{profiles_for(entry_path, profiles).get(profile, profile)}"


def profile_hint(browser_name, profile_count):
    # Shown only as a tooltip in Settings, never as page text: it explains
    # where more profiles come from without cluttering the panel.
    if profile_count == 1:
        return f"Create a new profile in {browser_name} to use multiple profiles"
    if profile_count == 0:
        return f"No profiles found in {browser_name}; create a profile there to use multiple profiles"
    return None


def chooser_button_height(icon_height, has_profiled_entries, line_spacing):
    # A profiled button carries two text lines under the icon (browser and
    # profile name); reserving only one line clips the profile name.
    height = max(72, icon_height + 24)
    if has_profiled_entries:
        height += line_spacing
    return height


def save_entries(config_path, entries):
    data = json.loads(Path(config_path).read_text(encoding="utf-8"))
    data["entries"] = entries
    with Path(config_path).open("w", encoding="utf-8") as config_file:
        json.dump(data, config_file, indent=2)
        config_file.write("\n")


def build_selector_class(QtCore, QtGui, QtWidgets, DesktopEntry, IconTheme):
    class Selector(QtWidgets.QWidget):
        def __init__(self, browser_entries, icon_size, missing_paths, options=None):
            super(Selector, self).__init__()
            self.options = dict(OPTION_DEFAULTS) if options is None else options
            self.browser_entries = browser_entries
            self.entries = self.options.get("entries") or []
            self.profiles = self.options.get("profiles") or {}
            self.icon_size = icon_size
            self.missing_paths = missing_paths
            self.buttons = []
            self.setupWindow()

        def setupWindow(self):
            self.setObjectName("selectorWindow")
            self.setWindowFlags(
                QtCore.Qt.Window | QtCore.Qt.WindowTitleHint | QtCore.Qt.WindowCloseButtonHint
            )

            button_width = max(84, self.icon_size[0] + 24)
            probe_font = QtGui.QFont()
            probe_font.setPixelSize(12)
            button_height = chooser_button_height(
                self.icon_size[1],
                any(entry.get("profile") for entry in self.entries),
                QtGui.QFontMetrics(probe_font).lineSpacing(),
            )
            window_width = max(
                160, 32 + len(self.entries) * button_width
                + max(0, len(self.entries) - 1) * 10,
            )

            outer = QtWidgets.QVBoxLayout(self)
            outer.setContentsMargins(0, 0, 0, 0)
            card = QtWidgets.QFrame()
            card.setObjectName("chooserCard")
            outer.addWidget(card)
            layout = QtWidgets.QVBoxLayout(card)
            layout.setContentsMargins(16, 12, 16, 8)
            layout.setSpacing(0)

            has_url = bool(sys.argv[1:])
            if has_url:
                heading = QtWidgets.QHBoxLayout()
                heading.setSpacing(8)
                globe = QtWidgets.QLabel()
                globe.setPixmap(self.globePixmap())
                globe.setFixedSize(16, 16)
                heading.addWidget(globe)
                title = QtWidgets.QLabel("Open link with")
                title.setObjectName("chooserTitle")
                heading.addWidget(title)
                heading.addStretch()
                gear = QtWidgets.QToolButton()
                gear.setText("⚙")
                gear.setObjectName("gearButton")
                gear.setToolTip("Choose which browser profiles are listed")
                gear.setAccessibleName("Profile settings")
                gear.setFixedSize(20, 20)
                gear.clicked.connect(self.openSettings)
                heading.addWidget(gear)
                layout.addLayout(heading)
                layout.addSpacing(10)

                url_box = QtWidgets.QFrame()
                url_box.setObjectName("urlBox")
                url_box.setFixedHeight(32)
                url_layout = QtWidgets.QHBoxLayout(url_box)
                url_layout.setContentsMargins(9, 0, 8, 0)
                url_layout.setSpacing(6)
                url = sys.argv[1]
                url_label = QtWidgets.QLabel()
                url_label.setObjectName("urlLabel")
                url_label.setSizePolicy(
                    QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred
                )
                url_label.setToolTip(url)
                url_font = url_label.font()
                url_font.setPixelSize(12)
                url_font.setUnderline(True)
                url_label.setFont(url_font)
                url_label.setText(
                    url_label.fontMetrics().elidedText(
                        url, QtCore.Qt.ElideRight, window_width - 76
                    )
                )
                url_layout.addWidget(url_label, 1)
                arrow = QtWidgets.QLabel("↗")
                arrow.setObjectName("urlArrow")
                url_layout.addWidget(arrow)
                layout.addWidget(url_box)

            if not has_url:
                heading = QtWidgets.QHBoxLayout()
                heading.addStretch()
                gear = QtWidgets.QToolButton()
                gear.setText("⚙")
                gear.setObjectName("gearButton")
                gear.setToolTip("Choose which browser profiles are listed")
                gear.setAccessibleName("Profile settings")
                gear.setFixedSize(20, 20)
                gear.clicked.connect(self.openSettings)
                heading.addWidget(gear)
                layout.addLayout(heading)

            browsers = QtWidgets.QHBoxLayout()
            browsers.setSpacing(10)
            browsers.addStretch()
            for entry in self.entries:
                path = entry["entry"]
                profile = entry["profile"]
                desktop = DesktopEntry.DesktopEntry(path)
                icon = QtGui.QIcon()
                icon_path = IconTheme.getIconPath(desktop.getIcon())
                if icon_path:
                    icon.addPixmap(QtGui.QPixmap(icon_path))
                label = entry_label(path, profile, self.profiles, DesktopEntry)
                name = label.split("\n")[0]
                for suffix in (" Web Browser", " Browser"):
                    if name.endswith(suffix):
                        original_name = name
                        name = name[: -len(suffix)]
                        label = name + label[len(original_name):]
                        break
                if name in ("Google Chrome", "Microsoft Edge"):
                    name = name.split(" ", 1)[1]
                    label = name + label[len(label.split("\n")[0]):]
                button = QtWidgets.QToolButton()
                button_font = button.font()
                button_font.setPixelSize(12)
                button.setFont(button_font)
                metrics = button.fontMetrics()
                button.setText(
                    "\n".join(
                        metrics.elidedText(line, QtCore.Qt.ElideRight, button_width - 8)
                        for line in label.split("\n")
                    )
                )
                button.setIcon(icon)
                button.setIconSize(QtCore.QSize(*self.icon_size))
                button.setToolButtonStyle(QtCore.Qt.ToolButtonTextUnderIcon)
                button.setFixedSize(button_width, button_height)
                button.clicked.connect(partial(self.buttonClicked, entry))
                tooltip = desktop.getComment() or desktop.getName()
                if profile:
                    tooltip = f"{desktop.getName()} — {profiles_for(path, self.profiles).get(profile, profile)}"
                button.setToolTip(tooltip)
                button.setAccessibleName(label.replace("\n", " "))
                self.buttons.append(button)
                browsers.addWidget(button)
            browsers.addStretch()
            layout.addLayout(browsers)

            self.setStyleSheet("""
                QWidget#selectorWindow { background: #1c1c1c; }
                QFrame#chooserCard {
                    background: #1c1c1c;
                    border: 1px solid #303030;
                    border-radius: 17px;
                }
                QLabel { color: #f4f4f4; }
                QLabel#chooserTitle { font-size: 13px; font-weight: 600; }
                QFrame#urlBox { background: #151515; border-radius: 8px; }
                QLabel#urlLabel { font-size: 12px; }
                QLabel#urlArrow { color: #a4a4a4; font-size: 12px; }
                QToolButton#gearButton {
                    background: transparent;
                    color: #a4a4a4;
                    border: 0;
                    font-size: 14px;
                }
                QToolButton#gearButton:hover { background: #303030; }
                QToolButton {
                    background: transparent;
                    color: #f4f4f4;
                    border: 0;
                    border-radius: 9px;
                    font-size: 12px;
                    padding: 0;
                }
                QToolButton:hover, QToolButton:focus { background: #303030; }
                QToolButton:pressed { background: #3c3c3c; }
            """)
            self.setWindowTitle("Browser Selector")
            if self.missing_paths:
                self.setToolTip(
                    "Ignored missing browser entries:\n" + "\n".join(self.missing_paths)
                )

            url_section_height = 20 + 10 + 32 if has_url else 20
            self.setFixedSize(window_width, 12 + url_section_height + button_height + 8)
            pos = QtGui.QCursor().pos()
            screen = QtGui.QGuiApplication.screenAt(pos) or QtWidgets.QApplication.primaryScreen()
            bounds = screen.availableGeometry()
            x = max(bounds.left(), min(pos.x() - window_width // 2, bounds.right() - window_width + 1))
            y = max(bounds.top(), min(pos.y() - self.height() // 2, bounds.bottom() - self.height() + 1))
            self.move(x, y)
            self.show()

        def keyPressEvent(self, event):
            if event.key() == QtCore.Qt.Key_Escape:
                self.close()
                return
            super().keyPressEvent(event)

        def globePixmap(self):
            pixmap = QtGui.QPixmap(16, 16)
            pixmap.fill(QtCore.Qt.transparent)
            painter = QtGui.QPainter(pixmap)
            painter.setRenderHint(QtGui.QPainter.Antialiasing)
            painter.setPen(QtGui.QPen(QtGui.QColor("#a4a4a4"), 1.2))
            painter.drawEllipse(QtCore.QRectF(1.5, 1.5, 13, 13))
            painter.drawEllipse(QtCore.QRectF(5, 1.5, 6, 13))
            painter.drawLine(QtCore.QPointF(1.5, 8), QtCore.QPointF(14.5, 8))
            painter.end()
            return pixmap

        def openSettings(self):
            panel = QtWidgets.QDialog(self)
            panel.setWindowTitle("Browser profiles")
            # The chooser's stylesheet forces light label text app-wide; on the
            # dialog's palette background that would hide the browser names.
            panel.setStyleSheet("QLabel#settingsBrowserLabel { color: palette(window-text); }")
            form = QtWidgets.QVBoxLayout(panel)
            scroll = QtWidgets.QScrollArea()
            scroll.setWidgetResizable(True)
            contents = QtWidgets.QWidget()
            profile_form = QtWidgets.QVBoxLayout(contents)
            scroll.setWidget(contents)
            form.addWidget(scroll)
            panel.resize(460, 500)
            rows = []
            configured = {(e["entry"], e["profile"]) for e in self.entries}
            for path in self.browser_entries:
                browser_name = DesktopEntry.DesktopEntry(path).getName()
                label = QtWidgets.QLabel(browser_name)
                label.setObjectName("settingsBrowserLabel")
                profile_form.addWidget(label)
                available = profiles_for(path, self.profiles)
                hint = profile_hint(browser_name, len(available))
                if hint:
                    label.setToolTip(hint)
                if available:
                    for directory, name in sorted(available.items(), key=lambda kv: kv[1].casefold()):
                        check = QtWidgets.QCheckBox(name)
                        check.setChecked((path, directory) in configured)
                        profile_form.addWidget(check)
                        rows.append((path, directory, check))
                    # Preserve existing unprofiled entries until the user changes them.
                    if (path, None) in configured and browser_kind(path) not in PROFILE_REQUIRED_KINDS:
                        check = QtWidgets.QCheckBox("Default browser behavior")
                        check.setChecked(True)
                        profile_form.addWidget(check)
                        rows.append((path, None, check))
                elif browser_kind(path) not in PROFILE_REQUIRED_KINDS:
                    check = QtWidgets.QCheckBox("Show browser")
                    check.setChecked((path, None) in configured)
                    profile_form.addWidget(check)
                    rows.append((path, None, check))
            buttons = QtWidgets.QDialogButtonBox(
                QtWidgets.QDialogButtonBox.Save | QtWidgets.QDialogButtonBox.Cancel
            )
            buttons.accepted.connect(panel.accept)
            buttons.rejected.connect(panel.reject)
            form.addWidget(buttons)
            if panel.exec_() != QtWidgets.QDialog.Accepted:
                return
            updated = [
                {"entry": path, "profile": profile}
                for path, profile, check in rows
                if check.isChecked()
            ]
            kept, dropped = resolve_entries(self.browser_entries, updated, self.profiles)
            for problem in dropped:
                print(f"Ignoring entry: {problem}", file=sys.stderr)
            save_entries(CONFIG_PATH, kept)
            # The chooser is built once from the entries; restart to show them.
            self.close()
            subprocess.Popen([sys.executable, *sys.argv], start_new_session=True)
            sys.exit()

        def buttonClicked(self, entry):
            urls = sys.argv[1:]
            browser = entry["entry"]
            profile = entry["profile"]
            exec_name = DesktopEntry.DesktopEntry(browser).getExec()
            if profile:
                command = build_exec_command(exec_name, urls, profile=profile, browser_kind_name=browser_kind(browser))
            else:
                apply_options = Path(browser).name == "brave-browser.desktop"
                launch_urls = list(urls) + self.options["urls"]
                command = build_exec_command(
                    exec_name, launch_urls, self.options, apply_options, []
                )
            if not command:
                QtWidgets.QMessageBox.critical(
                    self,
                    "Browser Selector Error",
                    f"Could not build launch command from desktop entry:\n{browser}",
                )
                return
            subprocess.Popen(command, start_new_session=True)
            sys.exit()

    return Selector


def main():
    dependency_error = runtime_dependency_errors()
    if dependency_error:
        print(dependency_error, file=sys.stderr)
        return 1

    from PyQt5 import QtCore as _QtCore
    from PyQt5 import QtGui as _QtGui
    from PyQt5 import QtWidgets as _QtWidgets
    from xdg import DesktopEntry as _DesktopEntry
    from xdg import IconTheme as _IconTheme

    try:
        browser_entries_config, icon_size, options = load_config(CONFIG_PATH)
        browser_entries, missing_paths = resolve_browser_entries(browser_entries_config)
    except (OSError, ValueError, RuntimeError) as error:
        print(str(error), file=sys.stderr)
        return 1

    selector_class = build_selector_class(
        _QtCore, _QtGui, _QtWidgets, _DesktopEntry, _IconTheme
    )

    app = _QtWidgets.QApplication(sys.argv)
    selector_class(browser_entries, icon_size, missing_paths, options)
    return app.exec_()


if __name__ == "__main__":
    raise SystemExit(main())
