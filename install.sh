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
# 20.1.0: mit den getesteten Versionen (wie das Auto-Update) -- sonst nimmt uv die neuesten.
uv tool install --force --reinstall -c constraints.txt .
# Auf dem Mac (zsh) liegt ~/.local/bin oft nicht im PATH -- dann traegt uv ihn ein.
command -v aquaticy >/dev/null 2>&1 || uv tool update-shell || true
# 21.0.0: Bilder und Videos. Richtet Unsloth Studio ein (rund 2 GB, ohne Verwalterrechte). Geht
# das hier nicht, laeuft Aquaticy trotzdem. Ohne Unsloth: AQUATICY_UNSLOTH=0 sh install.sh
programm="$(command -v aquaticy || echo "$(uv tool dir --bin 2>/dev/null)/aquaticy")"
"$programm" install-unsloth --auto </dev/null || true
echo "Fertig. Starte mit: aquaticy setup"
aquaticy --version || echo "Öffne ein neues Terminal, falls aquaticy noch nicht gefunden wird." \
  "Hilft das nicht, führe aus: uv tool update-shell"
