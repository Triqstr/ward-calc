#!/usr/bin/env python3
import ast
import json
import math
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

APP_VERSION = "1.0.9"
APP_NAME = "Ward's Calculator"
REPO_OWNER = "Triqstr"
REPO_NAME = "ward-calc"
LATEST_RELEASE_API = f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}/releases/latest"
DONATE_URL = "https://ko-fi.com/futureflow"
RELEASES_PAGE_URL = f"https://github.com/{REPO_OWNER}/{REPO_NAME}/releases/latest"
UPDATE_TIMEOUT_SECONDS = 8

CONFIG_PATH = Path.home() / ".config" / "ward-calc" / "state.json"
MAX_HISTORY = 15
ERROR_TEXT = "Error"
OPERATOR_CHARS = "+-*/%^×÷"

# Whole-number powers bigger than this many bits (about 3,900 digits) are refused,
# because working them out could freeze the window.
MAX_POWER_BITS = 13000

DEFAULT_DISPLAY_FONT_SIZE = 28
MIN_DISPLAY_FONT_SIZE = 14
MAX_DISPLAY_FONT_SIZE = 72

DEFAULT_BUTTON_FONT_SIZE = 16
MIN_BUTTON_FONT_SIZE = 10
MAX_BUTTON_FONT_SIZE = 40


def parse_version(tag: str) -> tuple[int, ...]:
    parts = re.findall(r"\d+", tag or "")
    return tuple(int(p) for p in parts) if parts else (0,)


def format_number(value: float | int) -> str:
    if isinstance(value, float):
        if not math.isfinite(value):
            raise OverflowError("Result is too large")
        if value.is_integer() and abs(value) < 1e15:
            return str(int(value))
        return f"{value:.15g}"
    return str(value)


def safe_pow(left, right):
    if isinstance(left, int) and isinstance(right, int) and right > 0 and abs(left) > 1:
        if left.bit_length() * right > MAX_POWER_BITS:
            raise OverflowError("Power is too large")
    result = operator.pow(left, right)
    if isinstance(result, complex):
        raise ValueError("Result is not a real number")
    return result


def safe_div(left, right):
    # Whole numbers that divide evenly stay exact, however long they are.
    if isinstance(left, int) and isinstance(right, int) and left % right == 0:
        return left // right
    return operator.truediv(left, right)


BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: safe_div,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: safe_pow,
}
UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def safe_eval(expr: str) -> str:
    cleaned = expr.replace("^", "**").replace("×", "*").replace("÷", "/")
    # Drop leading zeros (007 -> 7), which Python does not accept.
    cleaned = re.sub(r"(?<![\w.])0+(?=\d)", "", cleaned)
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
            if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and right == 0:
                raise ZeroDivisionError("Division by zero")
            return BIN_OPS[type(node.op)](left, right)
        raise ValueError("Unsupported expression")

    return format_number(_eval(tree))


def _clamp_int(value, default: int, low: int, high: int) -> int:
    try:
        num = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, num))


class CalculatorWindow(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=APP_NAME)
        self.set_default_size(420, 480)
        self.set_border_width(8)

        self.state = self.load_state()
        self.history = list(self.state["history"]) if self.state["remember_history"] else []
        self.showing_result = False
        self.release_url = RELEASES_PAGE_URL
        self.release_tag = ""
        self.release_notes = None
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
        self.apply_styles()
        self.refresh_history()
        self.clear_input()

    def load_state(self) -> dict:
        default = {
            "theme": "system",
            "remember_history": False,
            "history": [],
            "display_font_size": DEFAULT_DISPLAY_FONT_SIZE,
            "button_font_size": DEFAULT_BUTTON_FONT_SIZE,
        }
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            theme = data.get("theme", "system")
            if theme not in ("system", "light", "dark"):
                theme = "system"
            remember = bool(data.get("remember_history", False))
            hist = data.get("history", [])
            if not isinstance(hist, list):
                hist = []
            display_size = _clamp_int(
                data.get("display_font_size", DEFAULT_DISPLAY_FONT_SIZE),
                DEFAULT_DISPLAY_FONT_SIZE,
                MIN_DISPLAY_FONT_SIZE,
                MAX_DISPLAY_FONT_SIZE,
            )
            button_size = _clamp_int(
                data.get("button_font_size", DEFAULT_BUTTON_FONT_SIZE),
                DEFAULT_BUTTON_FONT_SIZE,
                MIN_BUTTON_FONT_SIZE,
                MAX_BUTTON_FONT_SIZE,
            )
            return {
                "theme": theme,
                "remember_history": remember,
                "history": [str(item) for item in hist[:MAX_HISTORY]],
                "display_font_size": display_size,
                "button_font_size": button_size,
            }
        except Exception:
            return default

    def save_state(self):
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "theme": self.state["theme"],
            "remember_history": self.state["remember_history"],
            "history": self.history[:MAX_HISTORY] if self.state["remember_history"] else [],
            "display_font_size": self.state["display_font_size"],
            "button_font_size": self.state["button_font_size"],
        }
        CONFIG_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def build_ui(self):
        header = Gtk.HeaderBar(title=APP_NAME, show_close_button=True)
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
        self.entry.get_style_context().add_class("calc-display")
        self.entry.connect("activate", self.on_evaluate)
        self.entry.connect("changed", self.on_entry_changed)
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
            btn.get_style_context().add_class("calc-button")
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

        display_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        display_row.pack_start(Gtk.Label(label="Display font (px)", xalign=0), True, True, 0)
        display_spin = Gtk.SpinButton.new_with_range(
            MIN_DISPLAY_FONT_SIZE, MAX_DISPLAY_FONT_SIZE, 2
        )
        display_spin.set_value(self.state["display_font_size"])
        display_spin.connect("value-changed", self.on_display_font_changed)
        display_row.pack_end(display_spin, False, False, 0)
        box.pack_start(display_row, False, False, 0)

        button_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        button_row.pack_start(Gtk.Label(label="Button font (px)", xalign=0), True, True, 0)
        button_spin = Gtk.SpinButton.new_with_range(
            MIN_BUTTON_FONT_SIZE, MAX_BUTTON_FONT_SIZE, 1
        )
        button_spin.set_value(self.state["button_font_size"])
        button_spin.connect("value-changed", self.on_button_font_changed)
        button_row.pack_end(button_spin, False, False, 0)
        box.pack_start(button_row, False, False, 0)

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

        whats_new_btn = Gtk.Button(label="What's New")
        whats_new_btn.connect("clicked", self.on_whats_new_clicked)
        box.pack_start(whats_new_btn, False, False, 0)

        open_releases_btn = Gtk.Button(label="Open Releases Page")
        open_releases_btn.connect("clicked", self.on_open_releases_clicked)
        box.pack_start(open_releases_btn, False, False, 0)

        donate_btn = Gtk.Button(label="♥ Donate")
        donate_btn.set_tooltip_text(f"Support {APP_NAME}: opens {DONATE_URL} in your web browser")
        donate_btn.connect("clicked", self.on_donate_clicked)
        box.pack_start(donate_btn, False, False, 0)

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
            body = str(payload.get("body") or "").strip()
            if not tag:
                GLib.idle_add(
                    self._finish_update_check,
                    "No release tag found.",
                    RELEASES_PAGE_URL,
                    "",
                    None,
                )
                return

            remote_ver = parse_version(tag)
            local_ver = parse_version(APP_VERSION)
            if remote_ver > local_ver:
                msg = f"Update available: {tag} (current {APP_VERSION})"
            elif remote_ver == local_ver:
                msg = f"You are up to date ({APP_VERSION})."
            else:
                msg = f"Running newer build ({APP_VERSION} vs {tag})."
            notes = body if body else "No release notes provided for this version."
            GLib.idle_add(self._finish_update_check, msg, html_url, tag, notes)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                msg = "No published releases found yet."
            elif exc.code == 403:
                msg = "GitHub rate limit reached. Try again later."
            else:
                msg = f"Update check failed (HTTP {exc.code})."
            GLib.idle_add(self._finish_update_check, msg, RELEASES_PAGE_URL, "", None)
        except Exception:
            GLib.idle_add(
                self._finish_update_check,
                "Could not reach GitHub. Check connection.",
                RELEASES_PAGE_URL,
                "",
                None,
            )

    def _finish_update_check(self, message: str, url: str, tag: str, notes: str | None):
        self.checking_updates = False
        self.release_url = url or RELEASES_PAGE_URL
        if tag:
            self.release_tag = tag
        if notes is not None:
            self.release_notes = notes
        if self.check_updates_btn is not None:
            self.check_updates_btn.set_sensitive(True)
        self.set_update_status(message)
        return False

    def on_whats_new_clicked(self, _btn):
        if self.release_notes is None:
            title = f"What's New (v{APP_VERSION})"
            body = "Release notes have not been fetched yet. Click Check for Updates first, or open the Releases page."
        else:
            version_label = self.release_tag or f"v{APP_VERSION}"
            title = f"What's New in {version_label}"
            body = self.release_notes

        dialog = Gtk.Dialog(
            title=title,
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL | Gtk.DialogFlags.DESTROY_WITH_PARENT,
        )
        dialog.set_default_size(460, 300)
        dialog.add_button("Open Releases Page", Gtk.ResponseType.APPLY)
        dialog.add_button("Close", Gtk.ResponseType.CLOSE)

        content = dialog.get_content_area()
        content.set_border_width(10)

        scroller = Gtk.ScrolledWindow()
        scroller.set_vexpand(True)
        scroller.set_hexpand(True)
        scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)

        text_view = Gtk.TextView()
        text_view.set_editable(False)
        text_view.set_cursor_visible(False)
        text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        text_view.set_top_margin(6)
        text_view.set_bottom_margin(6)
        text_view.set_left_margin(8)
        text_view.set_right_margin(8)
        text_view.get_buffer().set_text(body)

        scroller.add(text_view)
        content.pack_start(scroller, True, True, 0)
        dialog.show_all()

        response = dialog.run()
        dialog.destroy()
        if response == Gtk.ResponseType.APPLY:
            self.on_open_releases_clicked(None)

    def on_open_releases_clicked(self, _btn):
        self.open_in_browser(self.release_url or RELEASES_PAGE_URL)

    def on_donate_clicked(self, _btn):
        self.open_in_browser(DONATE_URL)

    def open_in_browser(self, target: str):
        try:
            Gtk.show_uri_on_window(self, target, Gdk.CURRENT_TIME)
        except Exception:
            try:
                subprocess.Popen(["xdg-open", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except Exception:
                self.set_update_status("Could not open browser automatically.")

    def apply_styles(self):
        mode = self.state["theme"]
        settings = Gtk.Settings.get_default()
        if mode == "dark":
            settings.set_property("gtk-application-prefer-dark-theme", True)
            theme_css = "window, entry, button, list { background-color: #1e1e22; color: #f1f1f4; }"
        elif mode == "light":
            settings.set_property("gtk-application-prefer-dark-theme", False)
            theme_css = "window, entry, button, list { background-color: #f6f7f9; color: #16181d; }"
        else:
            settings.set_property("gtk-application-prefer-dark-theme", False)
            theme_css = ""

        disp_size = self.state["display_font_size"]
        btn_size = self.state["button_font_size"]
        font_css = (
            f"entry.calc-display {{ font-size: {disp_size}px; }} "
            f"button.calc-button {{ font-size: {btn_size}px; }}"
        )
        css = f"{theme_css} {font_css}".strip().encode("utf-8")
        self.css_provider.load_from_data(css)

    def clear_input(self):
        self.entry.set_text("")
        self.entry.set_position(-1)
        GLib.idle_add(self.focus_entry)

    def focus_entry(self):
        # Plain grab_focus() selects all the text, so the next key would replace it.
        self.entry.grab_focus_without_selecting()
        return False

    def show_result(self, text: str):
        # Select the result so typing a number starts fresh and Ctrl+C copies it.
        self.entry.set_text(text)
        self.entry.grab_focus()
        self.entry.select_region(0, -1)
        self.showing_result = True

    def on_entry_changed(self, _entry):
        self.showing_result = False

    def result_is_selected(self) -> bool:
        bounds = self.entry.get_selection_bounds()
        return self.showing_result and bool(bounds) and bounds == (0, self.entry.get_text_length())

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
            self.show_result(result)

    def on_theme_changed(self, combo):
        mode = combo.get_active_id() or "system"
        self.state["theme"] = mode
        self.apply_styles()
        self.save_state()
        self.focus_entry()

    def on_display_font_changed(self, spin):
        self.state["display_font_size"] = _clamp_int(
            spin.get_value(),
            DEFAULT_DISPLAY_FONT_SIZE,
            MIN_DISPLAY_FONT_SIZE,
            MAX_DISPLAY_FONT_SIZE,
        )
        self.apply_styles()
        self.save_state()

    def on_button_font_changed(self, spin):
        self.state["button_font_size"] = _clamp_int(
            spin.get_value(),
            DEFAULT_BUTTON_FONT_SIZE,
            MIN_BUTTON_FONT_SIZE,
            MAX_BUTTON_FONT_SIZE,
        )
        self.apply_styles()
        self.save_state()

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
            self.entry.set_text("" if text == ERROR_TEXT else text[:-1])
            self.entry.set_position(-1)
            self.focus_entry()
            return
        if label == "=":
            self.on_evaluate(self.entry)
            return
        text = self.entry.get_text()
        # After an error, or a new number after a result, start fresh.
        if text == ERROR_TEXT or (self.result_is_selected() and label not in OPERATOR_CHARS + ")"):
            text = ""
        self.entry.set_text(text + label)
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
            self.show_result(ERROR_TEXT)
            return

        record = f"{expr} = {result}"
        self.history.insert(0, record)
        del self.history[MAX_HISTORY:]
        self.refresh_history()
        if self.state["remember_history"]:
            self.save_state()

        self.show_result(result)

    def on_entry_key_press(self, _entry, event):
        if event.keyval == Gdk.KEY_Escape:
            self.clear_input()
            return True
        # Typing an operator after a result carries on from that result.
        code = Gdk.keyval_to_unicode(event.keyval)
        if code and chr(code) in OPERATOR_CHARS and self.result_is_selected():
            if self.entry.get_text() != ERROR_TEXT:
                self.entry.set_position(-1)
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
