#!/bin/sh
# Aquaticy-Server installieren -- nur der Ordner server/. Die normale Ausgabe im Hauptordner
# wird weder geladen noch installiert (Teil-Klon mit sparse checkout).
#
#   curl -fsSL \
#     https://raw.githubusercontent.com/Evodragon976/Aquaticy-Ai/Aquaticy-ai/install-server.sh | sh
#   sh install-server.sh [Zielordner]   # Standard: ~/Aquaticy-Server
#
# Noch einmal ausfuehren = aktualisieren. Die normale Ausgabe installiert install.sh.
set -eu

REPO="${AQUATICY_REPO:-https://github.com/Evodragon976/Aquaticy-Ai.git}"
BRANCH="${AQUATICY_BRANCH:-Aquaticy-ai}"
ZIEL="${1:-$HOME/Aquaticy-Server}"

fehlt() {
  echo "Es fehlt: $1. $2" >&2
  exit 1
}
if [ "$(uname -s)" = "Darwin" ]; then
  # 20.1.0 (Mac): Ohne die Command Line Tools ist /usr/bin/git nur ein Platzhalter, der ein
  # Fenster oeffnet und dann scheitert.
  xcode-select -p >/dev/null 2>&1 || fehlt "die Xcode Command Line Tools (für git)" \
    "Installiere sie mit: xcode-select --install"
  command -v uv >/dev/null 2>&1 || fehlt "uv" \
    "Installiere es mit: brew install uv (oder: curl -LsSf https://astral.sh/uv/install.sh | sh)"
fi
command -v git >/dev/null 2>&1 || fehlt "git" "Installiere git und starte das Skript neu."
command -v uv >/dev/null 2>&1 || fehlt "uv" \
  "Installiere es mit: curl -LsSf https://astral.sh/uv/install.sh | sh"

if [ -d "$ZIEL/.git" ]; then
  # Gross/klein egal (wie -like in PowerShell): GitHub nimmt beides an.
  herkunft="$(git -C "$ZIEL" remote get-url origin 2>/dev/null | tr '[:upper:]' '[:lower:]')"
  repo_klein="$(printf '%s' "$REPO" | tr '[:upper:]' '[:lower:]')"
  case "$herkunft" in
    *aquaticy-ai*|"$repo_klein") ;;
    *) echo "$ZIEL ist ein anderer Klon (etwa das alte Repo Aquaticy-Server)." >&2
       echo "Benenne ihn um oder wähle einen anderen Ordner:" >&2
       echo "  sh install-server.sh <Ordner>" >&2
       exit 1 ;;
  esac
  echo "Aktualisiere Aquaticy-Server in $ZIEL …"
  git -C "$ZIEL" sparse-checkout set --no-cone '/server/'
  # Ein Klon auf einem anderen Branch (etwa nach einem Klon ohne --branch) holt sonst den
  # Update-Branch in den falschen Branch -- oder bricht ab.
  git -C "$ZIEL" fetch origin "$BRANCH"
  git -C "$ZIEL" switch "$BRANCH" 2>/dev/null || git -C "$ZIEL" switch -c "$BRANCH" FETCH_HEAD
  git -C "$ZIEL" pull --ff-only origin "$BRANCH"
elif [ -e "$ZIEL" ]; then
  echo "$ZIEL gibt es schon und ist kein Git-Ordner. Wähle einen anderen Ordner:" >&2
  echo "  sh install-server.sh <Ordner>" >&2
  exit 1
else
  echo "Lade Aquaticy-Server nach $ZIEL (nur den Ordner server/) …"
  git clone --filter=blob:none --sparse --single-branch --branch "$BRANCH" "$REPO" "$ZIEL"
  git -C "$ZIEL" sparse-checkout set --no-cone '/server/'
fi

cd "$ZIEL/server"
# 20.1.0: mit den getesteten Versionen (wie das Auto-Update) -- sonst nimmt uv die neuesten.
uv tool install --force --reinstall -c constraints.txt .
# Auf dem Mac (zsh) liegt ~/.local/bin oft nicht im PATH -- dann traegt uv ihn ein.
command -v aquaticy >/dev/null 2>&1 || uv tool update-shell || true
echo "Fertig. Starte mit: aquaticy setup"
aquaticy --version || echo "Öffne ein neues Terminal, falls aquaticy noch nicht gefunden wird." \
  "Hilft das nicht, führe aus: uv tool update-shell"
