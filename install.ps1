# DragonControl — créé par Leksa667 from Netari (https://github.com/Leksa667)
# Copyright (c) 2026 Leksa667 / Netari — licence MIT (voir LICENSE)
# Installation de DragonControl sur ce PC (à lancer depuis le dossier DragonControl).
#   powershell -ExecutionPolicy Bypass -File install.ps1
# Étapes : venv Python 3.15 + dépendances figées, icône, raccourci Bureau,
# commande « dc » dans le PATH utilisateur, règle pare-feu (demande admin).
# Aucun démarrage automatique n'est configuré (option dans l'appli).
#   -Admin       : DragonControl tournera en administrateur (tâche planifiée
#                  « DragonControl », sans fenêtre UAC à chaque lancement) pour pouvoir
#                  piloter aussi les fenêtres élevées. ATTENTION : les commandes à
#                  distance s'exécutent alors en administrateur.
#   -AdminOnly   : crée seulement la tâche (installation déjà faite).
#   -RemoveAdmin : revient au mode normal (supprime la tâche).
param([switch]$FirewallOnly, [switch]$NoFirewall, [switch]$Admin, [switch]$AdminOnly, [switch]$RemoveAdmin)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$venv = Join-Path $root '.venv'
$py = Join-Path $venv 'Scripts\python.exe'

function Add-FirewallRules {
    $base = & $py -c "import sys; print(sys._base_executable)"
    $basew = Join-Path (Split-Path $base) 'pythonw.exe'
    # Règles créées (toutes : entrant, port 47800, programme = pythonw.exe de base,
    # car le pythonw du venv relance l'interpréteur de base qui possède le socket) :
    #   1. TCP depuis le réseau local (LocalSubnet)         : connexions chiffrées
    #   2. UDP depuis le réseau local (LocalSubnet)         : découverte des PC
    #   3. TCP sur l'interface « Tailscale » uniquement     : seulement si Tailscale est installé
    #      (relancer « install.ps1 -FirewallOnly » après avoir installé Tailscale)
    $ts = [bool](Get-NetAdapter -ErrorAction SilentlyContinue | Where-Object { $_.InterfaceDescription -like '*Tailscale*' -or $_.Name -like 'Tailscale*' })
    $tsName = if ($ts) { (Get-NetAdapter | Where-Object { $_.InterfaceDescription -like '*Tailscale*' -or $_.Name -like 'Tailscale*' } | Select-Object -First 1).Name } else { '' }
    $script = @"
Get-NetFirewallRule -DisplayName 'DragonControl*' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName 'DragonControl (TCP, reseau local)' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 47800 -RemoteAddress LocalSubnet -Program '$basew' -Profile Any | Out-Null
New-NetFirewallRule -DisplayName 'DragonControl (UDP decouverte, reseau local)' -Direction Inbound -Action Allow -Protocol UDP -LocalPort 47800 -RemoteAddress LocalSubnet -Program '$basew' -Profile Any | Out-Null
if ('$tsName') { New-NetFirewallRule -DisplayName 'DragonControl (TCP, Tailscale)' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 47800 -InterfaceAlias '$tsName' -Program '$basew' -Profile Any | Out-Null }
"@
    Write-Host "Pare-feu : TCP+UDP 47800 entrant depuis le réseau local$(if ($ts) { ' + TCP sur l''interface Tailscale' }), programme $basew"
    $enc = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($script))
    $p = Start-Process powershell -Verb RunAs -Wait -PassThru -ArgumentList "-NoProfile -EncodedCommand $enc"
    if ($p.ExitCode -ne 0) { throw "La règle pare-feu n'a pas pu être créée (code $($p.ExitCode))." }
    Write-Host "Règle pare-feu créée." -ForegroundColor Green
}

function Set-AdminTask([bool]$on) {
    # Tâche « DragonControl » : RunLevel Highest, session interactive de l'utilisateur,
    # aucun déclencheur (lancée par DragonControl.pyw depuis le raccourci ou le
    # démarrage de Windows), durée illimitée, priorité normale (4) pour la capture.
    $pyw = Join-Path $venv 'Scripts\pythonw.exe'
    $app = Join-Path $root 'DragonControl.pyw'
    $user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    if ($on) {
        $script = @"
`$a = New-ScheduledTaskAction -Execute '$pyw' -Argument '"$app" --hidden --from-task' -WorkingDirectory '$root'
`$p = New-ScheduledTaskPrincipal -UserId '$user' -LogonType Interactive -RunLevel Highest
`$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -Priority 4
Register-ScheduledTask -TaskName 'DragonControl' -Action `$a -Principal `$p -Settings `$s -Description 'Lance DragonControl en administrateur (pilotage des fenetres elevees).' -Force | Out-Null
"@
        Write-Host "Mode administrateur : création de la tâche planifiée « DragonControl » pour $user."
    } else {
        $script = "Unregister-ScheduledTask -TaskName 'DragonControl' -Confirm:`$false -ErrorAction SilentlyContinue"
        Write-Host "Retour au mode normal : suppression de la tâche « DragonControl »."
    }
    $enc = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($script))
    $proc = Start-Process powershell -Verb RunAs -Wait -PassThru -ArgumentList "-NoProfile -EncodedCommand $enc"
    if ($proc.ExitCode -ne 0) { throw "Échec (code $($proc.ExitCode))." }
    Write-Host "Fait. Quitte DragonControl (icône près de l'horloge > Quitter), puis relance-le depuis le Bureau." -ForegroundColor Green
}

if ($FirewallOnly) { Add-FirewallRules; exit }
if ($AdminOnly) { Set-AdminTask $true; exit }
if ($RemoveAdmin) { Set-AdminTask $false; exit }

Write-Host "== DragonControl : installation ==" -ForegroundColor DarkYellow
if (-not (Test-Path $py)) {
    $launcher = Get-Command py -ErrorAction SilentlyContinue
    if ($launcher) { & py -3.15 -m venv $venv } else { & python -m venv $venv }
}
& $py -m pip install --disable-pip-version-check -q -r (Join-Path $root 'requirements.txt')
& $py -c "import sys; sys.path.insert(0, r'$root'); from dragoncontrol.gui import ensure_icons; ensure_icons()"

# Raccourci Bureau
$pyw = Join-Path $venv 'Scripts\pythonw.exe'
$desktop = [Environment]::GetFolderPath('Desktop')
$ws = New-Object -ComObject WScript.Shell
$lnk = $ws.CreateShortcut((Join-Path $desktop 'DragonControl.lnk'))
$lnk.TargetPath = $pyw
$lnk.Arguments = '"' + (Join-Path $root 'DragonControl.pyw') + '"'
$lnk.WorkingDirectory = $root
$lnk.IconLocation = (Join-Path $root 'assets\dragon.ico')
$lnk.Description = 'DragonControl — par Leksa667 from Netari'
$lnk.Save()
Write-Host "Raccourci créé sur le Bureau." -ForegroundColor Green

# Commande « dc » (pilotage en ligne de commande)
$cmd = Join-Path $root 'dc.cmd'
Set-Content -Path $cmd -Encoding ASCII -Value "@`"$py`" `"$root\dc.py`" %*"
$userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
if (($userPath -split ';') -notcontains $root) {
    [Environment]::SetEnvironmentVariable('Path', ($userPath.TrimEnd(';') + ';' + $root), 'User')
    Write-Host "Commande « dc » ajoutée au PATH (nouveaux terminaux)." -ForegroundColor Green
}

if (-not $NoFirewall) { Add-FirewallRules }
if ($Admin) { Set-AdminTask $true }
Write-Host "Terminé. Double-clique « DragonControl » sur le Bureau." -ForegroundColor DarkYellow
