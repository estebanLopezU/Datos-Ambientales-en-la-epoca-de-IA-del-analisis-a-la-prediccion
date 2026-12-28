# Rutas del proyecto, calculadas en cada PC. Lo cargan los demas scripts:
#     . "$PSScriptRoot\_rutas.ps1"
#
# Define $proyecto, $venv y $venvPy. Si el entorno virtual no existe en este
# PC, lo crea e instala requirements.txt.
# Para usar otra carpeta de entorno:  $env:ESTCAMPUS_VENV = "D:\mi_venv"
# La base de datos la detecta Django (ver est_campus\rutas.py).

$proyecto = Split-Path -Parent $PSScriptRoot
$venv = if ($env:ESTCAMPUS_VENV) { $env:ESTCAMPUS_VENV }
        else { Join-Path $env:USERPROFILE "entornos_venv\est_campus" }
$venvPy = Join-Path $venv "Scripts\python.exe"

if (-not (Test-Path $venvPy)) {
    Write-Host "Primera vez en este PC: creando el entorno en $venv ..." -ForegroundColor Yellow
    if (Get-Command py -ErrorAction SilentlyContinue) { & py -3.12 -m venv $venv }
    else { & python -m venv $venv }
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $venvPy)) {
        throw "No se pudo crear el entorno. Instala Python 3.12 (python.org) y repite."
    }
}

& $venvPy -c "import django, whitenoise, tzdata"
if ($LASTEXITCODE -ne 0) {
    Write-Host "Instalando dependencias..." -ForegroundColor Yellow
    & $venvPy -m pip install -r (Join-Path $proyecto "requirements.txt")
    if ($LASTEXITCODE -ne 0) { throw "Fallo la instalacion de dependencias." }
}
