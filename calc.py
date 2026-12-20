#!/usr/bin/env python3
import ast
import json
import operator
from pathlib import Path
import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk

MAX_HISTORY = 15
CONFIG_FILE = Path.home() / ".config" / "ward-calc" / "state.json"

OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def safe_eval(expr: str):
    expr = expr.replace("×", "*").replace("÷", "/").replace("−", "-")
    tree = ast.parse(expr, mode="eval")

    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in OPERATORS:
            return OPERATORS[type(node.op)](_eval(node.left), _eval(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in OPERATORS:
            return OPERATORS[type(node.op)](_eval(node.operand))
        raise ValueError("Unsupported expression")

    result = _eval(tree)
    if isinstance(result, float) and result.is_integer():
        return str(int(result))
    text = f"{result:.10f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


class Calculator(Gtk.Window):
    def __init__(self):
        super().__init__(title="Calculator")
        self.set_default_size(340, 560)
        self.set_border_width(8)
        self.set_resizable(False)

        self.history = []  # List of (expr, result), newest last, max 15
        self.current_theme_mode = "system"
        self.remember_history = False
        self.load_state()

        self.settings = Gtk.Settings.get_default()
        self.default_theme = self.settings.get_property("gtk-theme-name") or "Adwaita"
        self.default_prefer_dark = bool(
            self.settings.get_property("gtk-application-prefer-dark-theme")
        )

        # Base widget sizing CSS
        self.base_css = Gtk.CssProvider()
        self.base_css.load_from_data(
            b"""
            entry { font-size: 26px; padding: 12px; font-weight: bold; }
            button { font-size: 16px; min-height: 44px; min-width: 56px; }
            .history-header { font-weight: bold; font-size: 12px; }
            """
        )
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(),
            self.base_css,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

        # Fallback palette CSS for themes that ignore dark/light hints
        self.mode_css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(),
            self.mode_css,
            Gtk.STYLE_PROVIDER_PRIORITY_USER,
        )

        # HeaderBar with History toggle, Settings gear, and Theme switcher
        header = Gtk.HeaderBar()
        header.set_show_close_button(True)
        header.props.title = "Calculator"
        self.set_titlebar(header)

        history_toggle = Gtk.ToggleButton()
        history_toggle.set_active(True)
        history_toggle.add(
            Gtk.Image.new_from_icon_name(
                "document-open-recent-symbolic", Gtk.IconSize.BUTTON
            )
        )
        history_toggle.set_tooltip_text("Toggle History")
        history_toggle.connect("toggled", self.on_toggle_history)
        header.pack_start(history_toggle)

        settings_button = Gtk.MenuButton()
        settings_button.add(
            Gtk.Image.new_from_icon_name(
                "emblem-system-symbolic", Gtk.IconSize.BUTTON
            )
        )
        settings_button.set_tooltip_text("Settings")
        header.pack_end(settings_button)

        settings_popover = Gtk.Popover()
        settings_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        settings_box.set_border_width(12)

        settings_title = Gtk.Label(label="Settings")
        settings_title.set_xalign(0.0)
        settings_title.get_style_context().add_class("history-header")
        settings_box.pack_start(settings_title, False, False, 0)

        remember_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        remember_label = Gtk.Label(label="Remember history between runs")
        remember_label.set_xalign(0.0)
        self.remember_switch = Gtk.Switch()
        self.remember_switch.set_active(self.remember_history)
        self.remember_switch.connect("notify::active", self.on_remember_history_toggled)
        remember_row.pack_start(remember_label, True, True, 0)
        remember_row.pack_end(self.remember_switch, False, False, 0)
        settings_box.pack_start(remember_row, False, False, 0)

        settings_box.show_all()
        settings_popover.add(settings_box)
        settings_button.set_popover(settings_popover)

        menu_button = Gtk.MenuButton()
        menu_button.add(
            Gtk.Image.new_from_icon_name(
                "preferences-desktop-theme-symbolic", Gtk.IconSize.BUTTON
            )
        )
        menu_button.set_tooltip_text("Theme")
        header.pack_end(menu_button)

        popover = Gtk.Popover()
        pop_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        pop_box.set_border_width(10)

        self.theme_buttons = {}
        for label, mode in [
            ("Follow System", "system"),
            ("Light Mode", "light"),
            ("Dark Mode", "dark"),
        ]:
            btn = Gtk.ModelButton(text=label)
            btn.connect("clicked", lambda _, m=mode: self.set_theme(m, save=True))
            pop_box.pack_start(btn, False, False, 0)
            self.theme_buttons[mode] = btn

        pop_box.show_all()
        popover.add(pop_box)
        menu_button.set_popover(popover)

        # Main vertical layout
        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.add(vbox)

        # History panel (up to 15 items)
        self.history_frame = Gtk.Frame()
        self.history_frame.set_shadow_type(Gtk.ShadowType.IN)
        history_vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        history_vbox.set_border_width(6)

        hist_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        hist_label = Gtk.Label(label="History (max 15)")
        hist_label.set_xalign(0.0)
        hist_label.get_style_context().add_class("history-header")
        hist_top.pack_start(hist_label, True, True, 0)

        clear_hist_btn = Gtk.Button(label="Clear")
        clear_hist_btn.set_relief(Gtk.ReliefStyle.NONE)
        clear_hist_btn.connect("clicked", self.on_clear_history)
        hist_top.pack_end(clear_hist_btn, False, False, 0)
        history_vbox.pack_start(hist_top, False, False, 0)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_min_content_height(130)

        self.history_listbox = Gtk.ListBox()
        self.history_listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.history_listbox.connect("row-activated", self.on_history_row_activated)
        scroller.add(self.history_listbox)
        history_vbox.pack_start(scroller, True, True, 0)

        self.history_frame.add(history_vbox)
        vbox.pack_start(self.history_frame, False, True, 0)

        # Display entry
        self.display = Gtk.Entry()
        self.display.set_alignment(1.0)
        self.display.set_editable(True)
        self.display.set_text("")
        self.display.connect("activate", lambda _: self.calculate())
        vbox.pack_start(self.display, False, False, 0)

        # Button grid
        grid = Gtk.Grid(row_spacing=6, column_spacing=6)
        grid.set_row_homogeneous(True)
        grid.set_column_homogeneous(True)
        vbox.pack_start(grid, True, True, 0)

        buttons = [
            ("C", 0, 0), ("(", 0, 1), (")", 0, 2), ("÷", 0, 3),
            ("7", 1, 0), ("8", 1, 1), ("9", 1, 2), ("×", 1, 3),
            ("4", 2, 0), ("5", 2, 1), ("6", 2, 2), ("−", 2, 3),
            ("1", 3, 0), ("2", 3, 1), ("3", 3, 2), ("+", 3, 3),
            ("0", 4, 0), (".", 4, 1), ("⌫", 4, 2), ("=", 4, 3),
        ]

        for label, row, col in buttons:
            btn = Gtk.Button(label=label)
            if label == "=":
                btn.get_style_context().add_class("suggested-action")
            elif label == "C":
                btn.get_style_context().add_class("destructive-action")
            btn.connect("clicked", self.on_button_clicked, label)
            grid.attach(btn, col, row, 1, 1)

        # Global key handler (Escape to clear)
        self.connect("key-press-event", self.on_key_press)

        # Apply saved state
        self.refresh_history_ui()
        self.set_theme(self.current_theme_mode, save=False)
        self.focus_display()

    def load_state(self):
        try:
            if CONFIG_FILE.exists():
                data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
                theme = data.get("theme", "system")
                if theme in ("system", "light", "dark"):
                    self.current_theme_mode = theme
                self.remember_history = bool(data.get("remember_history", False))
                if self.remember_history:
                    raw_hist = data.get("history", [])
                    if isinstance(raw_hist, list):
                        self.history = [
                            (str(item[0]), str(item[1]))
                            for item in raw_hist[-MAX_HISTORY:]
                            if isinstance(item, (list, tuple)) and len(item) == 2
                        ]
        except Exception:
            pass

    def save_state(self):
        try:
            CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
            data = {
                "theme": self.current_theme_mode,
                "remember_history": self.remember_history,
                "history": self.history[-MAX_HISTORY:] if self.remember_history else [],
            }
            CONFIG_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass

    def on_remember_history_toggled(self, switch, _pspec):
        self.remember_history = switch.get_active()
        self.save_state()
        self.focus_display()

    def focus_display(self):
        self.display.grab_focus()
        self.display.set_position(-1)

    def on_key_press(self, _widget, event):
        if event.keyval == Gdk.KEY_Escape:
            self.display.set_text("")
            self.focus_display()
            return True
        return False

    def _resolve_theme_name(self, want_dark: bool) -> str:
        base = self.default_theme
        if base.endswith("-dark"):
            base_light = base[:-5]
            base_dark = base
        else:
            base_light = base
            base_dark = f"{base}-dark"
        return base_dark if want_dark else base_light

    def set_theme(self, mode, save=True):
        self.current_theme_mode = mode

        if mode == "system":
            want_dark = self.default_prefer_dark
            theme_name = self.default_theme
            fallback_css = b""
        elif mode == "dark":
            want_dark = True
            theme_name = self._resolve_theme_name(True)
            fallback_css = b"""
            window, popover, .background { background-color: #1e1f22; color: #e6e7ea; }
            entry, list, row { background-color: #2b2d31; color: #f2f3f5; border-color: #3f4147; }
            button { background-image: none; background-color: #32343a; color: #e6e7ea; border-color: #4a4d55; }
            button:hover { background-color: #3e4149; }
            button.suggested-action { background-color: #2563eb; color: #ffffff; }
            button.destructive-action { background-color: #b91c1c; color: #ffffff; }
            """
        else:  # "light"
            want_dark = False
            theme_name = self._resolve_theme_name(False)
            fallback_css = b"""
            window, popover, .background { background-color: #f6f7f9; color: #1c1e21; }
            entry, list, row { background-color: #ffffff; color: #1c1e21; border-color: #d0d5dd; }
            button { background-image: none; background-color: #ffffff; color: #1c1e21; border-color: #cbd5e1; }
            button:hover { background-color: #e2e8f0; }
            button.suggested-action { background-color: #2563eb; color: #ffffff; }
            button.destructive-action { background-color: #dc2626; color: #ffffff; }
            """

        self.settings.set_property("gtk-theme-name", theme_name)
        self.settings.set_property("gtk-application-prefer-dark-theme", want_dark)
        self.mode_css.load_from_data(fallback_css)

        for m, btn in self.theme_buttons.items():
            btn.set_property("active", m == mode)

        if save:
            self.save_state()
        self.focus_display()

    def on_toggle_history(self, toggle_btn):
        self.history_frame.set_visible(toggle_btn.get_active())
        self.focus_display()

    def on_clear_history(self, _btn):
        self.history.clear()
        self.refresh_history_ui()
        self.save_state()
        self.focus_display()

    def refresh_history_ui(self):
        for child in self.history_listbox.get_children():
            self.history_listbox.remove(child)

        # Show most recent entry at the top
        for expr, result in reversed(self.history):
            row = Gtk.ListBoxRow()
            row.result_value = result
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            box.set_border_width(4)

            expr_lbl = Gtk.Label(label=expr)
            expr_lbl.set_xalign(1.0)
            expr_lbl.get_style_context().add_class("dim-label")

            res_lbl = Gtk.Label(label=f"= {result}")
            res_lbl.set_xalign(1.0)

            box.pack_start(expr_lbl, False, False, 0)
            box.pack_start(res_lbl, False, False, 0)
            row.add(box)
            row.show_all()
            self.history_listbox.add(row)

    def on_history_row_activated(self, _listbox, row):
        if hasattr(row, "result_value"):
            self.display.set_text(row.result_value)
            self.focus_display()

    def record_history(self, expr: str, result: str):
        self.history.append((expr, result))
        if len(self.history) > MAX_HISTORY:
            self.history = self.history[-MAX_HISTORY:]
        self.refresh_history_ui()
        if self.remember_history:
            self.save_state()

    def on_button_clicked(self, _, label):
        current = self.display.get_text()
        if label == "C":
            self.display.set_text("")
        elif label == "⌫":
            new_text = current[:-1] if len(current) > 1 else ""
            self.display.set_text(new_text)
        elif label == "=":
            self.calculate()
        else:
            if current in ("Error",) and label not in (".", "+", "−", "×", "÷"):
                self.display.set_text(label)
            else:
                self.display.set_text(current + label)
        self.focus_display()

    def calculate(self):
        expr = self.display.get_text().strip()
        try:
            result = safe_eval(expr)
            self.display.set_text(result)
            self.record_history(expr, result)
        except Exception:
            self.display.set_text("Error")
        self.focus_display()


if __name__ == "__main__":
    win = Calculator()
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()
