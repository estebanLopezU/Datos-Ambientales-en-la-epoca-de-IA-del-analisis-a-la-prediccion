# Comparte la pagina de este PC por internet, en vivo y en modo solo lectura.
#
# Uso:  .\scripts\compartir_en_vivo.ps1          (Ctrl+C para dejar de compartir)
#       .\scripts\compartir_en_vivo.ps1 -Chat    con el chat de la IA, para probar
#
# Con -Chat, quien tenga el enlace puede preguntarle a la IA sin iniciar sesion.
# Lo unico que se escribe es el chat.
#
# Abre un segundo servidor en 127.0.0.1:5001 que no recibe datos, no tiene
# admin y no puede escribir en la base, y lo publica con un tunel de
# Cloudflare. LUNA y las estaciones siguen enviando al servidor de siempre
# (05_arrancar_servidor.ps1, puerto 5000), que no queda expuesto.
# El enlace cambia cada vez que se ejecuta.

param([switch]$Chat)
$ErrorActionPreference = "Stop"
. "$PSScriptRoot\_rutas.ps1"
Set-Location $proyecto
$puerto = 5001

$tunel = (Get-Command cloudflared -ErrorAction SilentlyContinue).Source
if (-not $tunel) { $tunel = "${env:ProgramFiles(x86)}\cloudflared\cloudflared.exe" }
if (-not (Test-Path $tunel)) {
    throw "Falta cloudflared. Instalalo con: winget install Cloudflare.cloudflared"
}
if (Get-NetTCPConnection -LocalPort $puerto -State Listen -ErrorAction SilentlyContinue) {
    throw "El puerto $puerto ya esta en uso: puede que ya se este compartiendo."
}
if (-not (Get-NetTCPConnection -LocalPort 5000 -State Listen -ErrorAction SilentlyContinue)) {
    Write-Host "AVISO: el servidor del puerto 5000 esta apagado; LUNA no podra enviar datos." -ForegroundColor Yellow
}
& $venvPy -c "import importlib.util as u, sys; sys.exit(u.find_spec('waitress') is None)"
if ($LASTEXITCODE -ne 0) {
    & $venvPy -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw "Fallo la instalacion de waitress." }
}

$registro = Join-Path $env:TEMP "est_campus_tunel.log"
Remove-Item $registro -ErrorAction SilentlyContinue
$servidor = $null; $cf = $null
try {
    $env:ESTCAMPUS_TUNEL = "1"
    if ($Chat) { $env:ESTCAMPUS_CHAT = "1" }
    $servidor = Start-Process $venvPy -PassThru -NoNewWindow -ArgumentList `
        "-m", "waitress", "--listen=127.0.0.1:$puerto", "--threads=16", "est_campus.wsgi:application"
    Remove-Item Env:ESTCAMPUS_TUNEL, Env:ESTCAMPUS_CHAT -ErrorAction SilentlyContinue
    $cf = Start-Process $tunel -PassThru -WindowStyle Hidden -RedirectStandardError $registro -ArgumentList `
        "tunnel", "--no-autoupdate", "--url", "http://127.0.0.1:$puerto"

    $enlace = $null
    for ($i = 0; $i -lt 40 -and -not $enlace; $i++) {
        Start-Sleep -Seconds 1
        if ($servidor.HasExited) { throw "El servidor de solo lectura no arranco." }
        if ($cf.HasExited) { throw "El tunel no arranco. Detalle en $registro" }
        if (Test-Path $registro) {
            $m = Select-String -Path $registro -Pattern "https://[a-z0-9-]+\.trycloudflare\.com" | Select-Object -First 1
            if ($m) { $enlace = $m.Matches[0].Value }
        }
    }
    if (-not $enlace) { throw "Cloudflare no dio un enlace. Detalle en $registro" }
    Write-Host ""
    Write-Host "En vivo por internet:" -ForegroundColor Green
    Write-Host "  Dashboard: $enlace/"
    Write-Host "  Predictor: $enlace/predictor/"
    if ($Chat) { Write-Host "  Con chat de IA: comparte el enlace solo con quienes van a probar." -ForegroundColor Yellow }
    Write-Host "  LUNA:      $enlace/ambient/?consola=LUNA"
    Write-Host "El enlace puede tardar un minuto en abrir. Ctrl+C para dejar de compartir."
    while (-not $servidor.HasExited -and -not $cf.HasExited) { Start-Sleep -Seconds 2 }
    Write-Host "Se dejo de compartir." -ForegroundColor Yellow
}
finally {
    Remove-Item Env:ESTCAMPUS_TUNEL, Env:ESTCAMPUS_CHAT -ErrorAction SilentlyContinue
    foreach ($p in @($cf, $servidor)) {
        # /T: el python del entorno virtual lanza otro proceso hijo.
        if ($p -and -not $p.HasExited) { & taskkill /PID $p.Id /T /F | Out-Null }
    }
}
