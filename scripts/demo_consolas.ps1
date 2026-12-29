# Abre el sistema con 4 consolas FICTICIAS para ensayar el Predictor IA.
#
# Uso:  .\scripts\demo_consolas.ps1
#
# Trabaja en una copia aparte (carpeta temporal): la base real no se toca.
# Para terminar: Ctrl+C.
$ErrorActionPreference = "Stop"
. "$PSScriptRoot\_rutas.ps1"
Set-Location $proyecto

$copia = Join-Path $proyecto "db_vercel.sqlite3"
$prueba = Join-Path $env:TEMP "est_campus_prueba.sqlite3"
if (-not (Test-Path $copia)) {
    & $venvPy scripts\crear_db_vercel.py 90
    if ($LASTEXITCODE -ne 0) { exit 1 }
}
Copy-Item $copia $prueba -Force
$env:ESTCAMPUS_DB_PATH = $prueba
$env:PYTHONIOENCODING = "utf-8"
& $venvPy manage.py migrate --verbosity 0
if ($LASTEXITCODE -ne 0) { exit 1 }
& $venvPy manage.py consolas_prueba
if ($LASTEXITCODE -ne 0) { exit 1 }
Write-Host ""
Write-Host "Abre http://127.0.0.1:5002/predictor/?tipo=consolas" -ForegroundColor Green
& $venvPy manage.py runserver 127.0.0.1:5002
