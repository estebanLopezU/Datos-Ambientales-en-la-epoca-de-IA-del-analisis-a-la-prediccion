# Publica ahora en Vercel la version y los datos de este equipo.
#
# Uso:  .\scripts\sync_db_vercel.ps1
# Para que se haga solo cada 30 minutos: publicacion_automatica.ps1

$ErrorActionPreference = "Stop"
. "$PSScriptRoot\_rutas.ps1"
Set-Location $proyecto
& $venvPy manage.py publicar --forzar
exit $LASTEXITCODE
