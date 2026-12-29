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
              [tarea programada / sync_db_vercel.ps1]
                     ↓
              python manage.py publicar   (si hay algo nuevo:
                     ↓                     copia de la base + vercel deploy)
              climaunal.vercel.app
```

- `scripts/sync_db_vercel.ps1`: publica ahora mismo.
- `python manage.py publicar --revisar`: dice si hay algo nuevo por publicar.

Para que se haga solo: [Instalar en el servidor de la universidad](#instalar-en-el-servidor-de-la-universidad).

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

## Comparar periodos (`/comparar/`)

Pone lado a lado hasta 6 periodos de La Nubia y Palogrande: una hora exacta,
dias, semanas, meses, anios o fechas libres, con todo el dia o solo unas horas.

- Grafica superpuesta y tabla con promedio o total, extremos con su fecha,
  diferencia con el primero y porcentaje de horas con datos.
- **En que se parecen:** que quedo casi igual y que muy distinto. Se mide contra
  lo que suelen variar los periodos de ese tipo: menos de 0,5 desviaciones
  tipicas es casi igual; mas de 1,5, muy distinto.
- **Buscar parecidos:** revisa toda la historia y ordena los mas cercanos en
  temperatura (promedio, minima y maxima), humedad, viento, radiacion y lluvia.
  Solo entran los que tienen al menos 80 % de las horas con datos.
- Excel con el comparativo, las graficas, los datos y los parecidos; CSV y enlace
  que guarda la comparacion.

El historial y las consolas tambien se descargan en Excel con graficas
(`estaciones/excel.py`). El archivo no cambia solo: con datos nuevos se descarga
otra vez. La pagina si se actualiza sola, tambien al empezar un anio nuevo.

Usa la tabla `ResumenHora`, que se actualiza sola. La primera vez se llena con
`python manage.py actualizar_resumenes` (~25 s; lo hace el script de arranque).

## Predictor IA (`/predictor/`)

Los numeros se ven en todas partes. El chat con la IA, solo en este PC o por el
enlace que se comparte para probar (ver abajo); en la pagina publica no aparece.

- **Anios:** que esperar mes a mes de este anio y los dos siguientes.
- **Comparativas:** una estacion frente a la otra, o un anio futuro frente a uno
  ya medido, con la probabilidad de que una quede por encima.
- **Consolas:** proximas 72 horas de hasta 4 consolas, alertas, y una frente a
  otra (avisa si una parece descalibrada).

**Los numeros los calcula el sistema** (`estaciones/predictor.py`): prueba varios
metodos contra lo que de verdad paso, usa el que menos se equivoco y muestra su
error. La lluvia mes a mes es lo mas dificil: apenas mejora el promedio de
siempre. **La IA solo responde sobre esos numeros** (`estaciones/ia.py`); sin clave
o sin cupo, las predicciones siguen funcionando.

**Chat con la IA:** se le pregunta con palabras propias ("¿que mes llovera mas?",
"¿y en 2017?"). Recuerda la conversacion, responde sobre la prediccion en pantalla
y sobre el historial, y todo queda en **Historial** para volver a abrirlo o
borrarlo (se conservan las ultimas 200 conversaciones, solo en este PC).

**La clave** de OpenRouter se pone con `python manage.py clave_ia`. Queda en
`.env.openrouter`, que ni git ni Vercel suben. Se usan modelos gratuitos (unas 50
preguntas al dia). Los rapidos contestan en 1 o 2 segundos pero suelen estar llenos;
entonces empieza a pensar uno mas lento (20 a 60 segundos) mientras se insiste con
los rapidos, y contesta el primero que pueda. **Nunca se usan modelos de pago.** Para
probar primero otros gratuitos, agrega a ese archivo
`OPENROUTER_MODELOS=modelo1:free,modelo2:free`.

**NVIDIA (la primera en contestar en este PC):** en una prueba de 50 preguntas, 8 a la
vez, contesto las 50 en unos 2 segundos cada una (29-dic-2026). OpenRouter queda de
respaldo si falla o tarda. Se apaga con la casilla del chat. Los
[terminos de su clave gratuita](https://assets.ngc.nvidia.com/products/api-catalog/legal/NVIDIA%20API%20Trial%20Terms%20of%20Service.pdf)
le permiten usar lo enviado para mejorar sus modelos (3.3) y son solo para pruebas, no
para un servicio definitivo (1.2) ni para ofrecerla a otros (4.2): por eso no se usa
con los visitantes del servidor ni del enlace compartido. La clave se pone con
`python manage.py clave_ia --nvidia`; sin ella la casilla no aparece.

**Proteccion de datos** (`estaciones/privacidad.py`). Las preguntas y respuestas se
guardan solo en la base de este equipo. Para contestar, la IA tiene que recibir algo,
pero antes de salir:

- los nombres de estaciones y consolas se cambian por "Estacion A" o "Consola 1", y
  se vuelven a poner aqui al llegar la respuesta;
- de la pregunta se quitan nombres de personas, correos, telefonos, documentos,
  direcciones, claves, IP, enlaces y lugares, y el chat avisa que se oculto;
- solo van los promedios y predicciones que hacen falta, nunca lecturas crudas;
- un control final revisa todo el texto y, si quedara algo privado, no envia nada;
- a OpenRouter se le exige ademas un proveedor que no guarde ni use lo enviado.

Cada respuesta muestra el texto exacto que salio. Limite: un nombre poco comun, en
minuscula y sin nada que lo anuncie ("dile a yurleidy") no se distingue de otra
palabra.

**Para que varias personas prueben el chat**, sin iniciar sesion:
`.\scripts\compartir_en_vivo.ps1 -Chat`. Da un enlace que sirve mientras el PC este
encendido. Cada navegador ve solo sus conversaciones, que se guardan en este PC. No
hay tope por persona; el unico es el de OpenRouter (unas 50 al dia). Sin NVIDIA y sin poder escribir nada mas
en la base. Quien tenga el enlace entra: se comparte solo con quienes van a probar.
Aparte, para las consolas se pide el pronostico a Open-Meteo con las coordenadas
redondeadas (~1 km), como ya hacia el resto del sistema.

**Ensayar con consolas ficticias**, sin tocar la base real:

```powershell
.\scripts\demo_consolas.ps1     # abre http://127.0.0.1:5002/predictor/
```

Repite dias reales de La Nubia y Palogrande corridos hasta hoy (una con 3 °C de
mas y otra recien instalada) y dice cuanto se equivoco la prediccion.

## Compartir en vivo por internet (tunel)

```powershell
.\scripts\compartir_en_vivo.ps1          # Ctrl+C para dejar de compartir
.\scripts\compartir_en_vivo.ps1 -Chat    # ademas, con el chat del Predictor
```

Da un enlace `https://....trycloudflare.com` con la pagina de este PC en tiempo
real, incluida LUNA. Requiere `cloudflared` (`winget install Cloudflare.cloudflared`).

- Es de solo lectura: sin admin, sin recepcion de datos y sin poder escribir en
  la base (`SOLO_LECTURA` en `settings.py`, que tambien aplica en Vercel).
- LUNA sigue enviando a `192.168.137.1:5000`; ese servidor no se expone.
- Funciona mientras el PC y los dos servidores esten encendidos.
- El enlace cambia cada vez. Para uno fijo hace falta un dominio en Cloudflare.

## Panel publico en Vercel

`https://climaunal.vercel.app/` es una **copia**: Vercel no recibe datos de las
consolas, muestra los que habia al publicar. Arriba dice cuando se publico.

- Publicar ahora: `.\scripts\sync_db_vercel.ps1` (o `python manage.py publicar --forzar`).
- Ver si hay algo nuevo: `python manage.py publicar --revisar`.
- La copia pesa ~96 MB (limite de Vercel: 500 MB) y conserva 2002-2026: los
  ultimos 90 dias con datos de cada estacion completos y, antes, una lectura por
  hora.

| Estado de una consola | Que significa |
|---|---|
| En vivo | Envio datos dentro de su limite (10 min, se cambia en **Editar**) |
| Enviando datos | En la copia publica: los enviaba cuando se publico |
| Encendida, sin enviar datos | Responde en la red, pero no llegan lecturas |
| Desconectada / Esperando datos | Dejo de enviar / nunca ha enviado |

## Instalar en el servidor de la universidad

El PC de desarrollo solo sirve para programar. El servidor recibe los datos de
las consolas y publica en Vercel cada 30 minutos.

**1. Proyecto y base de datos.** Clonar el repositorio y restaurar la base como en
[Respaldo del historico completo](#respaldo-del-historico-completo-github-releases).

**2. Receptor de datos (puerto 5000).** En `ALLOWED_HOSTS` va la direccion del
servidor; esa misma direccion se pone en el *Custom Server* de cada consola.

```powershell
# Windows
$env:ALLOWED_HOSTS = "IP_DEL_SERVIDOR"; .\scripts\05_arrancar_servidor.ps1
```
```bash
# Linux
python3.12 -m venv ~/venv && ~/venv/bin/pip install -r requirements.txt
~/venv/bin/python manage.py migrate
~/venv/bin/python manage.py actualizar_resumenes
ALLOWED_HOSTS=IP_DEL_SERVIDOR ~/venv/bin/python manage.py runserver 0.0.0.0:5000
```

> Este puerto recibe datos sin clave y corre en modo desarrollo: debe quedar
> solo en la red interna, nunca abierto a internet.

Las consolas se agregan y editan desde el propio servidor. Sin pantalla, desde
otro PC: `ssh -L 5000:127.0.0.1:5000 usuario@servidor` y abrir
`http://127.0.0.1:5000/ambient/`.

**3. Publicacion automatica cada 30 minutos.** Una sola vez, con Node.js instalado:

```bash
npm install -g vercel
vercel login
vercel link        # elegir el proyecto climaunal
```
```powershell
.\scripts\publicacion_automatica.ps1       # Windows, como administrador
```
```bash
PYTHON=~/venv/bin/python bash scripts/publicacion_automatica.sh    # Linux
```

- Cada 30 minutos revisa y publica **solo si** hay lecturas, consolas o codigo
  nuevos. La pagina publica lo indica.
- Otro intervalo: `-Minutos 15` en Windows, `15` en Linux (10, 15, 20, 30 o 60).
- Quitarla: `-Quitar` en Windows, `quitar` en Linux.
- Registro: `logs/publicar.log`. Si falla, reintenta en la siguiente revision.
- Se detiene si hay cambios de codigo sin commit.
- Si el servidor no tiene navegador para `vercel login`, sirve la variable de
  entorno `VERCEL_TOKEN`. No guardarla en el repositorio.

> Activarla en **un solo equipo** y no publicar desde otro: cada publicacion
> reemplaza la anterior y taparia los datos del servidor.

**4. Opcional: verlo en vivo en el propio servidor.** Si la universidad le da una
direccion publica, Vercel sobra. Se publica este segundo proceso, de solo lectura
(sin admin, sin recepcion de datos y sin escribir en la base), y no el puerto 5000:

```bash
ESTCAMPUS_TUNEL=1 ESTCAMPUS_CHAT=1 ALLOWED_HOSTS=clima.ejemplo.edu.co \
  ~/venv/bin/python -m waitress --listen=127.0.0.1:5001 --threads=16 est_campus.wsgi:application
```

Con `ESTCAMPUS_CHAT=1` todos los que abran la pagina usan el chat del Predictor, sin
cuentas ni contrasenas; cada navegador ve solo sus conversaciones. Sin esa variable,
la pagina sale igual pero sin chat. La clave de la IA se guarda una vez en el
servidor con `python manage.py clave_ia`. Las ~50 preguntas gratis al dia de
OpenRouter son **entre todos**: con mucho uso se acaban y vuelven al dia siguiente
(las predicciones no gastan ninguna).

Delante va el servidor web de la universidad (nginx, Apache o IIS) con HTTPS
(el chat lo necesita) y pasando el nombre original: `proxy_set_header Host $host;`.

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
| `scripts/sync_db_vercel.ps1` | Publica ahora en Vercel. |
| `scripts/publicacion_automatica.ps1` / `.sh` | Activa la publicacion cada 30 minutos (Windows / Linux). |
| `estaciones/management/commands/publicar.py` | Revisa si hay cambios, arma la copia y publica. |
| `scripts/05_arrancar_servidor.ps1` | Arranca el servidor local en puerto 5000. |

