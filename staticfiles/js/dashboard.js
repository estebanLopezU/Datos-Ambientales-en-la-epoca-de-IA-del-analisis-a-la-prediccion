/* Dashboard de estaciones UNAL - sede Manizales.
 *
 * - Consulta la API cada cierto tiempo y actualiza las tarjetas.
 * - Dibuja las graficas (24 h, 7 y 30 dias) en canvas puro (sin librerias externas).
 * - Marca las estaciones en el mapa con Leaflet.
 *
 * Todo va en un archivo y sin framework: si el CDN de Leaflet falla, el
 * dashboard sigue funcionando (solo no se ve el mapa).
 */

const REFRESCO_MS = 60000;   // 1 minuto: holgado para datos cada 5 min
const URL_ULTIMA = '/api/v1/estaciones/ultima/';
const URL_SERIE = '/api/v1/estaciones/serie/';
const URL_PRONOSTICO = '/api/v1/estaciones/pronostico/';
const URL_HISTORIAL = '/api/v1/estaciones/historial/';
const URL_CONTEXTO = '/api/v1/estaciones/contexto/';

const ETIQUETAS = {
  temperatura: 'Temperatura (°C)',
  humedad_relativa: 'Humedad relativa (%)',
  precipitacion: 'Precipitación (mm)',
  presion_barometrica: 'Presión (hPa)',
  velocidad_viento: 'Viento (m/s)',
  radiacion_solar: 'Radiación solar (W/m²)'
};

/* Los colores viven en base.css (modo claro y oscuro): aqui solo el nombre. */
const tinta = nombre =>
  getComputedStyle(document.documentElement).getPropertyValue(nombre).trim();

function conAlfa(hex, alfa) {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${alfa})`;
}

const ESTILOS_SERIE = {
  temperatura: { v: '--v-temp', tipo: 'area', unidad: '°C', dec: 1 },
  humedad_relativa: { v: '--v-hum', tipo: 'area', unidad: '%', dec: 0 },
  precipitacion: { v: '--v-lluvia', tipo: 'barras', unidad: 'mm', dec: 1 },
  presion_barometrica: { v: '--v-presion', tipo: 'linea', unidad: 'hPa', dec: 1 },
  velocidad_viento: { v: '--v-viento', tipo: 'area', unidad: 'm/s', dec: 1 },
  radiacion_solar: { v: '--v-rad', tipo: 'picos', unidad: 'W/m²', dec: 0 },
};

function estiloDe(serie) {
  const est = ESTILOS_SERIE[serie];
  return { ...est, color: tinta(est.v) };
}

/* ---------- utilidades ---------- */

function formatear(valor, decimales) {
  if (valor === null || valor === undefined || Number.isNaN(valor)) return '--';
  // Formato colombiano (coma decimal), igual que la plantilla del servidor.
  return Number(valor).toLocaleString('es-CO',
    { minimumFractionDigits: decimales, maximumFractionDigits: decimales });
}

function rosaDeLosVientos(grados) {
  if (grados === null || grados === undefined) return '';
  const nombres = ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE',
                   'S', 'SSO', 'SO', 'OSO', 'O', 'ONO', 'NO', 'NNO'];
  const idx = Math.round(((grados % 360) / 22.5)) % 16;
  return nombres[idx];
}

/* ---------- grafica principal en canvas ---------- */

const colorComparacion = () => tinta('--texto');
const tiempoDe = p => new Date(p.t).getTime();
const hayValor = v => v !== null && v !== undefined;

// Tramos continuos: se cortan donde falta el dato o hay un hueco de tiempo.
function tramosDe(puntos, serie, pasoMs) {
  const tramos = [];
  let actual = [];
  let previo = null;
  for (const p of puntos) {
    const t = tiempoDe(p);
    const hueco = previo !== null && t - previo > pasoMs * 2.5;
    if ((!hayValor(p[serie]) || hueco) && actual.length) {
      tramos.push(actual);
      actual = [];
    }
    if (hayValor(p[serie])) { actual.push(p); previo = t; }
  }
  if (actual.length) tramos.push(actual);
  return tramos;
}

function trazarTramo(ctx, X, Y, tramo, serie, suave) {
  ctx.beginPath();
  tramo.forEach((p, i) => {
    const px = X(tiempoDe(p));
    const py = Y(p[serie]);
    if (i === 0) { ctx.moveTo(px, py); return; }
    if (!suave) { ctx.lineTo(px, py); return; }
    const pax = X(tiempoDe(tramo[i - 1]));
    const pay = Y(tramo[i - 1][serie]);
    const cx = (pax + px) / 2;
    ctx.bezierCurveTo(cx, pay, cx, py, px, py);
  });
}

// Barra con las puntas de arriba redondeadas y la base recta.
function barraRedonda(ctx, x, y, ancho, alto) {
  const r = Math.min(4, ancho / 2, alto);
  ctx.beginPath();
  ctx.roundRect(x, y, ancho, alto, [r, r, 0, 0]);
  ctx.fill();
}

function marcarPunto(ctx, px, py, color) {
  ctx.beginPath();
  ctx.arc(px, py, 4, 0, Math.PI * 2);
  ctx.fillStyle = color;
  ctx.fill();
  ctx.lineWidth = 2;
  ctx.strokeStyle = tinta('--panel');
  ctx.stroke();
}

function estadisticasDe(puntos, serie) {
  const vals = puntos.map(p => p[serie]).filter(hayValor);
  if (!vals.length) return null;
  const total = vals.reduce((a, b) => a + b, 0);
  return { min: Math.min(...vals), max: Math.max(...vals),
           avg: total / vals.length, total };
}

/* Mini grafica de las tarjetas: solo la forma de las ultimas 24 h. */
function dibujarMini(lienzo, d) {
  const serie = lienzo.dataset.serie;
  const est = estiloDe(serie);
  const dpr = window.devicePixelRatio || 1;
  const w = lienzo.clientWidth, h = lienzo.clientHeight;
  if (!w || !h) return;                         // panel oculto
  lienzo.width = Math.round(w * dpr);
  lienzo.height = Math.round(h * dpr);
  const ctx = lienzo.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const vals = d.datos.map(p => p[serie]).filter(hayValor);
  if (!vals.length) return;
  const barras = est.tipo === 'barras';
  const cero = barras || serie === 'radiacion_solar' || serie === 'velocidad_viento';
  const vmin = cero ? 0 : Math.min(...vals);
  const vmax = Math.max(...vals, vmin + 0.1);
  const t0 = new Date(d.ventana_desde).getTime();
  const t1 = new Date(d.ventana_hasta).getTime();
  const X = t => 2 + Math.min(1, Math.max(0, (t - t0) / (t1 - t0))) * (w - 4);
  const Y = v => h - 3 - (v - vmin) / (vmax - vmin) * (h - 8);
  if (barras) {
    ctx.fillStyle = tinta('--rejilla');
    ctx.fillRect(2, h - 3, w - 4, 1);
    ctx.fillStyle = est.color;
    d.datos.forEach(p => {
      if (p[serie] > 0) barraRedonda(ctx, X(tiempoDe(p)), Y(p[serie]), 3, h - 3 - Y(p[serie]));
    });
    return;
  }
  const grad = ctx.createLinearGradient(0, 0, 0, h);
  grad.addColorStop(0, conAlfa(est.color, 0.2));
  grad.addColorStop(1, conAlfa(est.color, 0));
  for (const tramo of tramosDe(d.datos, serie, d.minutos_por_punto * 60000)) {
    trazarTramo(ctx, X, Y, tramo, serie, true);
    ctx.strokeStyle = est.color;
    ctx.lineWidth = 2;
    ctx.lineJoin = ctx.lineCap = 'round';
    ctx.stroke();
    ctx.lineTo(X(tiempoDe(tramo[tramo.length - 1])), h);
    ctx.lineTo(X(tiempoDe(tramo[0])), h);
    ctx.fillStyle = grad;
    ctx.fill();
  }
}

function pintarMinis(bloque) {
  const d = bloque._graf && bloque._graf.dia;
  if (d) bloque.querySelectorAll('.js-mini').forEach(l => dibujarMini(l, d));
}

/* Dibuja la serie (y la de comparacion, si hay). Deja en lienzo._serie la
   geometria que usan el cursor y el clic. d es la respuesta de URL_SERIE. */
function dibujarGrafica(lienzo, d, serie) {
  const est = estiloDe(serie);
  const puntos = d.datos;
  const otros = d.comparacion ? d.comparacion.datos : [];
  const ctx = lienzo.getContext('2d');
  const dpr = window.devicePixelRatio || 1;
  const ancho = lienzo.clientWidth;
  const alto = lienzo.clientHeight;
  lienzo._serie = null;
  lienzo.width = Math.max(1, Math.floor(ancho * dpr));
  lienzo.height = Math.max(1, Math.floor(alto * dpr));
  if (ancho === 0 || alto === 0) return;        // panel oculto
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, ancho, alto);
  ctx.font = '12px "Segoe UI", system-ui, sans-serif';

  const margen = { arriba: 14, derecha: 16, abajo: 34, izquierda: 56 };
  const w = ancho - margen.izquierda - margen.derecha;
  const h = alto - margen.arriba - margen.abajo;
  const vals = [...puntos, ...otros].map(p => p[serie]).filter(hayValor);
  if (!vals.length) {
    ctx.fillStyle = tinta('--texto-suave');
    ctx.textAlign = 'center';
    ctx.fillText('Sin datos de esta variable en el per\u00edodo', ancho / 2, alto / 2);
    return;
  }

  let vmin = Math.min(...vals);
  let vmax = Math.max(...vals);
  // Lluvia, radiacion y viento parten de cero: no hay valores negativos.
  const esBarras = est.tipo === 'barras';
  const desdeCero = esBarras || est.tipo === 'picos' || serie === 'velocidad_viento';
  if (desdeCero) { vmin = 0; vmax = vmax || 1; }
  if (vmin === vmax) { vmin -= 1; vmax += 1; }
  const holgura = (vmax - vmin) * 0.12;
  if (!desdeCero) vmin -= holgura;
  vmax += holgura;
  if (serie === 'humedad_relativa') vmax = Math.min(vmax, 100);

  const tmin = new Date(d.ventana_desde).getTime();
  const tmax = new Date(d.ventana_hasta).getTime();
  const pasoMs = d.minutos_por_punto * 60000;
  // Un cubo puede empezar un poco antes de la ventana: se ajusta al borde.
  const X = t => margen.izquierda +
    Math.min(1, Math.max(0, (t - tmin) / (tmax - tmin))) * w;
  const Y = v => margen.arriba + (1 - (v - vmin) / (vmax - vmin)) * h;

  ctx.textAlign = 'right';
  ctx.textBaseline = 'middle';
  ctx.lineWidth = 1;
  for (let i = 0; i <= 4; i++) {
    const v = vmin + ((vmax - vmin) * i) / 4;
    ctx.strokeStyle = tinta('--rejilla');
    ctx.beginPath();
    ctx.moveTo(margen.izquierda, Y(v));
    ctx.lineTo(margen.izquierda + w, Y(v));
    ctx.stroke();
    ctx.fillStyle = tinta('--texto-suave');
    ctx.fillText(formatear(v, vmax - vmin < 10 ? 1 : 0), margen.izquierda - 8, Y(v));
  }
  const divisiones = Math.max(2, Math.min(6, Math.floor(w / 90)));
  const variosDias = d.ventana_horas > 24;
  ctx.textBaseline = 'top';
  for (let i = 0; i <= divisiones; i++) {
    const t = tmin + ((tmax - tmin) * i) / divisiones;
    ctx.textAlign = i === divisiones ? 'right' : 'center';
    ctx.fillText(fechaCorta(t, variosDias ? 'dia' : 'hora'),
      i === divisiones ? X(t) + 14 : X(t), margen.arriba + h + 8);
  }

  if (esBarras) {
    const franja = w * pasoMs / (tmax - tmin);
    const grupos = otros.length ? 2 : 1;
    const ab = Math.max(1.5, Math.min(14, franja * 0.8 / grupos));
    const barras = (lista, color, k) => lista.forEach(p => {
      if (!hayValor(p[serie]) || p[serie] <= 0) return;
      const bx = Math.min(margen.izquierda + w - ab * grupos,
        X(tiempoDe(p))) + k * ab;
      ctx.fillStyle = color;
      barraRedonda(ctx, bx, Y(p[serie]), ab, Math.max(1, Y(0) - Y(p[serie])));
    });
    barras(puntos, est.color, 0);
    barras(otros, colorComparacion(), 1);
  } else {
    const suave = est.tipo !== 'linea';
    const tramos = tramosDe(puntos, serie, pasoMs);
    const grad = ctx.createLinearGradient(0, margen.arriba, 0, margen.arriba + h);
    grad.addColorStop(0, conAlfa(est.color, 0.22));
    grad.addColorStop(1, conAlfa(est.color, 0));
    for (const tramo of tramos) {
      trazarTramo(ctx, X, Y, tramo, serie, suave);
      ctx.lineTo(X(tiempoDe(tramo[tramo.length - 1])), margen.arriba + h);
      ctx.lineTo(X(tiempoDe(tramo[0])), margen.arriba + h);
      ctx.closePath();
      ctx.fillStyle = grad;
      ctx.fill();
    }
    ctx.lineJoin = ctx.lineCap = 'round';
    ctx.save();
    ctx.setLineDash([5, 4]);
    ctx.strokeStyle = colorComparacion();
    ctx.lineWidth = 1.5;
    for (const tramo of tramosDe(otros, serie, pasoMs)) {
      trazarTramo(ctx, X, Y, tramo, serie, suave);
      ctx.stroke();
    }
    ctx.restore();
    ctx.strokeStyle = est.color;
    ctx.lineWidth = 2.2;
    for (const tramo of tramos) {
      trazarTramo(ctx, X, Y, tramo, serie, suave);
      ctx.stroke();
    }
    const st = estadisticasDe(puntos, serie);
    if (st) {
      const marcas = serie === 'temperatura' ? [st.max, st.min] : [st.max];
      marcas.forEach(v => {
        const p = puntos.find(q => q[serie] === v);
        marcarPunto(ctx, X(tiempoDe(p)), Y(v), est.color);
      });
    }
  }
  lienzo._serie = { n: puntos.length, x: i => X(tiempoDe(puntos[i])),
                    arriba: margen.arriba, alto: h, ancho };
}

// Fechas siempre en hora de la estacion, sin importar la del visitante.
function fechaCorta(t, tipo) {
  const opciones = {
    hora: { hour: '2-digit', minute: '2-digit', hour12: false },
    dia: { day: 'numeric', month: 'short' },
    completa: { day: 'numeric', month: 'short', year: 'numeric',
                hour: '2-digit', minute: '2-digit', hour12: false },
  }[tipo];
  return new Date(t).toLocaleString('es-CO',
    { ...opciones, timeZone: 'America/Bogota' });
}

/* ---------- globo, guia y panel de numeros (las dos graficas) ---------- */

// g: geometria del lienzo {n, x, arriba, alto, ancho}. i null: se oculta.
function colocarGlobo(lienzo, g, i, titulo, lineas) {
  const guia = lienzo.parentElement.querySelector('.hist-guia');
  const globo = lienzo.parentElement.querySelector('.hist-globo');
  const visible = Boolean(g) && i !== null && i < g.n;
  guia.hidden = globo.hidden = !visible;
  if (!visible) return;
  const px = lienzo.offsetLeft + g.x(i);
  guia.style.left = `${px}px`;
  guia.style.top = `${lienzo.offsetTop + g.arriba}px`;
  guia.style.height = `${g.alto}px`;
  const cabeza = document.createElement('strong');
  cabeza.textContent = titulo;
  globo.replaceChildren(cabeza, ...lineas.map(texto => {
    const div = document.createElement('div');
    div.textContent = texto;
    return div;
  }));
  // A la derecha del punto, o a la izquierda si no cabe.
  const cabe = px + 12 + globo.offsetWidth <= lienzo.offsetLeft + g.ancho;
  globo.style.left = `${Math.max(4, cabe ? px + 12 : px - 12 - globo.offsetWidth)}px`;
  globo.style.top = `${lienzo.offsetTop + g.arriba + 4}px`;
}

// pares: [[nombre, texto], ...]; null deja el mensaje de ayuda.
function pintarPanelNumeros(el, titulo, pares, ayuda, alCerrar) {
  el.classList.toggle('vacio', !pares);
  if (!pares) { el.textContent = ayuda; return; }
  const cabeza = document.createElement('div');
  cabeza.className = 'hist-detalle-titulo';
  const nombre = document.createElement('span');
  nombre.textContent = titulo;
  const cerrar = document.createElement('button');
  cerrar.type = 'button';
  cerrar.className = 'hist-detalle-cerrar';
  cerrar.textContent = 'Cerrar';
  cerrar.addEventListener('click', alCerrar);
  cabeza.append(nombre, cerrar);
  const lista = document.createElement('dl');
  pares.forEach(([t, v]) => {
    const grupo = document.createElement('div');
    const dt = document.createElement('dt');
    const dd = document.createElement('dd');
    dt.textContent = t;
    dd.textContent = v;
    grupo.append(dt, dd);
    lista.append(grupo);
  });
  el.replaceChildren(cabeza, lista);
}

/* Cursor, clic y flechas sobre un lienzo.
   geometria(): datos del lienzo; mostrar(i): globo; elegir(i): fija el punto;
   elegido(): indice fijado o null. */
function initCursorGrafica(lienzo, { geometria, mostrar, elegir, elegido }) {
  const indice = ev => {
    const g = geometria();
    if (!g || !g.n) return null;
    const px = ev.clientX - lienzo.getBoundingClientRect().left;
    let mejor = 0;
    for (let i = 1; i < g.n; i++) {
      if (Math.abs(g.x(i) - px) < Math.abs(g.x(mejor) - px)) mejor = i;
    }
    return mejor;
  };
  lienzo.addEventListener('mousemove', ev => mostrar(indice(ev)));
  lienzo.addEventListener('mouseleave', () => mostrar(elegido()));
  lienzo.addEventListener('click', ev => elegir(indice(ev)));
  lienzo.addEventListener('keydown', ev => {
    const g = geometria();
    const paso = { ArrowLeft: -1, ArrowRight: 1 }[ev.key];
    if (!g || !g.n || !paso) return;
    ev.preventDefault();
    const actual = elegido() ?? (paso > 0 ? -1 : g.n);
    elegir(Math.min(g.n - 1, Math.max(0, actual + paso)));
  });
}

/* ---------- mapa ---------- */

let mapa = null;


function iniciarMapa() {
  if (typeof L === 'undefined') return;      // el CDN de Leaflet no cargo

  // Caja de Manizales: impide alejar hasta el pais o mover el mapa fuera.
  const CAJA_MANIZALES = L.latLngBounds([4.98, -75.58], [5.10, -75.40]);
  mapa = L.map('mapa', {
    minZoom: 11,               // no se puede alejar mas alla de Manizales
    maxZoom: 19,               // acercamiento a nivel de calle/campus
    maxBounds: CAJA_MANIZALES, // rebota al intentar salir de la caja
    maxBoundsViscosity: 1.0,   // rebote firme, sin mostrar paises vecinos
  }).setView([5.0423, -75.4798], 12);   // entre La Nubia (SE) y Palogrande (N)

  // Capas base Esri (sin API key). Cada una declara su zoom nativo real:
  // mas alla de ese nivel Leaflet amplia el mosaico en vez de pedir uno
  // que no existe (eso era el gris "Map data not yet available").
  const ATRIB = 'Tiles &copy; Esri &mdash; Source: Esri, Maxar, ' +
    'Earthstar Geographics, and the GIS User Community';
  const satelite = L.layerGroup([
    L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/' +
      'World_Imagery/MapServer/tile/{z}/{y}/{x}', {
      maxZoom: 19, maxNativeZoom: 18, attribution: ATRIB
    }),
    L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/' +
      'Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}', {
      maxZoom: 19, maxNativeZoom: 16
    })
  ]);
  const calles = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/' +
    'World_Street_Map/MapServer/tile/{z}/{y}/{x}', {
    maxZoom: 19, maxNativeZoom: 18, attribution: ATRIB
  });
  const relieve = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/' +
    'World_Topo_Map/MapServer/tile/{z}/{y}/{x}', {
    maxZoom: 19, maxNativeZoom: 16, attribution: ATRIB
  });

  // Capa base por defecto: mapa de calles, claro y formal para ubicar
  // las estaciones (el tema oscuro se retiro del selector a proposito).
  calles.addTo(mapa);
  L.control.layers(
    { 'Calles': calles, 'Satélite': satelite, 'Relieve': relieve },
    null, { collapsed: false }
  ).addTo(mapa);

  const limites = [];
  document.querySelectorAll('.estacion-bloque').forEach(bloque => {
    const lat = parseFloat(bloque.dataset.lat);
    const lon = parseFloat(bloque.dataset.lon);
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) return;

    const marcador = L.marker([lat, lon]).addTo(mapa);
    marcador.bindPopup(
      `<strong>${bloque.dataset.nombre}</strong><br>` +
      `estacion ${bloque.dataset.estacion}<br>` +
      `<span id="popup-${bloque.dataset.estacion}">cargando...</span>`
    );
    marcador.on('popupopen', () => actualizarPopup(bloque.dataset.estacion));
    // Al hacer click en el marcador, centra el mapa en la estacion.
    // Zoom minimo 16: con 13 el viewport cabe mal contra la caja de Manizales
    // (maxBoundsViscosity recortaba la longitud de La Nubia) y ademas no se veia
    // un zoom claro. A 16 la vista entra sin recorte y se acerca a la estacion.
    marcador.on('click', () => {
      mapa.setView([lat, lon], Math.max(mapa.getZoom(), 16), { animate: true });
    });
    limites.push([lat, lon]);
  });

  if (limites.length > 1) {
    // El encuadre respeta el zoom minimo: si fitBounds quisiera alejar mas
    // alla de Manizales, el minZoom lo frena y maxBounds impide el arrastre.
    mapa.fitBounds(limites, { padding: [40, 40] });
  } else if (limites.length === 1) {
    mapa.setView(limites[0], 14);
  }
}

function actualizarPopup(codigo) {
  const el = document.getElementById(`popup-${codigo}`);
  if (!el) return;
  fetch(URL_ULTIMA)
    .then(r => r.json())
    .then(d => {
      const e = d.estaciones && d.estaciones[codigo];
      if (!e || !e.disponible) { el.textContent = 'sin datos'; return; }
      el.innerHTML = `${formatear(e.temperatura, 1)}&deg;C &middot; ` +
        `${formatear(e.humedad_relativa, 0)}% &middot; ` +
        `${formatear(e.presion_barometrica, 1)} hPa`;
    })
    .catch(() => { el.textContent = 'sin conexion'; });
}

/* ---------- actualizacion de las tarjetas ---------- */

function actualizarTarjetas(bloque, estacion) {
  bloque.querySelectorAll('.js-valor').forEach(el => {
    const valor = estacion[el.dataset.campo];
    const decimales = parseInt(el.dataset.dec, 10);
    const dec = Number.isNaN(decimales) ? 1 : decimales;   // 0 es valido
    const unidad = el.querySelector('.unidad');
    el.textContent = (valor === null || valor === undefined)
      ? '--' : formatear(valor, dec);
    if (unidad) el.appendChild(unidad);      // se conserva la unidad
  });

  const res = estacion.resumen_24h || {};
  bloque.querySelectorAll('.js-resumen').forEach(el => {
    el.textContent = formatear(res[el.dataset.campo], Number(el.dataset.dec));
  });

  // Metricas derivadas del servidor (punto de rocio, tendencia, UV, ...).
  const der = estacion.derivados || {};
  bloque.querySelectorAll('.js-deriv').forEach(el => {
    const v = der[el.dataset.deriv];
    const dec = parseInt(el.dataset.dec, 10);
    const sufijo = el.dataset.sufijo || '';
    const unidad = el.querySelector('.unidad');
    if (v === null || v === undefined || v === '') {
      el.textContent = '--';
    } else if (Number.isFinite(Number(v)) && !Number.isNaN(dec)) {
      el.textContent = formatear(Number(v), dec);
    } else {
      el.textContent = String(v);            // textos: "En aumento", "Bajo", ...
    }
    if (unidad) el.appendChild(unidad);
    else if (sufijo) el.insertAdjacentText('beforeend', sufijo);
  });

  const horaLectura = bloque.querySelector('.js-hora-lectura');
  if (horaLectura && estacion.timestamp) {
    const cuando = new Date(estacion.timestamp);
    const zona = { timeZone: 'America/Bogota' };
    horaLectura.textContent = 'Medido el ' +
      cuando.toLocaleDateString('es-CO', { ...zona, day: 'numeric', month: 'long', year: 'numeric' }) +
      ' a las ' + cuando.toLocaleTimeString('es-CO', { ...zona, hour: 'numeric', minute: '2-digit' });
  }

  // La aguja apunta hacia donde se dirige el viento.
  const aguja = bloque.querySelector('.js-aguja');
  if (aguja && Number.isFinite(estacion.direccion_viento)) {
    aguja.style.transform = `rotate(${estacion.direccion_viento + 180}deg)`;
  }

  const rosa = bloque.querySelector('.js-rosa');
  if (rosa) rosa.textContent = rosaDeLosVientos(estacion.direccion_viento);
}

const ORDEN_SERIES = ['temperatura', 'humedad_relativa', 'precipitacion',
  'presion_barometrica', 'velocidad_viento', 'radiacion_solar'];

// Pide los datos del rango elegido; cambiar de variable no vuelve a pedirlos.
async function cargarSerie(bloque) {
  const g = bloque._graf;
  if (!g) return;
  const params = new URLSearchParams(
    { estacion: bloque.dataset.estacion, dias: g.dias });
  if (bloque.dataset.modo === 'reciente') params.set('modo', 'reciente');
  if (g.comparar) params.set('comparar', g.comparar);
  const pedido = ++g.pedido;
  const puntosEl = bloque.querySelector('.js-puntos');
  puntosEl.textContent = 'cargando\u2026';
  try {
    const r = await fetch(`${URL_SERIE}?${params}`);
    const d = await r.json();
    if (pedido !== g.pedido) return;            // ya se pidio otra cosa
    if (!d.ok) throw new Error(d.error || 'error');
    g.datos = d;
    g.elegido = null;
    if (g.dias === 1) { g.dia = d; pintarMinis(bloque); }
    pintarSerie(bloque);
    bloque.querySelector('.js-actualizado').textContent =
      'actualizado ' + new Date().toLocaleTimeString('es-CO');
  } catch (err) {
    if (pedido === g.pedido) puntosEl.textContent = 'no se pudo cargar la serie';
  }
}

// Las ultimas 24 h de las mini graficas, si la grande muestra otro rango.
async function cargarDia(bloque) {
  const params = new URLSearchParams({ estacion: bloque.dataset.estacion, dias: 1 });
  if (bloque.dataset.modo === 'reciente') params.set('modo', 'reciente');
  try {
    const d = await (await fetch(`${URL_SERIE}?${params}`)).json();
    if (d.ok) { bloque._graf.dia = d; pintarMinis(bloque); }
  } catch (err) { /* se queda la anterior */ }
}

function pintarSerie(bloque) {
  const g = bloque._graf;
  const d = g && g.datos;
  if (!d) return;
  const est = estiloDe(g.serie);
  dibujarGrafica(bloque.querySelector('.js-lienzo'), d, g.serie);

  bloque.querySelector('.js-titulo-grafica').textContent =
    `${ETIQUETAS[g.serie]} \u00b7 ${fechaCorta(d.ventana_desde, 'completa')}` +
    ` a ${fechaCorta(d.ventana_hasta, 'completa')}`;
  const paso = d.minutos_por_punto;
  bloque.querySelector('.js-puntos').textContent =
    `${d.puntos.toLocaleString('es-CO')} puntos (cada ` +
    `${paso < 60 ? paso + ' min' : paso / 60 + ' h'}, de ` +
    `${d.lecturas_en_ventana.toLocaleString('es-CO')} lecturas)`;

  const resumen = (nombre, datos) => {
    const st = estadisticasDe(datos, g.serie);
    const pre = nombre ? nombre + ' \u2014 ' : '';
    if (!st) return pre + 'sin datos';
    const v = x => `${formatear(x, est.dec)} ${est.unidad}`;
    return pre + (g.serie === 'precipitacion'
      ? `Total: ${v(st.total)} | M\u00e1x: ${v(st.max)}`
      : `M\u00edn: ${v(st.min)} | M\u00e1x: ${v(st.max)} | Prom: ${v(st.avg)}`);
  };
  const c = d.comparacion;
  bloque.querySelector('.js-stats').textContent =
    resumen(c ? d.nombre : '', d.datos);
  const otra = bloque.querySelector('.js-stats-otra');
  otra.hidden = !c;
  otra.textContent = c ? resumen(c.nombre, c.datos) : '';
  pintarEleccionSerie(bloque);
}

function mostrarGloboSerie(bloque, i) {
  const g = bloque._graf;
  const lienzo = bloque.querySelector('.js-lienzo');
  const d = g.datos;
  const p = d && i !== null ? d.datos[i] : null;
  if (!p) { colocarGlobo(lienzo, null, null); return; }
  const est = estiloDe(g.serie);
  const texto = q => conUnidad(q ? q[g.serie] : null, est.dec, est.unidad);
  const lineas = [`${d.nombre}: ${texto(p)}`];
  if (d.comparacion) {
    lineas.push(`${d.comparacion.nombre}: ` +
      texto(d.comparacion.datos.find(q => q.t === p.t)));
  }
  colocarGlobo(lienzo, lienzo._serie, i, fechaCorta(p.t, 'completa'), lineas);
}

function pintarEleccionSerie(bloque) {
  const g = bloque._graf;
  const d = g.datos;
  const p = g.elegido !== null ? d.datos[g.elegido] : null;
  mostrarGloboSerie(bloque, g.elegido);
  const c = p && d.comparacion;
  const q = c ? c.datos.find(o => o.t === p.t) : null;
  const pares = p && ORDEN_SERIES.map(k => {
    const e = estiloDe(k);
    const v = conUnidad(p[k], e.dec, e.unidad);
    return [ETIQUETAS[k].replace(/ \(.*\)$/, ''),
      c ? `${v} / ${conUnidad(q ? q[k] : null, e.dec, e.unidad)}` : v];
  });
  const titulo = p && `${d.nombre}${c ? ' / ' + c.nombre : ''} \u00b7 ` +
    fechaCorta(p.t, 'completa');
  pintarPanelNumeros(bloque.querySelector('.js-serie-detalle'), titulo, pares,
    'Haz clic en la gr\u00e1fica para ver todos los n\u00fameros de ese momento.',
    () => { g.elegido = null; pintarEleccionSerie(bloque); });
}

function initGraficaSerie(bloque) {
  const lienzo = bloque.querySelector('.js-lienzo');
  if (!lienzo) return;                          // estacion sin lecturas
  const g = bloque._graf = { serie: 'temperatura', dias: 1, comparar: '',
                             pedido: 0, datos: null, elegido: null };
  const grupo = (selector, alElegir) => {
    const botones = bloque.querySelectorAll(`${selector} button`);
    botones.forEach(b => b.addEventListener('click', () => {
      botones.forEach(o => o.classList.toggle('activo', o === b));
      alElegir(b);
    }));
  };
  grupo('.js-selector', b => { g.serie = b.dataset.serie; pintarSerie(bloque); });
  grupo('.js-rango', b => { g.dias = Number(b.dataset.dias); cargarSerie(bloque); });
  const comparar = bloque.querySelector('.js-comparar');
  if (comparar) {
    comparar.addEventListener('change', () => {
      g.comparar = comparar.checked ? comparar.value : '';
      cargarSerie(bloque);
    });
  }
  initCursorGrafica(lienzo, {
    geometria: () => lienzo._serie,
    mostrar: i => mostrarGloboSerie(bloque, i),
    elegir: i => { if (g.datos) { g.elegido = i; pintarEleccionSerie(bloque); } },
    elegido: () => g.elegido,
  });
  cargarSerie(bloque);
}

/* ---------- ultimos 30 dias frente a lo normal ---------- */

async function cargarContexto(bloque) {
  const el = bloque.querySelector('.js-contexto');
  if (!el) return;
  try {
    const r = await fetch(`${URL_CONTEXTO}?estacion=${bloque.dataset.estacion}`);
    const d = await r.json();
    if (!d.ok) throw new Error(d.error || 'error');
    const dia = f => fechaCorta(`${f}T12:00:00-05:00`, 'dia');
    bloque.querySelector('.js-contexto-periodo').textContent =
      `${dia(d.desde)} a ${dia(d.hasta)} de ${d.hasta.slice(0, 4)}, ` +
      'frente a las mismas fechas de otros a\u00f1os';
    el.replaceChildren(...['temperatura', 'precipitacion', 'humedad_relativa',
      'radiacion_solar'].map(k => tarjetaContexto(k, d.variables[k])));
  } catch (err) {
    el.textContent = 'No se pudo cargar la comparaci\u00f3n hist\u00f3rica.';
  }
}

function tarjetaContexto(variable, c) {
  const est = estiloDe(variable);
  const caja = document.createElement('div');
  caja.className = 'contexto-item';
  caja.style.setProperty('--c', `var(${est.v})`);
  const linea = (clase, texto) => {
    const div = document.createElement('div');
    div.className = clase;
    div.textContent = texto;
    caja.append(div);
  };
  linea('contexto-nombre', ETIQUETAS[variable].replace(/ \(.*\)$/, '') +
    (variable === 'precipitacion' ? ' total' : ' promedio'));
  if (!c) {
    linea('contexto-dif', 'sin dato');
    linea('contexto-pie', 'No hay datos suficientes para comparar.');
    return caja;
  }
  const v = x => `${formatear(x, est.dec)} ${est.unidad}`;
  const dif = Number(c.diferencia.toFixed(est.dec));
  linea('contexto-dif', v(c.actual));
  linea('contexto-comparado', dif === 0 ? 'Igual a lo normal'
    : `${v(Math.abs(dif))} ${dif > 0 ? 'por encima' : 'por debajo'} de lo normal`);
  linea('contexto-pie', `Normal: ${v(c.normal)} \u00b7 entre ${v(c.minimo)} y ` +
    `${v(c.maximo)} en ${c.anios} a\u00f1os`);
  if (c.actual > c.maximo || c.actual < c.minimo) {
    linea('contexto-record', c.actual > c.maximo
      ? 'M\u00e1s alto que en todos esos a\u00f1os'
      : 'M\u00e1s bajo que en todos esos a\u00f1os');
  }
  return caja;
}

/* ---------- pronostico y visibilidad (Open-Meteo) ---------- */

async function cargarPronostico(bloque) {
  const visEl = bloque.querySelector('.js-pro-vis');
  if (!visEl) return;                       // panel sin tarjetas nuevas
  const unidadVis = visEl.querySelector('.unidad');
  const cat = bloque.querySelector('.js-pro-vis-cat');
  const ico = bloque.querySelector('.js-pro-icono');
  const txt = bloque.querySelector('.js-pro-texto');
  const horas = bloque.querySelector('.js-pro-horas');

  try {
    const r = await fetch(`${URL_PRONOSTICO}?estacion=${bloque.dataset.estacion}`);
    const d = await r.json();
    if (!d.ok) throw new Error(d.error || 'error');

    const km = d.actual && d.actual.visibilidad_km;
    visEl.textContent = (km === null || km === undefined)
      ? '--' : formatear(km, km < 10 ? 1 : 0);
    if (unidadVis) visEl.appendChild(unidadVis);
    if (cat) cat.textContent =
      (d.actual && d.actual.visibilidad_categoria) || '--';

    if (ico) ico.textContent = (d.actual && d.actual.emoji) || '❔';
    if (txt) txt.textContent = (d.actual && d.actual.texto) || '--';

    if (horas) {
      horas.innerHTML = (d.horas || []).map(h =>
        `<span title="${h.texto}"><span>${h.hora}</span><span>${h.emoji}</span>` +
        `<b>${formatear(h.temperatura, 0)}&deg;</b>` +
        `<span>lluvia ${h.prob_lluvia === null ? '--' : h.prob_lluvia} %</span></span>`
      ).join('') || 'sin pronostico';
    }
  } catch (err) {
    visEl.textContent = '--';
    if (unidadVis) visEl.appendChild(unidadVis);
    if (cat) cat.textContent = 'modelo no disponible';
    if (ico) ico.textContent = '';
    if (txt) txt.textContent = 'Sin conexi\u00f3n con Open-Meteo';
    if (horas) horas.textContent = '';
  }
}

let ultimoEstado = null;     // ultima respuesta de URL_ULTIMA (null: sin conexion)

// Distingue "el servidor responde" de "la estacion esta enviando datos".
function pintarEstado() {
  const punto = document.getElementById('punto-estado');
  const texto = document.getElementById('texto-estado');
  const insignia = document.getElementById('insignia-estado');
  if (!ultimoEstado) {
    if (punto) punto.className = 'punto muerto';
    if (texto) texto.textContent = 'sin conexi\u00f3n con el servidor';
    return;
  }
  const activo = document.querySelector('.estacion-bloque:not(.oculto)');
  const est = activo && ultimoEstado[activo.dataset.estacion];
  const vivo = Boolean(est && est.en_vivo);
  if (punto) punto.className = vivo ? 'punto vivo' : 'punto viejo';
  if (texto) {
    const hace = est && est.derivados && est.derivados.hace;
    texto.textContent = vivo ? 'datos en vivo'
      : 'sin datos recientes' + (hace ? ` \u00b7 ${hace}` : '');
  }
  if (insignia) {
    const viejas = Object.values(ultimoEstado).filter(e => !e.en_vivo).length;
    insignia.textContent = viejas;
    insignia.hidden = viejas === 0;
  }
}

async function refrescar() {
  try {
    const r = await fetch(URL_ULTIMA);
    if (!r.ok) throw new Error('http ' + r.status);
    const d = await r.json();
    document.querySelectorAll('.estacion-bloque').forEach(bloque => {
      const est = d.estaciones && d.estaciones[bloque.dataset.estacion];
      if (est && est.disponible) {
        actualizarTarjetas(bloque, est);
        // Llego una lectura nueva: la grafica tambien se pone al dia, salvo
        // que se este consultando un punto.
        const g = bloque._graf;
        if (g && g.lectura && g.lectura !== est.timestamp && g.elegido === null) {
          cargarSerie(bloque);
          if (g.dias !== 1) cargarDia(bloque);
        }
        if (g) g.lectura = est.timestamp;
      }
      cargarPronostico(bloque);   // visibilidad y pronostico (Open-Meteo)
    });
    ultimoEstado = d.estaciones || {};
  } catch (err) {
    ultimoEstado = null;
  }
  pintarEstado();
}

/* ---------- pestanas por estacion ---------- */

function mostrarEstacion(codigo) {
  document.querySelectorAll('.estacion-bloque').forEach(bloque => {
    const activo = bloque.dataset.panel === String(codigo);
    bloque.classList.toggle('oculto', !activo);
    if (activo) {
      // La grafica de un panel oculto tiene ancho 0: al mostrarlo se
      // redibuja la serie activa con las medidas reales.
      pintarMinis(bloque);
      pintarSerie(bloque);
      if (bloque._hist) renderGraficaHistorial(bloque);
    }
  });
  document.querySelectorAll('.pestana').forEach(p => {
    const activa = p.dataset.pestana === String(codigo);
    p.classList.toggle('activo', activa);
    p.setAttribute('aria-selected', activa ? 'true' : 'false');
  });
  centrarMapaEn(codigo);
  if (ultimoEstado) pintarEstado();
}

function centrarMapaEn(codigo) {
  if (!mapa || typeof L === 'undefined') return;
  const bloque = document.querySelector(`.estacion-bloque[data-panel="${codigo}"]`);
  if (!bloque) return;
  const lat = parseFloat(bloque.dataset.lat);
  const lon = parseFloat(bloque.dataset.lon);
  if (!Number.isFinite(lat) || !Number.isFinite(lon)) return;
  mapa.setView([lat, lon], Math.max(mapa.getZoom(), 16), { animate: true });
  mapa.invalidateSize();   // el mapa pudo cambiar de tamano con las pestanas
}

/* ---------- historial y estadisticas (drill-down ano/mes/dia/hora) ---------- */

const MESES_HIST = ['ene', 'feb', 'mar', 'abr', 'may', 'jun',
  'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];

// Columnas de la tabla de estadisticas: k = campo, t = titulo, cls = color.
const COLS_HIST = [
  { k: 'etiqueta', t: 'Periodo' },
  { k: 'n', t: 'Lect.', dec: 0 },
  { k: 't_min', t: 'T m&iacute;n', dec: 1, cls: 'c-frio' },
  { k: 't_max', t: 'T m&aacute;x', dec: 1, cls: 'c-calor' },
  { k: 't_avg', t: 'T prom', dec: 1 },
  { k: 'lluvia', t: 'Lluvia mm', dec: 1 },
  { k: 'v_avg', t: 'V prom', dec: 1 },
  { k: 'v_max', t: 'V m&aacute;x', dec: 1 },
  { k: 'h_avg', t: 'H prom', dec: 0 },
  { k: 'p_avg', t: 'P prom', dec: 1 },
  { k: 'r_avg', t: 'R prom', dec: 0 },
  { k: 'r_max', t: 'R m&aacute;x', dec: 0 },
];

// Columnas de la tabla de datos crudos (una lectura cada 5 min).
const COLS_CRUDOS = [
  { k: 't', t: 'Hora' },
  { k: 'temperatura', t: 'T &deg;C', dec: 1 },
  { k: 'humedad_relativa', t: 'H %', dec: 0 },
  { k: 'precipitacion', t: 'Lluvia mm', dec: 1 },
  { k: 'presion_barometrica', t: 'P hPa', dec: 1 },
  { k: 'velocidad_viento', t: 'V m/s', dec: 1 },
  { k: 'direccion_viento', t: 'Dir &deg;', dec: 0 },
  { k: 'radiacion_solar', t: 'R W/m&sup2;', dec: 0 },
];

function initHistorial(bloque) {
  const selAnio = bloque.querySelector('.js-hist-anio');
  const selMes = bloque.querySelector('.js-hist-mes');
  const selDia = bloque.querySelector('.js-hist-dia');
  const btnCrudos = bloque.querySelector('.js-hist-crudos');
  const btnCsv = bloque.querySelector('.js-hist-csv');
  if (!selAnio) return;                       // bloque sin datos

  // Estado del drill-down de este bloque.
  bloque._hist = { anio: '', mes: '', dia: '', crudos: false,
                   var: 'temperatura', filas: [], resumen: {},
                   comparar: '', otra: null, pedido: 0 };

  // Selector de variable de la grafica del historial.
  const selHist = bloque.querySelector('.js-hist-selector');
  if (selHist) {
    selHist.querySelectorAll('button').forEach(btn => {
      btn.addEventListener('click', () => {
        selHist.querySelectorAll('button').forEach(b =>
          b.classList.remove('activo'));
        btn.classList.add('activo');
        bloque._hist.var = btn.dataset.var;
        renderGraficaHistorial(bloque);      // solo redibuja, no refresca
      });
    });
  }

  selAnio.addEventListener('change', () => {
    bloque._hist.anio = selAnio.value;
    bloque._hist.mes = bloque._hist.dia = '';
    bloque._hist.crudos = false;             // los crudos exigen un dia
    cargarHistorial(bloque);
  });
  selMes.addEventListener('change', () => {
    bloque._hist.mes = selMes.value;
    bloque._hist.dia = '';
    bloque._hist.crudos = false;
    cargarHistorial(bloque);
  });
  selDia.addEventListener('change', () => {
    bloque._hist.dia = selDia.value;
    if (!selDia.value) bloque._hist.crudos = false;
    cargarHistorial(bloque);
  });
  btnCrudos.addEventListener('click', () => {
    bloque._hist.crudos = !bloque._hist.crudos;
    cargarHistorial(bloque);
  });
  btnCsv.addEventListener('click', () => exportarHistorialCsv(bloque));
  const comparar = bloque.querySelector('.js-hist-comparar');
  if (comparar) {
    comparar.addEventListener('change', () => {
      bloque._hist.comparar = comparar.checked ? comparar.value : '';
      cargarHistorial(bloque);
    });
  }

  initClicHistorial(bloque);
  cargarHistorial(bloque);                     // primer nivel: anios
}

async function cargarHistorial(bloque) {
  const h = bloque._hist;
  const tabla = bloque.querySelector('.js-hist-tabla');
  const migas = bloque.querySelector('.js-hist-migas');
  if (!tabla) return;

  const params = new URLSearchParams({ estacion: bloque.dataset.estacion });
  if (h.anio) params.set('anio', h.anio);
  if (h.anio && h.mes) params.set('mes', h.mes);
  if (h.anio && h.mes && h.dia) params.set('dia', h.dia);
  if (h.crudos) params.set('crudos', '1');

  const pedido = ++h.pedido;
  const aExcel = new URLSearchParams(params);
  if (h.comparar) aExcel.set('comparar', h.comparar);
  bloque.querySelector('.js-hist-excel').href = `${URL_HISTORIAL}excel/?${aExcel}`;
  tabla.innerHTML = '<p class="historial-cargando">cargando&hellip;</p>';
  try {
    const pedir = async () => (await fetch(`${URL_HISTORIAL}?${params}`)).json();
    const propia = pedir();
    let otra = null;
    if (h.comparar) {
      params.set('estacion', h.comparar);
      otra = pedir().catch(() => ({ ok: false }));   // sin ella, se ve la propia
    }
    const d = await propia;
    const c = await otra;
    if (pedido !== h.pedido) return;         // ya se pidio otro periodo
    if (!d.ok) throw new Error(d.error || 'error');
    h.nivel = d.nivel;
    h.otra = c && (c.ok ? { ...c, ...emparejar(d.filas, c.filas, d.nivel) } : { error: true });
    h.filas = d.filas;
    h.resumen = d.resumen || {};
    h.avisos = d.avisos || [];
    h.elegida = null;                        // fila cuyos numeros se muestran

    renderMigasHistorial(bloque, d);
    renderResumenHistorial(bloque);
    renderTablaHistorial(bloque, d);
    poblarSelectoresHistorial(bloque, d);
    renderGraficaHistorial(bloque);
  } catch (err) {
    if (pedido !== h.pedido) return;
    tabla.innerHTML =
      '<p class="historial-cargando">no se pudo cargar el historial</p>';
    if (migas) migas.innerHTML = '';
  }
}

/* Pone cada fila de la otra estacion junto a la del mismo periodo.
   En los datos crudos los relojes difieren: vale la mas cercana, a 3 min
   como maximo. sobran: periodos que solo tiene la otra estacion. */
function emparejar(filas, otras, nivel) {
  if (nivel === 'crudos') {
    const tiempos = otras.map(tiempoDe);
    let j = 0;
    return { pares: filas.map(f => {
      const t = tiempoDe(f);
      while (j + 1 < otras.length &&
        Math.abs(tiempos[j + 1] - t) <= Math.abs(tiempos[j] - t)) j++;
      return otras.length && Math.abs(tiempos[j] - t) <= 180000 ? otras[j] : null;
    }), sobran: [] };
  }
  const porEtiqueta = new Map(otras.map(f => [f.etiqueta, f]));
  const pares = filas.map(f => porEtiqueta.get(f.etiqueta) || null);
  const propias = new Set(filas.map(f => f.etiqueta));
  return { pares, sobran: otras.map(f => f.etiqueta).filter(e => !propias.has(e)) };
}

// La otra estacion, si se esta comparando y cargo bien.
const otraDe = h => (h.otra && !h.otra.error ? h.otra : null);

function renderMigasHistorial(bloque, d) {
  const migas = bloque.querySelector('.js-hist-migas');
  if (!migas) return;
  const h = bloque._hist;
  const partes = [];
  partes.push('<button type="button" class="historial-miga" data-nivel="anios">A&ntilde;os</button>');
  if (d.nivel !== 'anio') {
    partes.push(`<button type="button" class="historial-miga" data-nivel="anio">${h.anio}</button>`);
  }
  if (d.nivel === 'dia' || d.nivel === 'hora' || d.nivel === 'crudos') {
    partes.push(`<button type="button" class="historial-miga" data-nivel="mes">${MESES_HIST[h.mes - 1]}</button>`);
  }
  if (d.nivel === 'hora' || d.nivel === 'crudos') {
    partes.push(`<button type="button" class="historial-miga activa">${h.dia}</button>`);
  }
  migas.innerHTML = partes.join('<span class="historial-miga-sep">&rsaquo;</span>');
  migas.querySelectorAll('.historial-miga').forEach(btn => {
    btn.addEventListener('click', () => {
      const h2 = bloque._hist;
      if (btn.dataset.nivel === 'anios') {
        h2.anio = h2.mes = h2.dia = '';
      } else if (btn.dataset.nivel === 'anio') {
        h2.mes = h2.dia = '';
      } else if (btn.dataset.nivel === 'mes') {
        h2.dia = '';
      }
      h2.crudos = false;
      cargarHistorial(bloque);
    });
  });
}

function renderResumenHistorial(bloque) {
  const el = bloque.querySelector('.js-hist-resumen');
  if (!el) return;
  const h = bloque._hist;
  const chipsDe = r => [
    { t: 'Lecturas', v: r.n != null ? Number(r.n).toLocaleString('es-CO') : '--' },
    { t: 'T m&iacute;n', v: formatear(r.t_min, 1), cls: 'c-frio' },
    { t: 'T m&aacute;x', v: formatear(r.t_max, 1), cls: 'c-calor' },
    { t: 'Lluvia', v: formatear(r.lluvia, 1), suf: ' mm' },
    { t: 'V m&aacute;x', v: formatear(r.v_max, 1), suf: ' m/s' },
    { t: 'H prom', v: formatear(r.h_avg, 0), suf: ' %' },
  ].map(c =>
    `<span class="hist-chip ${c.cls || ''}">${c.t}: ` +
    `<strong>${c.v}${c.suf || ''}</strong></span>`).join('');
  const otra = otraDe(h);
  const nombre = texto => `<span class="hist-chip-nombre">${texto}</span>`;
  el.innerHTML = otra
    ? nombre(bloque.dataset.nombre) + chipsDe(h.resumen) +
      nombre(otra.nombre) + chipsDe(otra.resumen || {})
    : chipsDe(h.resumen);
}

function renderTablaHistorial(bloque, d) {
  const el = bloque.querySelector('.js-hist-tabla');
  if (!el) return;

  const cols = d.nivel === 'crudos' ? COLS_CRUDOS : COLS_HIST;
  const encabezado = cols.map(c =>
    `<th${c.cls ? ` class="${c.cls}"` : ''}>${c.t}</th>`).join('');
  const cuerpo = d.filas.map(fila => {
    const celdas = cols.map(c => {
      if (c.k === 't') {
        return `<td class="c-hora">${(fila[c.k] || '').slice(11, 16) || '--'}</td>`;
      }
      if (c.k === 'etiqueta') {
        return `<td class="c-hora">${fila[c.k]}</td>`;
      }
      const v = fila[c.k];
      return `<td${c.cls ? ` class="${c.cls}"` : ''}>` +
        `${formatear(v, c.dec !== undefined ? c.dec : 1)}` +
        `${c.k === 'lluvia' && fila.lluvia_sospechosa ? '*' : ''}</td>`;
    }).join('');
    return `<tr>${celdas}</tr>`;
  }).join('');

  el.innerHTML = d.filas.length
    ? `<table class="historial-tabla"><thead><tr>${encabezado}</tr></thead>` +
      `<tbody>${cuerpo}</tbody></table>`
    : '<p class="historial-cargando">sin lecturas en este per&iacute;odo</p>';
}

function poblarSelectoresHistorial(bloque, d) {
  const selAnio = bloque.querySelector('.js-hist-anio');
  const selMes = bloque.querySelector('.js-hist-mes');
  const selDia = bloque.querySelector('.js-hist-dia');
  const btnCrudos = bloque.querySelector('.js-hist-crudos');
  const h = bloque._hist;
  if (!selAnio) return;

  // Anios disponibles: siempre desde el nivel base (la primera carga).
  if (d.nivel === 'anio') {
    h.anios = d.filas.map(f => f.anio);
    selAnio.innerHTML = '<option value="">A&ntilde;o</option>' +
      h.anios.map(a => `<option value="${a}"${a == h.anio ? ' selected' : ''}>${a}</option>`).join('');
  } else {
    selAnio.value = h.anio;
  }

  // Meses con datos del ano elegido (llegan en el nivel 'mes').
  if (d.nivel === 'mes') {
    selMes.disabled = false;
    selMes.innerHTML = '<option value="">Mes</option>' +
      d.filas.map(f =>
        `<option value="${f.mes}"${f.mes == h.mes ? ' selected' : ''}>` +
        `${MESES_HIST[f.mes - 1]}</option>`).join('');
  } else if (d.nivel === 'anio') {
    selMes.disabled = true;
    selMes.innerHTML = '<option value="">Mes</option>';
  }

  // Dias con datos del mes elegido (llegan en el nivel 'dia').
  if (d.nivel === 'dia') {
    selDia.disabled = false;
    selDia.innerHTML = '<option value="">D&iacute;a</option>' +
      d.filas.map(f =>
        `<option value="${f.dia}"${f.dia == h.dia ? ' selected' : ''}>` +
        `${f.dia}</option>`).join('');
  } else if (d.nivel !== 'hora' && d.nivel !== 'crudos') {
    selDia.disabled = true;
    selDia.innerHTML = '<option value="">D&iacute;a</option>';
  }

  if (btnCrudos) {
    btnCrudos.disabled = !(h.anio && h.mes && h.dia);
    btnCrudos.textContent = h.crudos ? 'Por hora' : 'Datos crudos';
    if (h.crudos) btnCrudos.title = 'Vuelve a las estadisticas por hora';
    else btnCrudos.title = 'Lecturas de 5 min de ese dia';
  }
}

// "T m&iacute;n" -> "T m\u00edn" (los titulos de columna llevan entidades HTML).
function textoPlano(html) {
  return new DOMParser().parseFromString(html, 'text/html').body.textContent;
}

function exportarHistorialCsv(bloque) {
  const h = bloque._hist;
  if (!h.filas || !h.filas.length) return;
  const cols = h.nivel === 'crudos' ? COLS_CRUDOS : COLS_HIST;
  // Separador ';' y BOM: Excel en es-CO lo abre bien con doble clic.
  // Los decimales van con coma, como los espera Excel en es-CO.
  const conNota = h.filas.some(f => f.lluvia_sospechosa);
  const celda = v => (v === null || v === undefined) ? ''
    : typeof v === 'number' ? String(v).replace('.', ',') : v;
  const titulos = cols.map(c => textoPlano(c.t));
  if (conNota) titulos.push('Nota');
  const lineas = [titulos.join(';')];
  for (const f of h.filas) {
    const valores = cols.map(c => celda(f[c.k]));
    if (conNota) {
      valores.push(f.lluvia_sospechosa ? 'lluvia sospechosa excluida' : '');
    }
    lineas.push(valores.join(';'));
  }
  const blob = new Blob(['\uFEFF' + lineas.join('\r\n')],
    { type: 'text/csv;charset=utf-8' });
  const a = document.createElement('a');
  const est = bloque.dataset.estacion;
  const nombre = h.nivel === 'crudos'
    ? `estacion-${est}-crudos-${h.anio}-${h.mes}-${h.dia}.csv`
    : `estacion-${est}-historial-${h.nivel}.csv`;
  a.href = URL.createObjectURL(blob);
  a.download = nombre;
  a.click();
  URL.revokeObjectURL(a.href);
}

/* ---------- grafica del historial (canvas puro, como la de 24 h) ---------- */

// Como se dibuja cada variable segun el nivel agregado:
//   banda   : temperatura, area entre t_min y t_max + linea de t_avg
//   barras  : lluvia acumulada por cubo
//   linea   : promedio simple con relleno
//   linea2  : promedio solido + maximo punteado
const ESTILOS_HIST = {
  temperatura: { titulo: 'Temperatura (\u00b0C)', v: '--v-temp', tipo: 'banda',
    campos: ['t_min', 't_avg', 't_max'],
    leyenda: [['promedio', 'linea'], ['rango m\u00edn\u2013m\u00e1x', 'banda']] },
  lluvia: { titulo: 'Lluvia (mm)', v: '--v-lluvia', tipo: 'barras',
    campos: ['lluvia'], leyenda: [['total del per\u00edodo', 'linea']] },
  humedad: { titulo: 'Humedad promedio (%)', v: '--v-hum', tipo: 'linea',
    campos: ['h_avg'], leyenda: [['promedio', 'linea']] },
  presion: { titulo: 'Presi\u00f3n promedio (hPa)', v: '--v-presion', tipo: 'linea',
    campos: ['p_avg'], leyenda: [['promedio', 'linea']] },
  viento: { titulo: 'Viento (m/s)', v: '--v-viento', tipo: 'linea2',
    campos: ['v_avg', 'v_max'],
    leyenda: [['promedio', 'linea'], ['m\u00e1ximo', 'maximo']] },
  radiacion: { titulo: 'Radiaci\u00f3n (W/m\u00b2)', v: '--v-rad', tipo: 'linea2',
    campos: ['r_avg', 'r_max'],
    leyenda: [['promedio', 'linea'], ['m\u00e1ximo', 'maximo']] },
};

// En el nivel de datos crudos cada variable es su campo de 5 min.
const CAMPOS_HIST_CRUDOS = {
  temperatura: 'temperatura', lluvia: 'precipitacion',
  humedad: 'humedad_relativa', presion: 'presion_barometrica',
  viento: 'velocidad_viento', radiacion: 'radiacion_solar',
};

function descripcionPeriodoHistorial(h) {
  if (h.nivel === 'anio') return 'por a\u00f1o';
  if (h.nivel === 'mes') return `${h.anio} por mes`;
  if (h.nivel === 'dia') return `${MESES_HIST[h.mes - 1]} ${h.anio} por d\u00eda`;
  if (h.nivel === 'hora') return `${h.dia} ${MESES_HIST[h.mes - 1]} ${h.anio} por hora`;
  return `${h.dia} ${MESES_HIST[h.mes - 1]} ${h.anio} \u00b7 datos de 5 min`;
}

// Avisa que periodos no tienen (o tienen incompleta) la variable elegida.
function renderAvisosHistorial(bloque) {
  const el = bloque.querySelector('.js-hist-avisos');
  if (!el) return;
  const h = bloque._hist;
  const textos = [];
  const revisar = (filas, avisos, pre) => {
    if (h.var === 'lluvia') textos.push(...(avisos || []).map(a => pre + a));
    if (h.nivel === 'crudos') return;
    const campo = CAMPOS_HIST_CRUDOS[h.var];
    const pct = f => (f.faltan && f.faltan[campo]) || 0;
    const vacios = filas.filter(f => pct(f) === 100).map(f => f.etiqueta);
    const parciales = filas.filter(f => pct(f) > 0 && pct(f) < 100)
      .map(f => `${f.etiqueta} (falta ${pct(f)} %)`);
    if (vacios.length) {
      textos.push(pre + 'Datos no suministrados: ' + vacios.join(', ') + '.');
    }
    if (parciales.length) {
      textos.push(pre + 'Datos incompletos: ' + parciales.join(', ') + '.');
    }
  };
  const otra = otraDe(h);
  revisar(h.filas, h.avisos, otra ? bloque.dataset.nombre + ' \u2014 ' : '');
  if (otra) {
    const pre = otra.nombre + ' \u2014 ';
    revisar(otra.filas, otra.avisos, pre);
    const sin = h.filas.filter((f, i) => !otra.pares[i]).map(f => f.etiqueta);
    if (h.nivel !== 'crudos' && sin.length) {
      textos.push(pre + 'Sin lecturas en: ' + sin.join(', ') + '.');
    }
    if (otra.sobran.length) {
      textos.push(pre + `Tiene datos de ${otra.sobran.join(', ')} que ` +
        `${bloque.dataset.nombre} no tiene; no salen en la gr\u00e1fica.`);
    }
  } else if (h.otra) {
    textos.push('No se pudieron cargar los datos de la otra estaci\u00f3n.');
  }
  el.replaceChildren(...textos.map(t => {
    const div = document.createElement('div');
    div.className = 'aviso';
    div.textContent = t;
    return div;
  }));
}

function renderGraficaHistorial(bloque) {
  const h = bloque._hist;
  const lienzo = bloque.querySelector('.js-hist-lienzo');
  if (!lienzo || !h) return;
  const titulo = bloque.querySelector('.js-hist-titulo-grafica');
  const leyenda = bloque.querySelector('.js-hist-leyenda');
  const base = ESTILOS_HIST[h.var] || ESTILOS_HIST.temperatura;
  const estilo = { ...base, color: tinta(base.v) };
  const colores = { linea: estilo.color, banda: conAlfa(estilo.color, 0.2),
                    maximo: tinta('--texto-suave') };

  let etiquetas, series;
  if (h.nivel === 'crudos') {
    const campo = CAMPOS_HIST_CRUDOS[h.var];
    etiquetas = h.filas.map(f => (f.t || '').slice(11, 16));
    series = [h.filas.map(f => f[campo])];
  } else {
    // Etiquetas cortas por nivel: "2004" | "sep" | "15" | "14:00".
    etiquetas = h.filas.map(f =>
      h.nivel === 'anio' ? String(f.anio) :
      h.nivel === 'mes' ? MESES_HIST[f.mes - 1] :
      h.nivel === 'dia' ? String(f.dia) : f.hora);
    series = estilo.campos.map(c => h.filas.map(f => f[c]));
  }
  // La otra estacion: solo su promedio (o su total de lluvia).
  const otra = otraDe(h);
  const campoOtra = h.nivel === 'crudos' ? CAMPOS_HIST_CRUDOS[h.var]
    : estilo.campos.find(c => !/_(min|max)$/.test(c));
  const serieOtra = otra && otra.pares.map(f => (f ? f[campoOtra] : null));

  if (titulo) {
    titulo.innerHTML = `${estilo.titulo} &mdash; ${bloque.dataset.nombre}` +
      `${otra ? ' y ' + otra.nombre : ''}, ` +
      descripcionPeriodoHistorial(h);
  }
  if (leyenda) {
    // Al comparar, el maximo punteado se quita: se confundiria con la otra.
    leyenda.innerHTML = estilo.leyenda
      .filter(([, col]) => !(otra && col === 'maximo'))
      .map(([txt, col]) => `<span class="hist-leyenda-item">` +
        `<i style="background:${colores[col]}"></i>` +
        `${otra ? bloque.dataset.nombre + ', ' : ''}${txt}</span>`)
      .join('') + (otra ? `<span class="hist-leyenda-item">` +
        (estilo.tipo === 'barras' ? `<i style="background:${colorComparacion()}"></i>`
          : '<i class="punteada"></i>') +
        `${otra.nombre}, ${estilo.leyenda[0][0]}</span>` : '');
  }
  dibujarGraficaHistorial(lienzo, etiquetas, series, estilo, serieOtra);
  renderAvisosHistorial(bloque);
  pintarEleccionHistorial(bloque);
}

function trazarLineaHistorial(ctx, x, y, valores, n, color, ancho, punteada) {
  ctx.save();
  if (punteada) ctx.setLineDash([4, 4]);
  ctx.beginPath();
  let primero = true;
  for (let i = 0; i < n; i++) {
    const v = valores[i];
    if (v === null || v === undefined) { primero = true; continue; }  // hueco
    if (primero) { ctx.moveTo(x(i), y(v)); primero = false; }
    else { ctx.lineTo(x(i), y(v)); }
  }
  ctx.strokeStyle = color;
  ctx.lineWidth = ancho;
  ctx.lineJoin = 'round';
  ctx.stroke();
  ctx.restore();
}

function dibujarGraficaHistorial(lienzo, etiquetas, series, estilo, otra) {
  const ctx = lienzo.getContext('2d');
  const dpr = window.devicePixelRatio || 1;
  const ancho = lienzo.clientWidth;
  const alto = lienzo.clientHeight;
  lienzo.width = Math.max(1, Math.floor(ancho * dpr));
  lienzo.height = Math.max(1, Math.floor(alto * dpr));
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, ancho, alto);
  lienzo._hist = null;                         // geometria para el clic
  if (ancho === 0 || alto === 0) return;       // panel oculto

  ctx.font = '12px "Segoe UI", system-ui, sans-serif';
  const n = etiquetas.length;
  const margen = { arriba: 16, derecha: 14, abajo: 34, izquierda: 56 };
  const w = ancho - margen.izquierda - margen.derecha;
  const h = alto - margen.arriba - margen.abajo;

  const sinDatos = texto => {
    ctx.fillStyle = tinta('--texto-suave');
    ctx.textAlign = 'center';
    ctx.fillText(texto, ancho / 2, alto / 2);
  };
  if (!n) { sinDatos('sin lecturas en este per\u00edodo'); return; }

  const visibles = otra && estilo.tipo === 'linea2' ? [series[0], otra]
    : [...series, otra || []];
  const presentes = visibles.flat().filter(hayValor);
  if (!presentes.length) { sinDatos('sin datos de ' + estilo.titulo); return; }

  let vmin = Math.min(...presentes);
  let vmax = Math.max(...presentes);
  const desdeCero = estilo.tipo === 'barras';               // barras nacen en 0
  if (desdeCero) { vmin = 0; vmax = vmax || 1; }
  if (vmin === vmax) { vmin -= 1; vmax += 1; }
  const pad = (vmax - vmin) * 0.1;
  if (!desdeCero) vmin -= pad;
  vmax += pad;
  if (estilo.v === '--v-hum') vmax = Math.min(vmax, 100);

  // Las barras van centradas en su franja para no tapar el eje.
  const x = i => margen.izquierda + (n === 1 ? w / 2
    : desdeCero ? ((i + 0.5) / n) * w : (i / (n - 1)) * w);
  const y = v => margen.arriba + (1 - (v - vmin) / (vmax - vmin)) * h;

  lienzo._hist = { n, x, arriba: margen.arriba, alto: h, ancho };

  // Rejilla horizontal + eje Y (igual que la grafica de 24 h)
  ctx.strokeStyle = tinta('--rejilla');
  ctx.lineWidth = 1;
  ctx.fillStyle = tinta('--texto-suave');
  ctx.textAlign = 'right';
  ctx.textBaseline = 'middle';
  for (let i = 0; i <= 4; i++) {
    const valor = vmin + ((vmax - vmin) * i) / 4;
    const py = y(valor);
    ctx.beginPath();
    ctx.moveTo(margen.izquierda, py);
    ctx.lineTo(margen.izquierda + w, py);
    ctx.stroke();
    const dec = Math.abs(vmax - vmin) < 5 ? 1 : 0;
    ctx.fillText(formatear(valor, dec), margen.izquierda - 8, py);
  }

  // Eje X: hasta 14 etiquetas, o menos si no caben (celular)
  ctx.textAlign = 'center';
  ctx.textBaseline = 'top';
  const caben = Math.max(2, Math.min(14, Math.floor(w / 48)));
  const paso = Math.max(1, Math.ceil(n / caben));
  for (let i = 0; i < n; i += paso) {
    ctx.fillText(etiquetas[i], x(i), margen.arriba + h + 8);
  }

  if (estilo.tipo === 'barras') {
    const grupos = otra ? 2 : 1;
    const anchoBarra = Math.max(1.5, (w / n) * 0.72 / grupos);
    const y0 = Math.max(margen.arriba, Math.min(margen.arriba + h, y(0)));
    [[series[0], estilo.color], [otra || [], colorComparacion()]].forEach(([vals, color], k) => {
      ctx.fillStyle = color;
      vals.forEach((v, i) => {
        if (!hayValor(v)) return;
        const py = y(v);
        barraRedonda(ctx, x(i) + (k - grupos / 2) * anchoBarra, Math.min(py, y0),
          anchoBarra, Math.abs(y0 - py));
      });
    });
    return;
  }

  if (otra) trazarLineaHistorial(ctx, x, y, otra, n, colorComparacion(), 1.5, true);

  if (estilo.tipo === 'banda' && series.length === 3) {
    const [mins, , maxs] = series;
    // Banda min-max: recorre el maximo hacia adelante y el minimo hacia atras.
    ctx.beginPath();
    let started = false;
    for (let i = 0; i < n; i++) {
      const v = maxs[i];
      if (v === null || v === undefined) continue;
      if (!started) { ctx.moveTo(x(i), y(v)); started = true; }
      else ctx.lineTo(x(i), y(v));
    }
    if (!started) return;                    // solo hay datos de la otra
    for (let i = n - 1; i >= 0; i--) {
      const v = mins[i];
      if (v === null || v === undefined) continue;
      ctx.lineTo(x(i), y(v));
    }
    ctx.closePath();
    ctx.fillStyle = conAlfa(estilo.color, 0.16);
    ctx.fill();
    trazarLineaHistorial(ctx, x, y, series[1], n, estilo.color, 2, false);
    return;
  }

  if (estilo.tipo === 'linea2') {
    if (!otra) trazarLineaHistorial(ctx, x, y, series[1], n, tinta('--texto-suave'), 1.5, true);
    trazarLineaHistorial(ctx, x, y, series[0], n, estilo.color, 2, false);
    return;
  }

  // linea simple con relleno bajo la curva
  const vals = series[0];
  let firstX = null, lastX = null;
  ctx.beginPath();
  let primero = true;
  for (let i = 0; i < n; i++) {
    const v = vals[i];
    if (v === null || v === undefined) continue;
    const px = x(i), py = y(v);
    if (firstX === null) firstX = px;
    lastX = px;
    if (primero) { ctx.moveTo(px, py); primero = false; }
    else ctx.lineTo(px, py);
  }
  if (firstX === null) return;               // solo hay datos de la otra
  ctx.lineTo(lastX, margen.arriba + h);
  ctx.lineTo(firstX, margen.arriba + h);
  ctx.closePath();
  const grad = ctx.createLinearGradient(0, margen.arriba, 0, margen.arriba + h);
  grad.addColorStop(0, conAlfa(estilo.color, 0.22));
  grad.addColorStop(1, conAlfa(estilo.color, 0));
  ctx.fillStyle = grad;
  ctx.fill();
  trazarLineaHistorial(ctx, x, y, vals, n, estilo.color, 2, false);
}

/* ---------- numeros del historial al pasar el cursor o hacer clic ---------- */

// Texto con unidad; "sin dato" cuando la estacion no lo suministro.
function conUnidad(valor, dec, unidad) {
  return (valor === null || valor === undefined)
    ? 'sin dato' : `${formatear(valor, dec)} ${unidad}`;
}

// [nombre, texto, variable] de todos los numeros de una fila del historial.
function numerosHistorial(fila, nivel) {
  if (nivel === 'crudos') {
    const dir = fila.direccion_viento;
    return [
      ['Temperatura', conUnidad(fila.temperatura, 1, '\u00b0C'), 'temperatura'],
      ['Humedad', conUnidad(fila.humedad_relativa, 0, '%'), 'humedad'],
      ['Lluvia', conUnidad(fila.precipitacion, 1, 'mm'), 'lluvia'],
      ['Presi\u00f3n', conUnidad(fila.presion_barometrica, 1, 'hPa'), 'presion'],
      ['Viento', conUnidad(fila.velocidad_viento, 1, 'm/s'), 'viento'],
      ['Direcci\u00f3n del viento',
        `${conUnidad(dir, 0, '\u00b0').replace(' \u00b0', '\u00b0')} ${rosaDeLosVientos(dir) && '(' + rosaDeLosVientos(dir) + ')'}`.trim(), ''],
      ['Radiaci\u00f3n', conUnidad(fila.radiacion_solar, 0, 'W/m\u00b2'), 'radiacion'],
    ];
  }
  const nota = fila.lluvia_sospechosa ? ' * (sospechosa excluida)' : '';
  return [
    ['Temperatura m\u00ednima', conUnidad(fila.t_min, 1, '\u00b0C'), 'temperatura'],
    ['Temperatura promedio', conUnidad(fila.t_avg, 1, '\u00b0C'), 'temperatura'],
    ['Temperatura m\u00e1xima', conUnidad(fila.t_max, 1, '\u00b0C'), 'temperatura'],
    ['Lluvia total', conUnidad(fila.lluvia, 1, 'mm') + nota, 'lluvia'],
    ['Humedad promedio', conUnidad(fila.h_avg, 0, '%'), 'humedad'],
    ['Presi\u00f3n promedio', conUnidad(fila.p_avg, 1, 'hPa'), 'presion'],
    ['Viento promedio', conUnidad(fila.v_avg, 1, 'm/s'), 'viento'],
    ['Viento m\u00e1ximo', conUnidad(fila.v_max, 1, 'm/s'), 'viento'],
    ['Radiaci\u00f3n promedio', conUnidad(fila.r_avg, 0, 'W/m\u00b2'), 'radiacion'],
    ['Radiaci\u00f3n m\u00e1xima', conUnidad(fila.r_max, 0, 'W/m\u00b2'), 'radiacion'],
    ['Lecturas', formatear(fila.n, 0), ''],
  ];
}

// Los numeros de la fila i; al comparar, "La Nubia / Palogrande".
function numerosComparados(h, i) {
  const propios = numerosHistorial(h.filas[i], h.nivel);
  const otra = otraDe(h);
  if (!otra) return propios;
  const ajenos = numerosHistorial(otra.pares[i] || {}, h.nivel);
  return propios.map(([nombre, texto, variable], k) =>
    [nombre, `${texto} / ${ajenos[k][1]}`, variable]);
}

function etiquetaFilaHistorial(h, i) {
  const fila = h.filas[i];
  const dia = () => `${h.dia} ${MESES_HIST[h.mes - 1]} ${h.anio}`;
  if (h.nivel === 'crudos') return `${dia()}, ${(fila.t || '').slice(11, 16)}`;
  if (h.nivel === 'hora') return `${dia()}, ${fila.etiqueta}`;
  return fila.etiqueta;
}

// Linea vertical y globo con los numeros de la variable de la grafica.
function mostrarGloboHistorial(bloque, i) {
  const h = bloque._hist;
  const lienzo = bloque.querySelector('.js-hist-lienzo');
  const fila = hayValor(i) ? h.filas[i] : null;
  if (!fila) { colocarGlobo(lienzo, null, null); return; }
  const otra = otraDe(h);
  colocarGlobo(lienzo, lienzo._hist, i, etiquetaFilaHistorial(h, i) +
    (otra ? ` \u00b7 ${bloque.dataset.nombre} / ${otra.nombre}` : ''),
    numerosComparados(h, i)
      .filter(([, , variable]) => variable === h.var)
      .map(([nombre, texto]) => `${nombre}: ${texto}`));
}

// Panel con todos los numeros de la fila elegida + fila marcada en la tabla.
function pintarEleccionHistorial(bloque) {
  const h = bloque._hist;
  const detalle = bloque.querySelector('.js-hist-detalle');
  const i = h.elegida;
  bloque.querySelectorAll('.js-hist-tabla tbody tr').forEach((tr, k) =>
    tr.classList.toggle('elegida', k === i));
  mostrarGloboHistorial(bloque, i);

  const fila = hayValor(i) ? h.filas[i] : null;
  pintarPanelNumeros(detalle,
    fila && `${bloque.dataset.nombre}${otraDe(h) ? ' / ' + otraDe(h).nombre : ''} \u00b7 ` +
      etiquetaFilaHistorial(h, i),
    fila && numerosComparados(h, i),
    'Haz clic en la gr\u00e1fica o en una fila de la tabla para ver todos sus n\u00fameros.',
    () => elegirFilaHistorial(bloque, null));
}

function elegirFilaHistorial(bloque, i) {
  bloque._hist.elegida = i;
  pintarEleccionHistorial(bloque);
}

function initClicHistorial(bloque) {
  const lienzo = bloque.querySelector('.js-hist-lienzo');
  const tabla = bloque.querySelector('.js-hist-tabla');
  initCursorGrafica(lienzo, {
    geometria: () => lienzo._hist,
    mostrar: i => mostrarGloboHistorial(bloque, i),
    elegir: i => elegirFilaHistorial(bloque, i),
    elegido: () => bloque._hist.elegida ?? null,
  });
  tabla.addEventListener('click', ev => {
    const tr = ev.target.closest('tbody tr');
    if (tr) elegirFilaHistorial(bloque, tr.sectionRowIndex);
  });
}

/* ---------- arranque ---------- */

document.addEventListener('DOMContentLoaded', () => {
  iniciarMapa();

  document.querySelectorAll('.pestana').forEach(p => {
    p.addEventListener('click', () => mostrarEstacion(p.dataset.pestana));
  });

  // Pronostico (Open-Meteo): independiente de la API propia: si el servidor
  // local esta caido pero hay internet, estas tarjetas aun se llenan.
  document.querySelectorAll('.estacion-bloque').forEach(cargarPronostico);

  // Menu: Graficas e Historial dependen de la estacion que se este viendo.
  const irA = destino => {
    const panel = document.querySelector('.estacion-bloque:not(.oculto)');
    const el = (panel && panel.querySelector(`[data-zona="${destino}"]`)) ||
      document.getElementById(destino);
    if (el) el.scrollIntoView({ block: 'start' });
    document.querySelectorAll('.menu-item').forEach(m =>
      m.classList.toggle('activo', m.dataset.ir === destino));
  };
  document.querySelectorAll('.menu-item[data-ir]').forEach(item =>
    item.addEventListener('click', ev => { ev.preventDefault(); irA(item.dataset.ir); }));
  if (location.hash) irA(location.hash.slice(1));   // enlaces desde LUNA

  document.querySelectorAll('.estacion-bloque').forEach(bloque => {
    initGraficaSerie(bloque);
    cargarContexto(bloque);
    initHistorial(bloque);
  });

  refrescar();
  setInterval(refrescar, REFRESCO_MS);

  const redibujar = () => document.querySelectorAll('.estacion-bloque').forEach(bloque => {
    pintarMinis(bloque);
    pintarSerie(bloque);
    if (bloque._hist) renderGraficaHistorial(bloque);
  });
  document.addEventListener('cambio-tema', redibujar);
  // Al cambiar el tamano de la ventana se redibuja con las nuevas medidas.
  let temporizador = null;
  window.addEventListener('resize', () => {
    clearTimeout(temporizador);
    temporizador = setTimeout(redibujar, 200);
  });
});
