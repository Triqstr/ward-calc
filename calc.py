#!/usr/bin/env python3
import ast
import json
import operator
from pathlib import Path
import re
import subprocess
import threading
import urllib.error
import urllib.request
import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk

APP_VERSION = "1.0.4"
REPO_OWNER = "Triqstr"
REPO_NAME = "ward-calc"
LATEST_RELEASE_API = f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}/releases/latest"
RELEASES_PAGE_URL = f"https://github.com/{REPO_OWNER}/{REPO_NAME}/releases/latest"
UPDATE_TIMEOUT_SECONDS = 8

CONFIG_PATH = Path.home() / ".config" / "ward-calc" / "state.json"
MAX_HISTORY = 15

BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def parse_version(tag: str) -> tuple[int, ...]:
    parts = re.findall(r"\d+", tag or "")
    return tuple(int(p) for p in parts) if parts else (0,)


def format_number(value: float | int) -> str:
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return f"{value:.12g}"
    return str(value)


def safe_eval(expr: str) -> str:
    cleaned = expr.replace("^", "**").replace("×", "*").replace("÷", "/")
    tree = ast.parse(cleaned, mode="eval")

    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPS:
            return UNARY_OPS[type(node.op)](_eval(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in BIN_OPS:
            left = _eval(node.left)
            right = _eval(node.right)
            if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and right == 0:
                raise ZeroDivisionError("Division by zero")
            return BIN_OPS[type(node.op)](left, right)
        raise ValueError("Unsupported expression")

    return format_number(_eval(tree))


class CalculatorWindow(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Calculator")
        self.set_default_size(420, 480)
        self.set_border_width(8)

        self.state = self.load_state()
        self.history = list(self.state["history"]) if self.state["remember_history"] else []
        self.release_url = RELEASES_PAGE_URL
        self.checking_updates = False
        self.update_status_label = None
        self.check_updates_btn = None

        self.css_provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(),
            self.css_provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

        self.build_ui()
        self.apply_theme(self.state["theme"])
        self.refresh_history()
        self.clear_input()

    def load_state(self) -> dict:
        default = {"theme": "system", "remember_history": False, "history": []}
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            theme = data.get("theme", "system")
            if theme not in ("system", "light", "dark"):
                theme = "system"
            remember = bool(data.get("remember_history", False))
            hist = data.get("history", [])
            if not isinstance(hist, list):
                hist = []
            return {
                "theme": theme,
                "remember_history": remember,
                "history": [str(item) for item in hist[:MAX_HISTORY]],
            }
        except Exception:
            return default

    def save_state(self):
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "theme": self.state["theme"],
            "remember_history": self.state["remember_history"],
            "history": self.history[:MAX_HISTORY] if self.state["remember_history"] else [],
        }
        CONFIG_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def build_ui(self):
        header = Gtk.HeaderBar(title="Calculator", show_close_button=True)
        self.set_titlebar(header)

        self.history_toggle = Gtk.ToggleButton(label="History")
        self.history_toggle.connect("toggled", self.on_history_toggled)
        header.pack_end(self.history_toggle)

        gear_btn = Gtk.MenuButton()
        gear_btn.set_image(Gtk.Image.new_from_icon_name("emblem-system-symbolic", Gtk.IconSize.BUTTON))
        gear_btn.set_popover(self.build_settings_popover())
        header.pack_end(gear_btn)

        root = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        self.add(root)

        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        left.set_margin_end(6)
        root.pack1(left, resize=True, shrink=False)

        self.entry = Gtk.Entry()
        self.entry.set_alignment(1.0)
        self.entry.set_placeholder_text("")
        self.entry.connect("activate", self.on_evaluate)
        self.entry.connect("key-press-event", self.on_entry_key_press)
        left.pack_start(self.entry, False, False, 0)

        grid = Gtk.Grid(row_spacing=6, column_spacing=6, row_homogeneous=True, column_homogeneous=True)
        left.pack_start(grid, True, True, 0)

        buttons = [
            ("C", 0, 0), ("(", 1, 0), (")", 2, 0), ("/", 3, 0),
            ("7", 0, 1), ("8", 1, 1), ("9", 2, 1), ("*", 3, 1),
            ("4", 0, 2), ("5", 1, 2), ("6", 2, 2), ("-", 3, 2),
            ("1", 0, 3), ("2", 1, 3), ("3", 2, 3), ("+", 3, 3),
            ("0", 0, 4), (".", 1, 4), ("⌫", 2, 4), ("=", 3, 4),
        ]
        for label, col, row in buttons:
            btn = Gtk.Button(label=label)
            btn.connect("clicked", self.on_button_clicked, label)
            grid.attach(btn, col, row, 1, 1)

        self.history_panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.history_panel.set_size_request(170, -1)

        clear_hist_btn = Gtk.Button(label="Clear History")
        clear_hist_btn.connect("clicked", self.on_clear_history)
        self.history_panel.pack_start(clear_hist_btn, False, False, 0)

        self.history_scroller = Gtk.ScrolledWindow()
        self.history_scroller.set_vexpand(True)
        self.history_listbox = Gtk.ListBox()
        self.history_listbox.connect("row-activated", self.on_history_activated)
        self.history_scroller.add(self.history_listbox)
        self.history_panel.pack_start(self.history_scroller, True, True, 0)

        root.pack2(self.history_panel, resize=False, shrink=True)

        self.connect("key-press-event", self.on_window_key_press)

    def build_settings_popover(self) -> Gtk.Popover:
        pop = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_border_width(10)

        box.pack_start(Gtk.Label(label="Theme", xalign=0), False, False, 0)
        theme_combo = Gtk.ComboBoxText()
        themes = [("system", "Follow System"), ("light", "Light Mode"), ("dark", "Dark Mode")]
        for key, label in themes:
            theme_combo.append(key, label)
        theme_combo.set_active_id(self.state["theme"])
        theme_combo.connect("changed", self.on_theme_changed)
        box.pack_start(theme_combo, False, False, 0)

        remember_switch = Gtk.CheckButton(label="Remember history between runs")
        remember_switch.set_active(self.state["remember_history"])
        remember_switch.connect("toggled", self.on_remember_toggled)
        box.pack_start(remember_switch, False, False, 0)

        box.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 2)

        version_lbl = Gtk.Label(label=f"Version {APP_VERSION}", xalign=0)
        version_lbl.set_sensitive(False)
        box.pack_start(version_lbl, False, False, 0)

        self.check_updates_btn = Gtk.Button(label="Check for Updates")
        self.check_updates_btn.connect("clicked", self.on_check_updates_clicked)
        box.pack_start(self.check_updates_btn, False, False, 0)

        open_releases_btn = Gtk.Button(label="Open Releases Page")
        open_releases_btn.connect("clicked", self.on_open_releases_clicked)
        box.pack_start(open_releases_btn, False, False, 0)

        self.update_status_label = Gtk.Label(label="", xalign=0)
        self.update_status_label.set_line_wrap(True)
        self.update_status_label.set_max_width_chars(30)
        self.update_status_label.set_no_show_all(True)
        box.pack_start(self.update_status_label, False, False, 0)

        pop.add(box)
        box.show_all()
        self.update_status_label.hide()
        return pop

    def set_update_status(self, message: str):
        if self.update_status_label is None:
            return
        self.update_status_label.set_text(message)
        self.update_status_label.set_visible(bool(message))

    def on_check_updates_clicked(self, _btn):
        if self.checking_updates:
            return
        self.checking_updates = True
        if self.check_updates_btn is not None:
            self.check_updates_btn.set_sensitive(False)
        self.set_update_status("Checking GitHub releases...")
        threading.Thread(target=self._fetch_latest_release, daemon=True).start()

    def _fetch_latest_release(self):
        req = urllib.request.Request(
            LATEST_RELEASE_API,
            headers={
                "User-Agent": f"{REPO_NAME}/{APP_VERSION}",
                "Accept": "application/vnd.github+json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=UPDATE_TIMEOUT_SECONDS) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            tag = str(payload.get("tag_name") or "").strip()
            html_url = str(payload.get("html_url") or RELEASES_PAGE_URL).strip()
            if not tag:
                GLib.idle_add(self._finish_update_check, "No release tag found.", RELEASES_PAGE_URL)
                return

            remote_ver = parse_version(tag)
            local_ver = parse_version(APP_VERSION)
            if remote_ver > local_ver:
                msg = f"Update available: {tag} (current {APP_VERSION})"
            elif remote_ver == local_ver:
                msg = f"You are up to date ({APP_VERSION})."
            else:
                msg = f"Running newer build ({APP_VERSION} vs {tag})."
            GLib.idle_add(self._finish_update_check, msg, html_url)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                msg = "No published releases found yet."
            elif exc.code == 403:
                msg = "GitHub rate limit reached. Try again later."
            else:
                msg = f"Update check failed (HTTP {exc.code})."
            GLib.idle_add(self._finish_update_check, msg, RELEASES_PAGE_URL)
        except Exception:
            GLib.idle_add(
                self._finish_update_check,
                "Could not reach GitHub. Check connection.",
                RELEASES_PAGE_URL,
            )

    def _finish_update_check(self, message: str, url: str):
        self.checking_updates = False
        self.release_url = url or RELEASES_PAGE_URL
        if self.check_updates_btn is not None:
            self.check_updates_btn.set_sensitive(True)
        self.set_update_status(message)
        return False

    def on_open_releases_clicked(self, _btn):
        target = self.release_url or RELEASES_PAGE_URL
        try:
            Gtk.show_uri_on_window(self, target, Gdk.CURRENT_TIME)
        except Exception:
            try:
                subprocess.Popen(["xdg-open", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except Exception:
                self.set_update_status("Could not open browser automatically.")

    def apply_theme(self, mode: str):
        settings = Gtk.Settings.get_default()
        if mode == "dark":
            settings.set_property("gtk-application-prefer-dark-theme", True)
            css = b"window, entry, button, list { background-color: #1e1e22; color: #f1f1f4; }"
        elif mode == "light":
            settings.set_property("gtk-application-prefer-dark-theme", False)
            css = b"window, entry, button, list { background-color: #f6f7f9; color: #16181d; }"
        else:
            settings.set_property("gtk-application-prefer-dark-theme", False)
            css = b""
        self.css_provider.load_from_data(css)

    def clear_input(self):
        self.entry.set_text("")
        self.entry.set_position(-1)
        GLib.idle_add(self.focus_entry)

    def focus_entry(self):
        self.entry.grab_focus()
        return False

    def refresh_history(self):
        for row in self.history_listbox.get_children():
            self.history_listbox.remove(row)
        for item in self.history[:MAX_HISTORY]:
            lbl = Gtk.Label(label=item, xalign=1.0)
            lbl.set_margin_top(4)
            lbl.set_margin_bottom(4)
            lbl.set_margin_start(6)
            lbl.set_margin_end(6)
            self.history_listbox.add(lbl)
        self.history_listbox.show_all()

    def on_clear_history(self, _btn):
        self.history.clear()
        self.refresh_history()
        self.save_state()
        self.focus_entry()

    def on_history_toggled(self, btn):
        self.history_panel.set_visible(btn.get_active())
        self.focus_entry()

    def on_history_activated(self, _box, row):
        lbl = row.get_child()
        if lbl and "=" in lbl.get_text():
            result = lbl.get_text().split("=", 1)[1].strip()
            self.entry.set_text(result)
            self.entry.set_position(-1)
            self.focus_entry()

    def on_theme_changed(self, combo):
        mode = combo.get_active_id() or "system"
        self.state["theme"] = mode
        self.apply_theme(mode)
        self.save_state()
        self.focus_entry()

    def on_remember_toggled(self, btn):
        self.state["remember_history"] = btn.get_active()
        if not self.state["remember_history"]:
            self.history.clear()
            self.refresh_history()
        self.save_state()
        self.focus_entry()

    def on_button_clicked(self, _btn, label: str):
        if label == "C":
            self.clear_input()
            return
        if label == "⌫":
            text = self.entry.get_text()
            self.entry.set_text(text[:-1])
            self.entry.set_position(-1)
            self.focus_entry()
            return
        if label == "=":
            self.on_evaluate(self.entry)
            return
        self.entry.set_text(self.entry.get_text() + label)
        self.entry.set_position(-1)
        self.focus_entry()

    def on_evaluate(self, _entry):
        expr = self.entry.get_text().strip()
        if not expr:
            self.clear_input()
            return
        try:
            result = safe_eval(expr)
        except Exception:
            self.entry.set_text("Error")
            self.entry.set_position(-1)
            self.focus_entry()
            return

        record = f"{expr} = {result}"
        self.history.insert(0, record)
        del self.history[MAX_HISTORY:]
        self.refresh_history()
        if self.state["remember_history"]:
            self.save_state()

        self.entry.set_text(result)
        self.entry.set_position(-1)
        self.focus_entry()

    def on_entry_key_press(self, _entry, event):
        if event.keyval == Gdk.KEY_Escape:
            self.clear_input()
            return True
        return False

    def on_window_key_press(self, _win, event):
        if event.keyval == Gdk.KEY_Escape:
            self.clear_input()
            return True
        return False


class CalculatorApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="io.github.triqstr.wardcalc")

    def do_activate(self):
        win = self.props.active_window or CalculatorWindow(self)
        win.history_panel.set_visible(False)
        win.show_all()
        win.history_panel.set_visible(False)
        win.clear_input()


if __name__ == "__main__":
    CalculatorApp().run()