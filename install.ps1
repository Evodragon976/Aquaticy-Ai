# Aquaticy installieren -- die normale Ausgabe. Der Ordner server/ (Aquaticy-Server)
# wird weder geladen noch installiert (Teil-Klon mit sparse checkout).
#
#   irm https://raw.githubusercontent.com/Evodragon976/Aquaticy-Ai/Aquaticy-ai/install.ps1 `
#     | iex
#   .\install.ps1 [-Ziel <Ordner>]          # Standard: ~\Aquaticy-Ai
#
# Mit irm | iex: Fehler enden mit throw, nie mit exit (das schloesse das Fenster).
# Noch einmal ausfuehren = aktualisieren. Die andere Ausgabe installiert install-server.ps1.
param([string]$Ziel = (Join-Path $HOME "Aquaticy-Ai"))
$ErrorActionPreference = "Stop"

$Repo = if ($env:AQUATICY_REPO) { $env:AQUATICY_REPO } else {
  "https://github.com/Evodragon976/Aquaticy-Ai.git" }
$Branch = if ($env:AQUATICY_BRANCH) { $env:AQUATICY_BRANCH } else { "Aquaticy-ai" }

function Lauf {
  # Externe Programme melden Fehler nur ueber den Rueckgabewert.
  & $args[0] $args[1..($args.Count - 1)]
  if ($LASTEXITCODE -ne 0) { throw "Fehlgeschlagen: $($args -join ' ')" }
}

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
  throw "Es fehlt: git. Installiere es (winget install Git.Git) und starte neu."
}
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
  throw ("Es fehlt: uv. Installiere es mit: " +
         'powershell -c "irm https://astral.sh/uv/install.ps1 | iex"')
}

if (Test-Path (Join-Path $Ziel ".git")) {
  $herkunft = (& git -C $Ziel remote get-url origin 2>$null)
  if (-not ($herkunft -like "*Aquaticy-Ai*" -or $herkunft -eq $Repo)) {
    throw "$Ziel ist ein anderer Klon. Wähle einen anderen Ordner: -Ziel <Ordner>"
  }
  Write-Host "Aktualisiere Aquaticy in $Ziel …"
  Lauf git -C $Ziel sparse-checkout set --no-cone '/*' '!/server/'
  # Ein Klon auf einem anderen Branch holt den Update-Branch sonst in den falschen.
  Lauf git -C $Ziel fetch origin $Branch
  & git -C $Ziel switch $Branch 2>$null
  if ($LASTEXITCODE -ne 0) { Lauf git -C $Ziel switch -c $Branch FETCH_HEAD }
  Lauf git -C $Ziel pull --ff-only origin $Branch
} elseif (Test-Path $Ziel) {
  throw "$Ziel gibt es schon und ist kein Git-Ordner. Wähle: -Ziel <Ordner>"
} else {
  Write-Host "Lade Aquaticy nach $Ziel (ohne den Server-Teil) …"
  Lauf git clone --filter=blob:none --sparse --single-branch --branch $Branch $Repo $Ziel
  Lauf git -C $Ziel sparse-checkout set --no-cone '/*' '!/server/'
}

Set-Location $Ziel
# 20.1.0: mit den getesteten Versionen (wie das Auto-Update) -- sonst nimmt uv die neuesten.
Lauf uv tool install --force --reinstall -c constraints.txt .
Lauf uv tool update-shell
# 21.0.0: Bilder und Videos. Richtet Unsloth Studio ein (rund 2 GB, ohne Verwalterrechte). Geht
# das hier nicht, laeuft Aquaticy trotzdem. Ohne Unsloth: $env:AQUATICY_UNSLOTH = "0"
$programm = Get-Command aquaticy -ErrorAction SilentlyContinue
$programm = if ($programm) { $programm.Source } else {
  Join-Path (& uv tool dir --bin) "aquaticy.exe" }
try { & $programm install-unsloth --auto } catch {
  Write-Host "Bilder und Videos richtet Aquaticy beim ersten Start ein." }
Write-Host "Fertig. Öffne eine neue PowerShell und starte mit: aquaticy setup"
