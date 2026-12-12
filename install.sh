#!/bin/sh
# Aquaticy installieren -- nur die normale Ausgabe. Der Ordner server/ (Aquaticy-Server)
# wird weder geladen noch installiert (Teil-Klon mit sparse checkout).
#
#   curl -fsSL \
#     https://raw.githubusercontent.com/Evodragon976/Aquaticy-Ai/Aquaticy-ai/install.sh | sh
#   sh install.sh [Zielordner]          # Standard: ~/Aquaticy-Ai
#
# Noch einmal ausfuehren = aktualisieren. Den Server installiert install-server.sh.
set -eu

REPO="${AQUATICY_REPO:-https://github.com/Evodragon976/Aquaticy-Ai.git}"
BRANCH="${AQUATICY_BRANCH:-Aquaticy-ai}"
ZIEL="${1:-$HOME/Aquaticy-Ai}"

fehlt() {
  echo "Es fehlt: $1. $2" >&2
  exit 1
}
command -v git >/dev/null 2>&1 || fehlt "git" "Installiere git und starte das Skript neu."
command -v uv >/dev/null 2>&1 || fehlt "uv" \
  "Installiere es mit: curl -LsSf https://astral.sh/uv/install.sh | sh"

if [ -d "$ZIEL/.git" ]; then
  # Gross/klein egal (wie -like in PowerShell): GitHub nimmt beides an.
  herkunft="$(git -C "$ZIEL" remote get-url origin 2>/dev/null | tr '[:upper:]' '[:lower:]')"
  repo_klein="$(printf '%s' "$REPO" | tr '[:upper:]' '[:lower:]')"
  case "$herkunft" in
    *aquaticy-ai*|"$repo_klein") ;;
    *) echo "$ZIEL ist ein anderer Klon (nicht Aquaticy-Ai). Wähle einen anderen Ordner:" >&2
       echo "  sh install.sh <Ordner>" >&2
       exit 1 ;;
  esac
  echo "Aktualisiere Aquaticy in $ZIEL …"
  git -C "$ZIEL" sparse-checkout set --no-cone '/*' '!/server/'
  # Ein Klon auf einem anderen Branch (etwa nach einem Klon ohne --branch) holt sonst den
  # Update-Branch in den falschen Branch -- oder bricht ab.
  git -C "$ZIEL" fetch origin "$BRANCH"
  git -C "$ZIEL" switch "$BRANCH" 2>/dev/null || git -C "$ZIEL" switch -c "$BRANCH" FETCH_HEAD
  git -C "$ZIEL" pull --ff-only origin "$BRANCH"
elif [ -e "$ZIEL" ]; then
  echo "$ZIEL gibt es schon und ist kein Git-Ordner. Wähle einen anderen Ordner:" >&2
  echo "  sh install.sh <Ordner>" >&2
  exit 1
else
  echo "Lade Aquaticy nach $ZIEL (ohne den Server-Teil) …"
  git clone --filter=blob:none --sparse --single-branch --branch "$BRANCH" "$REPO" "$ZIEL"
  git -C "$ZIEL" sparse-checkout set --no-cone '/*' '!/server/'
fi

cd "$ZIEL"
uv tool install --force --reinstall .
echo "Fertig. Starte mit: aquaticy setup"
aquaticy --version || echo "Öffne ein neues Terminal, falls aquaticy noch nicht gefunden wird."
