#!/bin/sh
set -eu
. "$(dirname "$0")/launchagent_paths.sh"
launchctl bootout "gui/$(id -u)/$LABEL" >/dev/null 2>&1 || true
rm -f "$PLIST"
echo "removed $LABEL"
