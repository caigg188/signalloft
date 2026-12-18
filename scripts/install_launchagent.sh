#!/bin/sh
set -eu
. "$(dirname "$0")/launchagent_paths.sh"
CONFIG="$HOME/Library/Application Support/signalloft/config.yaml"
PY="$PROJECT/.venv/bin/python"
mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
# Encode paths containing spaces, ampersands and other XML characters safely.
"$PY" - "$PLIST" "$LABEL" "$PY" "$CONFIG" "$PROJECT" <<'PYTHON'
import os
import plistlib
import sys
import tempfile
from pathlib import Path

dest, label, python, config, project = sys.argv[1:]
job = {
    "Label": label,
    "ProgramArguments": [python, "-m", "signalloft", "--config", config, "serve"],
    "WorkingDirectory": project,
    "EnvironmentVariables": {"PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1"},
    "RunAtLoad": True,
    "KeepAlive": True,
    "ThrottleInterval": 10,
}
with tempfile.NamedTemporaryFile(dir=Path(dest).parent, delete=False) as f:
    try:
        plistlib.dump(job, f)
        f.flush()
        os.replace(f.name, dest)
    finally:
        Path(f.name).unlink(missing_ok=True)
PYTHON
plutil -lint "$PLIST"
launchctl bootout "gui/$(id -u)/$LABEL" >/dev/null 2>&1 || true
sleep 1
ok=0
for i in 1 2 3 4 5; do
  if launchctl bootstrap "gui/$(id -u)" "$PLIST" >/dev/null 2>&1; then ok=1; break; fi
  sleep 1
done
if [ "$ok" != 1 ]; then
  echo "launchctl bootstrap failed; try: launchctl bootstrap gui/$(id -u) $PLIST" >&2
  exit 1
fi
launchctl enable "gui/$(id -u)/$LABEL"
launchctl kickstart "gui/$(id -u)/$LABEL"
echo "installed $PLIST"
