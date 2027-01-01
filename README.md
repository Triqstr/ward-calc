# Ward's Calculator

> **Alpha.** The main features work and the author uses it almost daily, but nobody else has tested it yet, so expect bugs and changes. Double-check any answer that matters, especially with very long or very large numbers.

A lightweight GTK 3 desktop calculator for Debian Linux written in Python.

## Features
- Theme switcher: **Follow System**, **Light Mode**, and **Dark Mode** (with CSS fallback for themes without a dark variant)
- Toggleable **History** panel holding up to 15 calculations
- **Settings** gear with a **Remember history between runs** toggle (off by default)
- Auto-focus on the input box so you can mix typing and button clicks, plus `Enter` to calculate and `Escape` to clear
## Checking for Updates

Starting in **v1.0.4**, `ward-calc` includes a built-in update checker inside the **Settings** (gear icon) menu:

- **Check for Updates:** Checks the latest GitHub release in the background and compares it against the installed version.
- **Open Releases Page:** Opens the release page in your default browser so you can download the latest `.deb` package if an update is available.

To install a newer `.deb` release after downloading it:

```bash
sudo apt install -y ~/Downloads/ward-calc_X.X.X_all.deb
```

## Dependencies
```bash
sudo apt update && sudo apt install -y python3-gi gir1.2-gtk-3.0
```

## Install (from a GitHub Release .deb)
1. Download the latest ward-calc_*_all.deb from the **Releases** page.
2. Install it:
```bash
sudo apt install -y ~/Downloads/ward-calc_1.0.1_all.deb
```

## Build & Install from Source
```bash
git clone https://github.com/<your-username>/ward-calc.git
cd ward-calc

PKG_DIR=/tmp/ward-calc_1.0.0_all
rm -rf "$PKG_DIR"
mkdir -p "$PKG_DIR/DEBIAN" "$PKG_DIR/usr/bin" "$PKG_DIR/usr/share/applications"

cp calc.py "$PKG_DIR/usr/bin/ward-calc"
chmod 755 "$PKG_DIR/usr/bin/ward-calc"

cat <<CONTROL > "$PKG_DIR/DEBIAN/control"
Package: ward-calc
Version: 1.0.0
Section: utils
Priority: optional
Architecture: all
Depends: python3, python3-gi, gir1.2-gtk-3.0
Maintainer: John Ward <john@example.invalid>
Description: GTK 3 desktop calculator with theme toggle and 15-item history
CONTROL

cat <<DESKTOP > "$PKG_DIR/usr/share/applications/ward-calc.desktop"
[Desktop Entry]
Type=Application
Name=Ward's Calculator
Comment=GTK 3 calculator with light/dark mode and 15-item history
Exec=/usr/bin/ward-calc
Icon=accessories-calculator
Terminal=false
Categories=Utility;Calculator;
StartupNotify=true
DESKTOP

dpkg-deb --build --root-owner-group "$PKG_DIR"
sudo apt install -y "${PKG_DIR}.deb"
```

## Uninstall
```bash
sudo apt remove ward-calc
```

## Project status

Ward's Calculator is **alpha**. That means it works for its author, but nobody else has tried it yet. The version number is already above 1.0, but that does not mean the app is stable.

Goals before calling it stable:
- Other people have installed it and used it without serious problems.
- Automated tests check the math before each release.
- Settings and saved history keep working after an update.

**Backing up your data:** once you change a setting, the app keeps your settings in one small file, `~/.config/ward-calc/state.json`. Your history is in it too, but only if you turned on **Remember history between runs**. To make a copy:

```bash
cp ~/.config/ward-calc/state.json ~/ward-calc-backup.json
```

**Reporting bugs:** open an issue at https://github.com/Triqstr/ward-calc/issues. Include what you typed, what you expected and what you got.

## Support Ward's Calculator

Ward's Calculator is free. If it is useful to you, you can support it on [Ko-fi](https://ko-fi.com/futureflow). There is also a **♥ Donate** button in the **Settings** (gear icon) menu.

## How this was made

I am not a programmer by background. The code was written with the help of an AI assistant (Claude, by Anthropic). I direct the design and test the app. Bug reports and code reviews are welcome.

## License
This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## Installation

Download the latest `ward-calc_*_all.deb` package from [Releases](https://github.com/Triqstr/ward-calc/releases) into `~/Downloads`, then install it:

```bash
sudo apt install -y ~/Downloads/ward-calc_*_all.deb
```

Or double-click the `.deb` file in `~/Downloads` to open it with your desktop package installer.
