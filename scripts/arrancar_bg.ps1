$ErrorActionPreference = "Stop"
. "$PSScriptRoot\_rutas.ps1"
Set-Location $proyecto
New-Item -ItemType Directory -Force logs | Out-Null

& $venvPy manage.py migrate --verbosity 0
if ($LASTEXITCODE -ne 0) { throw "No se pudo preparar la base de datos." }

Write-Host "Arrancando servidor en segundo plano..." -ForegroundColor Green
$proc = Start-Process -FilePath $venvPy -ArgumentList "manage.py runserver 0.0.0.0:5000" `
    -RedirectStandardOutput "logs\servidor.log" `
    -RedirectStandardError "logs\servidor.err.log" `
    -NoNewWindow -PassThru

Write-Host "PID: $($proc.Id)" -ForegroundColor Yellow
