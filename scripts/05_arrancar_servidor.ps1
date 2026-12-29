# Arranca el servidor UNICO en 0.0.0.0:5000 (puerto de la consola Ambient).
#
# Uso:  .\scripts\05_arrancar_servidor.ps1
# Mata zombies python en 5000/8000 antes de arrancar para no duplicar.

$ErrorActionPreference = "Stop"
. "$PSScriptRoot\_rutas.ps1"
Set-Location $proyecto

foreach ($p in @(5000, 8000)) {
    $conns = Get-NetTCPConnection -LocalPort $p -ErrorAction SilentlyContinue
    foreach ($c in $conns) {
        try {
            $proc = Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue
            if ($proc -and $proc.ProcessName -like "python*") {
                Write-Host "Matando zombie $($proc.ProcessName) PID $($proc.Id) en puerto $p" -ForegroundColor Yellow
                Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
            } else {
                Write-Host "Puerto $p ocupado por $($proc.ProcessName) PID $($proc.Id): no se toca" -ForegroundColor Red
            }
        } catch {}
    }
}

& $venvPy manage.py migrate --verbosity 0
if ($LASTEXITCODE -ne 0) { throw "No se pudo preparar la base de datos." }
# La primera vez tarda cerca de un minuto; despues, un instante.
& $venvPy manage.py actualizar_resumenes

Write-Host "Arrancando en 0.0.0.0:5000 ..." -ForegroundColor Green
& $venvPy manage.py runserver 0.0.0.0:5000
