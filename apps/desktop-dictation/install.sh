#!/bin/bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
"$here/install-models.sh" "$@"
/usr/bin/python3 -I "$here/install-engine.py"
install -d "$HOME/.local/share/desktop-dictation" "$HOME/.config/systemd/user"
for file in dictate.py overlay.py glow.py history.py priority.py selection.py forest.jpg transcribe.py; do
    install -m 644 "$here/$file" "$HOME/.local/share/desktop-dictation/$file"
done
# Remove obsolete runtime files from earlier desktop-dictation installs.
rm -f -- "$HOME/.local/share/desktop-dictation/transcribe.cjs" "$HOME/.local/share/desktop-dictation/literal.py" \
    "$HOME/.local/share/desktop-dictation/__pycache__"/literal.*.pyc
install -d "$HOME/.local/share/desktop-dictation/fonts"
install -m 644 "$here/fonts/Inter-latin-variable.ttf" "$here/fonts/OFL.txt" "$HOME/.local/share/desktop-dictation/fonts/"
install -Dm644 "$here/last-dictation.desktop" "$HOME/.local/share/applications/last-dictation.desktop"
install -Dm644 "$here/dictation-history.desktop" "$HOME/.local/share/applications/dictation-history.desktop"
unit="desktop-dictation.service"
source_unit="$here/../../.config/systemd/user/$unit"
destination="$HOME/.config/systemd/user/$unit"
if [[ ! "$source_unit" -ef "$destination" ]]; then
    install -m 644 "$source_unit" "$destination"
fi
source_settings="$(realpath "$here/../../.config/desktop-dictation/settings.json")"
dest_settings="${XDG_CONFIG_HOME:-$HOME/.config}/desktop-dictation/settings.json"
if [[ -f "$source_settings" && ! -e "$dest_settings" && ! -L "$dest_settings" ]]; then
    install -d "$(dirname "$dest_settings")"
    ln -s "$source_settings" "$dest_settings"
fi
systemctl --user daemon-reload
systemctl --user enable "$unit"
systemctl --user restart "$unit"
