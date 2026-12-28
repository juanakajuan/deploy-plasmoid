#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

id=com.juanix.deploy
if [[ -d "${XDG_DATA_HOME:-$HOME/.local/share}/plasma/plasmoids/$id" ]]; then
    kpackagetool6 -t Plasma/Applet -u package
    # plasmashell keeps the old QML in memory until it restarts.
    systemctl --user try-restart plasma-plasmashell
    echo "Updated the Deploy widget."
else
    kpackagetool6 -t Plasma/Applet -i package
    echo "Installed the Deploy widget. Add it from the panel's Add Widgets list."
fi
