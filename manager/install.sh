#!/bin/bash
# Install Wallpaper Engine Manager for the current user (no root needed).
set -euo pipefail
src="$(cd "$(dirname "$0")" && pwd)"
dest="$HOME/.local/share/we-wallpaper-manager"
mkdir -p "$dest" "$HOME/.local/share/applications" "$HOME/.local/bin"
install -m644 "$src/we_backend.py" "$dest/we_backend.py"
install -m644 "$src/we_props.py" "$dest/we_props.py"
install -m755 "$src/we_manager.py" "$dest/we_manager.py"
ln -sf "$dest/we_manager.py" "$HOME/.local/bin/we-wallpaper-manager"
cat > "$HOME/.local/share/applications/we-wallpaper-manager.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Wallpaper Engine Manager
Name[uk]=Керування шпалерами Wallpaper Engine
Comment=Browse, apply and download Wallpaper Engine wallpapers
Comment[uk]=Перегляд, застосування й завантаження шпалер Wallpaper Engine
Exec=python3 $dest/we_manager.py
Icon=preferences-desktop-wallpaper
Categories=Settings;DesktopSettings;Qt;KDE;
Keywords=wallpaper;engine;steam;workshop;шпалери;
StartupWMClass=we-wallpaper-manager
EOF
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
echo "Встановлено: $dest"
