# Publica en Vercel cada 30 minutos si hay datos nuevos (servidor Windows).
#
# Uso, en el servidor que recibe los datos:
#   .\scripts\publicacion_automatica.ps1               # la activa
#   .\scripts\publicacion_automatica.ps1 -Minutos 15   # otro intervalo
#   .\scripts\publicacion_automatica.ps1 -Quitar       # la desactiva
#
# Como administrador funciona aunque nadie haya iniciado sesion; sin serlo,
# solo mientras este usuario tenga la sesion abierta.
# No activarla en dos equipos: cada uno taparia los datos del otro.

param([ValidateRange(10, 1440)][int]$Minutos = 30, [switch]$Quitar)

$ErrorActionPreference = "Stop"
$tarea = "Clima UNAL - publicar en Vercel"

if ($Quitar) {
    Unregister-ScheduledTask -TaskName $tarea -Confirm:$false
    Write-Host "Publicacion automatica desactivada." -ForegroundColor Yellow
    exit 0
}

. "$PSScriptRoot\_rutas.ps1"
Set-Location $proyecto
if (-not (Get-Command vercel -ErrorAction SilentlyContinue)) {
    throw "Falta Vercel CLI. Instala Node.js y ejecuta: npm install -g vercel"
}
if (-not (Test-Path "$proyecto\.vercel\project.json")) {
    throw "Falta enlazar el proyecto. Ejecuta: vercel login ; vercel link"
}
New-Item -ItemType Directory -Force "$proyecto\logs" | Out-Null

$orden = "Set-Location '$proyecto'; & '$venvPy' manage.py publicar --cada $Minutos *>> 'logs\publicar.log'"
$codigo = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($orden))
$accion = New-ScheduledTaskAction -Execute "powershell.exe" -WorkingDirectory $proyecto `
    -Argument "-NoProfile -WindowStyle Hidden -EncodedCommand $codigo"
$reloj = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
    -RepetitionInterval (New-TimeSpan -Minutes $Minutos)
$ajustes = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 25)
$yo = [Security.Principal.WindowsIdentity]::GetCurrent()
$admin = ([Security.Principal.WindowsPrincipal]$yo).IsInRole("Administrators")
$quien = New-ScheduledTaskPrincipal -UserId $yo.Name `
    -LogonType $(if ($admin) { "S4U" } else { "Interactive" })
Register-ScheduledTask -TaskName $tarea -Action $accion -Trigger $reloj `
    -Settings $ajustes -Principal $quien -Force | Out-Null

Write-Host "Activada: revisa cada $Minutos minutos y publica si hay datos nuevos." -ForegroundColor Green
Write-Host "Registro: $proyecto\logs\publicar.log"
if (-not $admin) { Write-Host "Sin permisos de administrador: solo funciona con tu sesion abierta." -ForegroundColor Yellow }
