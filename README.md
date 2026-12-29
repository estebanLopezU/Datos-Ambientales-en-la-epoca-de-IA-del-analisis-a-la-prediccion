# Datos Ambientales en la época de IA: del análisis a la predicción

Dashboard y API para las estaciones automaticas **La Nubia (24)** y
**Palogrande-Postgrados (29)**, Universidad Nacional de Colombia, sede Manizales.

Lo que hace:

- **Endpoint de recepcion** (`POST /api/v1/estaciones/datos/`): recibe lecturas
  JSON de las estaciones, las valida (rangos fisicos, valores centinela) y las
  guarda en una base de datos local (SQLite). Idempotente por
  `(estacion, timestamp)`: reenviar no duplica.
- **Dashboard web** (`/`): tarjetas de valor actual, brujula de viento, grafica
  de la ventana de 24 h, mapa de ubicacion de las estaciones, pronostico y
  visibilidad (Open-Meteo) e **historial estadistico** por ano/mes/dia/hora
  con exportacion CSV y datos crudos por dia.
- **API de consulta**: ultima lectura y serie agregada para las graficas.

## Requisitos

- Python 3.12. El entorno virtual vive en `%USERPROFILE%\entornos_venv\est_campus`
  (fuera de OneDrive a proposito) y los scripts lo crean solos la primera vez.
  Para usar otra carpeta: `$env:ESTCAMPUS_VENV`.
- Windows PowerShell.

## Puesta en marcha

```powershell
. .\scripts\10_activar_entorno.ps1
python manage.py migrate
python manage.py runserver 0.0.0.0:5000
```

> Puerto unico `5000` en `0.0.0.0` (la consola Ambient solo reporta ahi).
> No usar `8000` ni `127.0.0.1`: dejan zombies y la consola no llega.
> Arranque rapido: `.\scripts\05_arrancar_servidor.ps1` (crea el entorno si falta,
> mata zombies y arranca). Las rutas se detectan solas en cada PC.

Abrir http://127.0.0.1:5000/ en el navegador. La base ya viene con todo el
historico cargado; si se quiere recargar (o cargar solo un tramo):

```powershell
python manage.py cargar_historicos                 # todo (minutos)
python manage.py cargar_historicos --desde 2026-09-01   # tramo reciente
```

El comando es idempotente: se puede repetir sin duplicar.

### Base de datos fuera de OneDrive (opcional pero recomendado)

`db.sqlite3` vive junto al proyecto por defecto, pero OneDrive y SQLite se
pelean (sincroniza el archivo mientras Django escribe: riesgo de
`database is locked` o corrupción). Para moverla:

```powershell
# Cierra el servidor y mueve la base a la carpeta que se detecta sola:
New-Item -ItemType Directory -Force "$env:USERPROFILE\Datos\est_campus" | Out-Null
Move-Item db.sqlite3 "$env:USERPROFILE\Datos\est_campus\db.sqlite3"
```

Orden de busqueda (`est_campus/rutas.py`): variable `ESTCAMPUS_DB_PATH`,
`db.sqlite3` junto al proyecto y `%USERPROFILE%\Datos\est_campus\db.sqlite3`.
`db.sqlite3`, `db_vercel.sqlite3`, `logs/` y `tmp/` están en `.gitignore`.

### Respaldo del historico completo (GitHub Releases)

El historial 2002-2026 (4.800.936 lecturas, ~1 GB) y los datos crudos
**no van al repo** porque GitHub rechaza archivos >100 MB
(`db.sqlite3` pesa 1 GB; los CSV pesan 142 y 166 MB), pero estan publicados
comprimidos como assets del Release `respaldo-db-2002-2026`:

- `db_historico_2002_2026.zip` (~250 MB): la base completa con MANIFIESTO.txt y sha256.
- `datos_crudos_2002_2026.zip` (~270 MB): `Est_Datos/` (2 CSV) + `Excel_Organizado/` (2 xlsx + README).

**Restaurar en cualquier PC (proyecto completo):**

```powershell
# 1. Clonar el codigo:
git clone https://github.com/estebanLopezU/Datos-Ambientales-en-la-epoca-de-IA-del-analisis-a-la-prediccion.git
cd Datos-Ambientales-en-la-epoca-de-IA-del-analisis-a-la-prediccion
# 2. Descargar los dos zips del Release a la raiz y descomprimir:
#    https://github.com/estebanLopezU/Datos-Ambientales-en-la-epoca-de-IA-del-analisis-a-la-prediccion/releases/tag/respaldo-db-2002-2026
Expand-Archive db_historico_2002_2026.zip -DestinationPath .
Expand-Archive datos_crudos_2002_2026.zip -DestinationPath .
# 3. Arrancar (verificar sha256 contra el MANIFIESTO.txt si se desea):
python manage.py migrate
python manage.py runserver 0.0.0.0:5000
```

Para actualizar el respaldo cuando la base crece:
`python scripts/subir_respaldo_release.py <zip> <tag>`.

### Estado actual de la base local

`db.sqlite3` contiene el **historial completo** de ambas estaciones
(4.800.409 lecturas, ~1,1 GB): La Nubia desde **2004-01-01** y Palogrande
desde **2002-01-01**, ambas hasta **2026-10-07**. El comando es idempotente:
se puede repetir sin duplicar (la restriccion unica estacion+timestamp y
`ignore_conflicts` deciden que insertar).

## Pruebas y verificaciones

```powershell
python manage.py test estaciones            # pruebas (endpoint, dashboard y Ambient)
python scripts\16_revisar_frontend.py       # sintaxis JS + estaticos + plantilla
python scripts\17_probar_servidor.py        # servidor en vivo de punta a punta
```
### Base de datos (local y Vercel)

El proyecto usa **dos bases de datos SQLite**, una local y otra optimizada para Vercel. Ninguna sube al repo: GitHub rechaza archivos >100 MB y SQLite no es un buen candidato para almacenamiento en la nube.

#### 1. Base local: `db.sqlite3`

- Ubicación: raíz del proyecto.
- Contenido: historial completo de ambas estaciones (2002-2026, ~4.8M lecturas, ~1.1 GB).
- Uso: desarrollo, pruebas, dashboard local.
- Comandos:
  ```powershell
  python manage.py migrate                  # crear/esquema
  python manage.py cargar_historicos        # cargar datos (idempotente)
  python manage.py runserver 0.0.0.0:5000   # servidor
  ```

#### 2. Base para Vercel: `db_vercel.sqlite3`

- Ubicación: raíz del proyecto (se genera en el deploy).
- Contenido: copia optimizada para Vercel:
  - Últimos 90 días con datos de cada estación: resolución total (crudos).
  - 2002 → 90 días: 1 lectura por hora y estación (~420k filas, lineal).
  - Otras tablas (`estaciones`, `consolas`, `auth`, etc.): completas.
- Tamaño: < 450 MB (limite del bundle de Vercel).
- Generación:
  ```powershell
  python scripts/crear_db_vercel.py 90   # 90 días crudos
  python scripts/crear_db_vercel.py 30   # 30 días (si excede los 450 MB)
  ```
- Uso en Vercel: `settings.py` apunta a `db_vercel.sqlite3` cuando `VERCEL=1`.

#### 3. Flujo de sincronización con Vercel

```
[Sistema local] → POST /api/v1/estaciones/datos/ → db.sqlite3
                     ↓
              [Task Scheduler / script]
                     ↓
              python scripts/crear_db_vercel.py 90   (regenera db_vercel.sqlite3)
                     ↓
              vercel deploy --prod --yes               (subió a Vercel)
```

- `scripts/sync_db_vercel.ps1`: comando completo (regenera DB + deploy en Vercel).
- Ejecutar periódicamente (task scheduler cada 30 min) para que el panel público muestre LUNA en línea.

#### 4. Archivos ignorados en `.gitignore`

| Archivo | Por qué |
|---|---|
| `db.sqlite3` | Base local completa (~1 GB, no sube a GitHub) |
| `db_vercel.sqlite3` | Base para Vercel (se genera en el deploy) |
| `.secret_key`, `.env*` | Secretos / credenciales |
| `staticfiles/` | Archivos estáticos (se generan con `collectstatic`) |
| `Est_Datos/`, `Excel_Organizado/` | Datos crudos (142 + 166 MB, en el Release) |
| `.vercel/` | Config local de Vercel (no compartir) |
| `tmp/*.zip`, `tmp/*.log` | Backup y logs |

#### 5. Respaldo del historico completo (GitHub Releases)

El historial 2002-2026 (4.800.936 lecturas, ~1 GB) se publica comprimido como assets del Release `respaldo-db-2002-2026`:

- `db_historico_2002_2026.zip` (~250 MB): la base completa con MANIFIESTO.txt y sha256.
- `datos_crudos_2002_2026.zip` (~270 MB): `Est_Datos/` (2 CSV) + `Excel_Organizado/` (2 xlsx + README).

**Restaurar en cualquier PC (proyecto completo):**
```powershell
# 1. Clonar el codigo:
git clone https://github.com/estebanLopezU/Datos-Ambientales-en-la-epoca-de-IA-del-analisis-a-la-prediccion.git
cd Datos-Ambientales-en-la-epoca-de-IA-del-analisis-a-la-prediccion
# 2. Descargar los dos zips del Release a la raiz y descomprimir:
#    https://github.com/estebanLopezU/Datos-Ambientales-en-la-epoca-de-IA-del-analisis-a-la-prediccion/releases/tag/respaldo-db-2002-2026
Expand-Archive db_historico_2002_2026.zip -DestinationPath .
Expand-Archive datos_crudos_2002_2026.zip -DestinationPath .
# 3. Arrancar (verificar sha256 contra el MANIFIESTO.txt si se desea):
python manage.py migrate
python manage.py runserver 0.0.0.0:5000
```

Para actualizar el respaldo cuando la base crece:
`python scripts/subir_respaldo_release.py <zip> <tag>`.


## Endpoint de recepcion

`POST /api/v1/estaciones/datos/` con un objeto o una lista:

```json
{
  "estacion": 24,
  "timestamp": "2026-10-07 22:30:00",
  "temperatura": 18.4,
  "humedad_relativa": 88,
  "precipitacion": 0.0,
  "presion_barometrica": 600.5,
  "velocidad_viento": 1.2,
  "direccion_viento": 110,
  "radiacion_solar": 0.0,
  "evapotranspiracion": 0.0
}
```

`GET` al mismo URL devuelve la documentacion. Respuestas: `201` creado,
`207` procesado con advertencias (valores fuera de rango descartados),
`400` peticion invalida, `401` sin token (solo si `INGEST_TOKEN` esta definido).

Con token (opcional, para el demo en red local):

```powershell
$env:INGEST_TOKEN = "clave-secreta"
```

y la estacion envia la cabecera `Authorization: Bearer clave-secreta`.

API de consulta:

- `GET /api/v1/estaciones/ultima/` - ultima lectura de cada estacion.
- `GET /api/v1/estaciones/serie/?estacion=24` - serie de 24 h hasta ahora.
- `GET /api/v1/estaciones/serie/?estacion=24&modo=reciente` - 24 h anteriores
  a la ultima lectura guardada (para historicos sin datos en vivo).
- `GET /api/v1/estaciones/serie/?estacion=24&modo=reciente&dias=7&comparar=29` -
  rango de 1, 7 o 30 dias y, opcional, la otra estacion en la misma ventana.
- `GET /api/v1/estaciones/contexto/?estacion=24` - ultimos 30 dias con datos
  frente a las mismas fechas de otros anios (solo anios con 80 % de datos).
- `GET /api/v1/estaciones/pronostico/?estacion=24` - pronostico y visibilidad
  del modelo Open-Meteo para las coordenadas de la estacion (cache 10 min).
- `GET /api/v1/estaciones/historial/?estacion=24` - estadisticas por ano;
  `&anio=2026` por mes, `&anio=2026&mes=9` por dia,
  `&anio=2026&mes=9&dia=15` por hora y `&crudos=1` las lecturas de 5 min
  de ese dia (drill-down en cascada; el panel lo explora con selectores).

## Estructura

```text
est_campus/            configuracion Django (hora America/Bogota, SQLite local)
estaciones/
  models.py            Estacion + Lectura (restriccion unica estacion+timestamp)
  api/endpoints.py     endpoint POST con validacion de rangos y centinelas
  views.py             dashboard + API de consulta (serie agregada en Python)
  pronostico.py        cliente Open-Meteo: pronostico y visibilidad (cache 10 min)
  management/commands/cargar_historicos.py   carga los CSV de Est_Datos
  templates/dashboard.html
  static/css/dashboard.css  static/js/dashboard.js (canvas puro + Leaflet)
Est_Datos/             CSV originales (cada 5 min)
Excel_Organizado/      libros por anio + README de calidad de datos
scripts/               utilidades numeradas (explorar, validar, probar)
```

## Panel Ambient (estacion 99, aislada)

Consola estilo Ambient Weather en `GET /ambient/` (no mezcla con 24/29):

- Receptor Wunderground: `GET /weatherstation/updateweatherstation.php`
  (responde `success`, idempotente por estacion+timestamp).
- Cada consola tiene su propia estacion: LUNA la 99 y las siguientes de la 100
  en adelante (maximo 20). El receptor no pide clave: usarlo solo en red local.
- Traduce imperial a metrico y acepta los nombres de campos de Ambient y los de
  Wunderground (`indoortempf`, `absbaromin`, `rainin`, `dateutc=now`...).
- Guarda que mando la consola en su ultimo reporte (sin claves). Se ve en el
  panel, en "Datos tecnicos de la conexion": sirve para saber por que un sensor
  no aparece.
- Con la consola desconectada, el panel dice de cuando es la ultima lectura.
  "Ahora en Manizales" viene de Open-Meteo, no de la consola.

### Prediccion propia (1 a 6 horas)

`estaciones/ml/luna.py`: regresion lineal por hora del dia, en Python puro.
Aprende de La Nubia y Palogrande (2016-2022) y usa la ultima hora de la consola.
Sin lecturas recientes no predice. Error medio de temperatura con 2023-2026, en
una estacion distinta de la que uso para aprender:

| Plazo | Modelo | Repetir el ultimo dato |
|---|---|---|
| 1 h | 0,43 °C | 0,62 °C |
| 3 h | 0,80 °C | 1,58 °C |
| 6 h | 1,03 °C | 2,74 °C |

Falta comprobarlo con LUNA, que solo tiene unas horas de datos. Para volver a
entrenarlo y medirlo (~25 s): `python manage.py entrenar_luna`.

Configurar la consola (Custom Server):

- IP `192.168.137.1`, puerto `5000`,
  path `/weatherstation/updateweatherstation.php`, protocolo Wunderground.
- En `est_campus/settings.py` esa IP ya esta en `ALLOWED_HOSTS`;
  para otra red usar `$env:ALLOWED_HOSTS = "192.168.1.20"`.

Probar el receptor:

```powershell
Invoke-WebRequest "http://127.0.0.1:5000/weatherstation/updateweatherstation.php?ID=PRUEBA&PASSWORD=x&dateutc=now&tempf=77&humidity=50&action=updateraw"
```

(Crea una consola `PRUEBA` y guarda una lectura: borrarla despues en `/admin/`.)

Pruebas del modulo: `python manage.py test estaciones.tests_ambient`.

## Notas importantes

- Las estaciones emiten cada **5 minutos** (medido en los datos reales).
  El demo a **16 segundos** es un escenario acelerado: la base local lo aguanta
  (ver `scripts/12_prueba_carga_bd.py`), solo cambia el volumen.
- SQLite basta: con las **4,8 M** de lecturas la base ocupa ~1,1 GB y las
  consultas del dashboard tardan milisegundos. El historial por anio, mes y
  dia sale de una tabla de resumenes diarios (`estaciones/resumen.py`) que se
  pone al dia sola cuando llegan lecturas. La primera vez tarda unos 20 s; se
  puede adelantar con `python manage.py actualizar_resumenes`. Si se editan o
  borran lecturas a mano, usar `--rehacer`.
- La lluvia de La Nubia del 1-oct al 31-dic de 2005 trae valores no creibles
  en el CSV original (~103.000 mm en tres meses). No se borra, pero queda
  fuera de los totales y el panel lo avisa (ver `estaciones/calidad.py`).
- Hay datos que la red no suministro (por ejemplo, la humedad de La Nubia en
  2004 y 2005): se muestran como `--` con un aviso y nunca se rellenan.
- Las coordenadas del mapa son **aproximadas**: verificar contra la ficha
  tecnica antes de publicarlas.
- Las estaciones **no miden** visibilidad ni emiten pronostico: esas tarjetas
  se llenan con el modelo **Open-Meteo** (`/api/v1/estaciones/pronostico/`) y
  se etiquetan como "(Open-Meteo)". El indice UV tampoco se mide: se estima
  de la radiacion solar y se etiqueta como estimado.
- Unidades inferidas de la nomenclatura de la red (ver `Excel_Organizado/README.md`):
  confirmar con la ficha tecnica.

### Agregar, editar y eliminar consolas

En `/ambient/`, desde el navegador del PC del servidor. Otros equipos de la red
y las paginas de internet solo pueden mirar.

- **Agregar:** identificador (el mismo ID que se pone en la consola), nombre, IP
  y su configuracion. La estacion se crea sola (100 en adelante).
- **Configuracion propia de cada consola:** minutos para darla por desconectada,
  lugar y coordenadas del pronostico, y si usa el modelo propio o solo
  Open-Meteo. El modelo propio solo se admite a menos de 25 km de Manizales.
- **Probar conexion:** dice si responde en la red, si envia datos y que hay que
  poner en su *Custom Server*.
- **Eliminar:** la quita conservando sus lecturas (vuelve al agregarla con el
  mismo ID) o borra todo, escribiendo el ID para confirmar.

## Compartir en vivo por internet (tunel)

```powershell
.\scripts\compartir_en_vivo.ps1     # Ctrl+C para dejar de compartir
```

Da un enlace `https://....trycloudflare.com` con la pagina de este PC en tiempo
real, incluida LUNA. Requiere `cloudflared` (`winget install Cloudflare.cloudflared`).

- Es de solo lectura: sin admin, sin recepcion de datos y sin poder escribir en
  la base (`SOLO_LECTURA` en `settings.py`, que tambien aplica en Vercel).
- LUNA sigue enviando a `192.168.137.1:5000`; ese servidor no se expone.
- Funciona mientras el PC y los dos servidores esten encendidos.
- El enlace cambia cada vez. Para uno fijo hace falta un dominio en Cloudflare.

## Panel publico en Vercel (LUNA / estacion 99)

El dashboard publico vive en `https://climaunal.vercel.app/ambient/?consola=LUNA`
y muestra los datos de la consola **LUNA** (estacion 99, Ambient experimentoUN).

### Requisitos para que LUNA aparezca EN LINEA

El badge **EN LINEA / OFFLINE** no indica si LUNA esta fisicamente conectada a la red,
sino si el servidor recibio una lectura **en los ultimos 10 minutos**
(`UMBRAL_OFFLINE_MIN = 10`).

Para que el panel publico muestre **EN LINEA**, tres cosas deben cumplirse a la vez:

1. **Servidor local encendido** en `0.0.0.0:5000`
   - Puerto unico para la consola Ambient (el receptor escucha ahi).
   - Arranque: `.\\scripts\\05_arrancar_servidor.ps1`

2. **LUNA enviando datos** al servidor local
   - Configurar la consola en Custom Server:
     - IP `192.168.137.1`, puerto `5000`,
     - path `/weatherstation/updateweatherstation.php`, protocolo Wunderground.
   - LUNA debe reportar periodicamente (cada 5-15 min recomendado).
   - Si LUNA entra en modo ahorro (low-power / quick-sleep), deja de reportar y el badge pasa a OFFLINE.

3. **Deploy actualizado en Vercel**
   - El panel publico sirve los datos de `db_vercel.sqlite3`, no de la DB local en tiempo real.
   - Para reflejar datos recientes hay que regenerar la DB y desplegar.

### Regenerar DB y desplegar (manual)

```powershell
# 1) Crear db_vercel.sqlite3 con ultimos 90 dias crudos + historia horaria
python scripts/crear_db_vercel.py 90

# 2) Desplegar a Vercel (produccion)
vercel deploy --prod --yes
```

El script conserva el rango completo **2002-2026** dentro del limite de 500 MB de Vercel:
- Ultimos 90 dias: crudos (resolucion total).
- Historia anterior (2002 -> hoy-90d): una lectura por hora y estacion (~420k filas).

Resultado verificado: `db_vercel.sqlite3` ~91.6 MB, 450.568 lecturas.

El panel consulta el estado solo (cada 15 s en vivo, cada 30 s desconectada);
no hace falta recargar.

## Automatizacion: mantener el panel publico actualizado sin intervention manual

Vercel es serverless y no recibe datos directamente de LUNA (LUNA reporta al servidor local).
Para que el panel publico refleje datos recientes de forma automatica, se puede programar
el **Task Scheduler de Windows** para que regenerue `db_vercel.sqlite3` y haga deploy
periodicamente.

### Script de sincronizacion: `scripts/sync_db_vercel.ps1`

```powershell
# -*- coding: utf-8 -*-
# Sincroniza db_vercel.sqlite3 con db.sqlite3 y despliega a Vercel
# Ejecutar periodicamente desde Task Scheduler de Windows

$ErrorActionPreference = "Stop"
$proyecto = Split-Path -Parent $PSScriptRoot
Set-Location $proyecto

Write-Host "=== Sincronizando DB para Vercel ===" -ForegroundColor Cyan
Write-Host "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')" -ForegroundColor Gray

# 1) Regenerar db_vercel.sqlite3 (ultimos 90 dias crudos + historia horaria)
Write-Host "Regenerando db_vercel.sqlite3..." -ForegroundColor Yellow
python scripts/crear_db_vercel.py 90
if ($LASTEXITCODE -ne 0) {
    Write-Host "ERROR al regenerar la DB" -ForegroundColor Red
    exit 1
}
Write-Host "DB regenerada OK" -ForegroundColor Green

# 2) Desplegar a Vercel
Write-Host "Desplegando a Vercel..." -ForegroundColor Yellow
vercel deploy --prod --yes
if ($LASTEXITCODE -ne 0) {
    Write-Host "ERROR al desplegar a Vercel" -ForegroundColor Red
    exit 1
}
Write-Host "Deploy OK" -ForegroundColor Green

Write-Host "=== Sincronización completada ===" -ForegroundColor Cyan
```

### Configurar Task Scheduler de Windows

1. Abrir **Programador de tareas** (`taskschd.msc`).
2. **Crear tarea basica**:
   - Nombre: `Sync DB Vercel - Est Campus`
   - Desactivador: Diario.
   - Accion: Iniciar un programa.
   - Programa: `powershell.exe`
   - Argumentos: `-ExecutionPolicy Bypass -File "<carpeta del proyecto>\scripts\sync_db_vercel.ps1"`
3. En **Propiedades de la tarea**:
   - Pestaña **Desactivadores** -> Editar -> **Repetir tarea cada**: 30 minutos, durante: Indefinidamente.
   - Pestaña **Condiciones** -> Desmarcar "Iniciar la tarea solo si el equipo esta conectado a la corriente" (para portatil).
   - Pestaña **Configuración** -> "Si la tarea falla, reiniciar cada: 1 minuto, Intentar: 3 veces".

### Flujo automatizado

| Cada 30 min | Qué ocurre |
|---|---|
| Servidor local | Recibe datos de LUNA en `db.sqlite3` |
| Task Scheduler | Ejecuta `sync_db_vercel.ps1` |
| Script | Regenera `db_vercel.sqlite3` con datos actualizados |
| Script | Hace `vercel deploy --prod --yes` |
| Panel publico | Muestra LUNA **EN LINEA** con los datos más recientes |

> Nota: el servidor local y LUNA deben estar activos para que haya datos que sincronizar.
> Si cualquiera falla, el panel publico mostra OFFLINE hasta que se restablezca.

---

## Endpoints del panel Ambient (Vercel)

| Endpoint | Descripcion |
|---|---|
| `GET /ambient/?consola=LUNA` | Panel detalle de LUNA (badge, graficas, valores actuales). |
| `GET /api/v1/ambient/consolas/` | Lista de consolas con `en_linea`, `hace_seg`, `ultimo_reporte`. |
| `GET /api/v1/ambient/ultima/` | Ultima lectura con `timestamp`, `hace_seg`, `motivo` y `en_vivo`. |
| `GET /api/v1/ambient/serie/` | Datos para graficas. `?dia=AAAA-MM-DD` o `?dias=1\|7\|30`. |
| `GET /api/v1/ambient/csv/` | Las lecturas originales del mismo tramo, para Excel. |
| `GET /api/v1/ambient/pronostico/` | Ahora, 12 horas y 7 dias en Manizales (Open-Meteo). |
| `GET /api/v1/ambient/prediccion/` | Prediccion propia de 1 a 6 horas. |

`ultima`, `serie`, `csv` y `prediccion` aceptan `?consola=ID`; sin el, usan LUNA.

### Respuesta ejemplo de `/api/v1/ambient/consolas/`

```json
{
  "ok": true,
  "umbral_offline_min": 10,
  "n": 1,
  "consolas": [{
    "device_id": "LUNA",
    "nombre": "LUNA",
    "en_linea": true,
    "hace_seg": 174,
    "ultimo_reporte": "2026-10-16T19:46:38.119892+00:00",
    "ip_origen": "192.168.137.245",
    "software": "AMBWeatherPro_V5.1.5",
    "temperatura": 21.5,
    "humedad_relativa": 74.0,
    "velocidad_viento": 1.5,
    "timestamp": "2026-10-16T14:46:38.117887-05:00"
  }]
}
```

`en_linea = true` si `hace_seg <= umbral_offline_min * 60` (600 s = 10 min).

## Archivos clave

| Archivo | Funcion |
|---|---|
| `estaciones/api/ambient_vistas.py` | APIs del panel Ambient (incluye `hace_seg` y `umbral_offline_min`). |
| `estaciones/templates/ambient_consola.html` | Panel de LUNA (con `static/js/luna.js` y `static/css/luna.css`). |
| `scripts/crear_db_vercel.py` | Genera la DB ligera para Vercel (rango 2002-2026, <500 MB). |
| `scripts/sync_db_vercel.ps1` | Sincroniza DB y despliega a Vercel (para Task Scheduler). |
| `scripts/05_arrancar_servidor.ps1` | Arranca el servidor local en puerto 5000. |

