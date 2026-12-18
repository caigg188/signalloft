# Sourced by the login item scripts. Reuse the previous label on an existing installation.
PROJECT="$(cd "$(dirname "$0")/.." && pwd)"
LABEL="local.signalloft"
LABEL_FILE="$PROJECT/.local/launchagent-label"
if [ -f "$LABEL_FILE" ]; then
  LABEL="$(cat "$LABEL_FILE")"
  case "$LABEL" in
    *[!a-zA-Z0-9._-]*) echo "Invalid login item label" >&2; exit 1 ;;
    local.signalloft|local.*.signalloft) ;;
    *) echo "Invalid login item label" >&2; exit 1 ;;
  esac
fi
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
