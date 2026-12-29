/* Panel de una consola Ambient (LUNA). JS puro, sin dependencias. */
(function () {
'use strict';

const { consola: ID, nombre: CONSOLA, lugar: LUGAR } = document.body.dataset;
const ZONA = 'America/Bogota';
const $ = (id) => document.getElementById(id);
const api = (ruta, extra) => `/api/v1/ambient/${ruta}/?` +
  new URLSearchParams({ consola: ID, ...extra });

async function pedir(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error('HTTP ' + r.status);
  return r.json();
}

// ---------- Utilidades ----------
function nodo(etq, clase, ...hijos) {
  const n = document.createElement(etq);
  if (clase) n.className = clase;
  n.append(...hijos.filter((h) => h != null));
  return n;
}
const num = (v, dec = 1) => v == null ? '--' : Number(v).toLocaleString('es-CO',
  { minimumFractionDigits: dec, maximumFractionDigits: dec });
const con = (v, dec, u) => v == null ? '--' : num(v, dec) + ' ' + u;
const kmh = (ms) => ms == null ? null : ms * 3.6;
const fecha = (iso, op) => new Date(iso).toLocaleString('es-CO',
  { timeZone: ZONA, ...op });
const hora = (iso) => fecha(iso, { hour: 'numeric', minute: '2-digit' });
// "2026-10-16" es un dia, no un instante: a mediodia no cambia de fecha.
const diaCorto = (d) => fecha(d + 'T12:00:00-05:00', { day: 'numeric', month: 'short' });

function hace(seg) {
  const min = Math.round(seg / 60);
  if (seg < 90) return 'hace un momento';
  if (min < 60) return `hace ${min} minutos`;
  const h = Math.round(min / 60);
  if (h < 48) return h === 1 ? 'hace 1 hora' : `hace ${h} horas`;
  return `hace ${Math.round(h / 24)} días`;
}

// ---------- Estado de la conexion ----------
const ESTADOS = {
  reporte: ['vivo', 'En vivo'],
  copia: ['vivo', 'Enviando datos'],
  red: ['viejo', 'Encendida, sin enviar datos'],
  'sin-red': ['muerto', 'Desconectada'],
  desconocido: ['muerto', 'Desconectada'],
  nunca: ['muerto', 'Sin datos todavía'],
};

function pintarEstado(j) {
  const motivo = j.disponible ? j.motivo : 'nunca';
  const [clase, texto] = ESTADOS[motivo] || ESTADOS.desconocido;
  $('estado-punto').className = 'punto ' + clase;
  if ($('estado').textContent !== texto) $('estado').textContent = texto;
  const aviso = $('aviso');
  aviso.hidden = motivo === 'reporte' || motivo === 'copia';
  if (motivo === 'nunca') {
    $('aviso-titulo').textContent = `${CONSOLA} todavía no ha enviado datos`;
    $('aviso-texto').textContent = 'Cuando se conecte, sus lecturas aparecerán aquí.';
    return;
  }
  $('aviso-titulo').textContent = motivo === 'red'
    ? `${CONSOLA} responde en la red, pero no está enviando lecturas`
    : `${CONSOLA} está desconectada`;
  $('aviso-texto').textContent =
    `Su última lectura es del ${fecha(j.timestamp, { dateStyle: 'full' })} a las ` +
    `${hora(j.timestamp)} (${hace(j.hace_seg)}). Los sensores y gráficas de abajo ` +
    'son de ese momento, no del clima de hoy.';
}

// ---------- Sensores ----------
const COLOR = {
  temp: '--v-temp', hum: '--v-hum', viento: '--v-viento', lluvia: '--v-lluvia',
  sol: '--v-rad', presion: '--v-presion', interior: '--v-interior', uv: '--v-uv',
};
/** Color del tema actual (claro u oscuro), definido en base.css. */
const tinta = (nombre) =>
  getComputedStyle(document.documentElement).getPropertyValue(nombre).trim();
const NOMBRES = {
  presion_barometrica: 'presión relativa', presion_absoluta: 'presión absoluta',
  temperatura_interior: 'temperatura interior', humedad_interior: 'humedad interior',
  indice_uv: 'índice UV', radiacion_solar: 'radiación solar',
  temperatura: 'temperatura', humedad_relativa: 'humedad',
  velocidad_viento: 'viento', racha_viento: 'rachas', lluvia_dia: 'lluvia del día',
};

function tarjeta(titulo, color, valor, dec, unidad, filas, extra) {
  const p = nodo('span', 'punto-color');
  const cifra = nodo('div', 'cifra', num(valor, dec), nodo('small', '', unidad));
  const dl = nodo('dl');
  filas.forEach(([k, v]) => { if (v && v !== '--') dl.append(nodo('dt', '', k), nodo('dd', '', v)); });
  const caja = nodo('article', 'tarjeta', nodo('h3', 'tarjeta-cab', p, titulo),
    extra ? nodo('div', 'viento-fila', cifra, extra) : cifra, dl);
  caja.style.setProperty('--c', `var(${color})`);
  return caja;
}

function brujula(grados, rumbo) {
  const ns = 'http://www.w3.org/2000/svg';
  const crear = (n, at) => {
    const e = document.createElementNS(ns, n);
    Object.entries(at).forEach(([k, v]) => e.setAttribute(k, v)); return e;
  };
  const svg = crear('svg', { viewBox: '0 0 60 60', class: 'brujula', role: 'img',
    'aria-label': `Viene del ${rumbo}` });
  svg.append(crear('circle', { cx: 30, cy: 30, r: 27 }));
  const n = crear('text', { x: 30, y: 13 });
  n.textContent = 'N';
  // La flecha apunta hacia donde va el viento; el rumbo dice de donde viene.
  svg.append(n, crear('path', { d: 'M30 46 L23 24 L30 29 L37 24 Z',
    transform: `rotate(${grados} 30 30)` }));
  return svg;
}

function pintarSensores(j) {
  if (!j.disponible) {
    $('sensores').replaceChildren(nodo('p', 'nota', 'Sin lecturas todavía.'));
    return;
  }
  const d = j.dia || {}, falta = new Set(j.sensores_ausentes);
  const cuando = j.en_vivo ? 'hoy' : 'ese día';
  $('sensores-hora').textContent = j.en_vivo
    ? `Última lectura ${hace(j.hace_seg)}`
    : `Última lectura: ${fecha(j.timestamp, { dateStyle: 'medium', timeStyle: 'short' })}`;
  const lista = [
    tarjeta('Temperatura', COLOR.temp, j.temperatura, 1, '°C', [
      ['Sensación', con(j.sensacion, 1, '°C')],
      [`Máxima ${cuando}`, con(d.temp_max, 1, '°C')],
      [`Mínima ${cuando}`, con(d.temp_min, 1, '°C')]]),
    tarjeta('Humedad', COLOR.hum, j.humedad_relativa, 0, '%', [
      ['Punto de rocío', con(j.rocio, 1, '°C')]]),
    tarjeta('Viento', COLOR.viento, kmh(j.velocidad_viento), 1, 'km/h', [
      ['Viene del', j.rumbo && `${j.rumbo} (${num(j.direccion_viento, 0)}°)`],
      ['Racha', con(kmh(j.racha_viento), 1, 'km/h')],
      [`Racha máxima ${cuando}`, con(kmh(d.racha_max), 1, 'km/h')]],
    j.direccion_viento == null ? null : brujula(j.direccion_viento, j.rumbo)),
    tarjeta('Lluvia del día', COLOR.lluvia, j.lluvia_dia, 1, 'mm', [
      ['Intensidad', j.lluvia_tasa != null && con(j.lluvia_tasa, 1, 'mm/h')],
      ['Semana', con(j.lluvia_semana, 1, 'mm')],
      ['Mes', con(j.lluvia_mes, 1, 'mm')],
      ['Año', con(j.lluvia_anio, 1, 'mm')]]),
    tarjeta('Radiación solar', COLOR.sol, j.radiacion_solar, 0, 'W/m²', [
      ['Índice UV', j.indice_uv != null && `${num(j.indice_uv, 0)} (${j.uv_riesgo})`],
      [`Máxima ${cuando}`, con(d.rad_max, 0, 'W/m²')]]),
  ];
  if (!falta.has('presion_barometrica') || !falta.has('presion_absoluta')) {
    const rel = j.presion_barometrica != null;
    lista.push(tarjeta(rel ? 'Presión a nivel del mar' : 'Presión del lugar', COLOR.presion,
      rel ? j.presion_barometrica : j.presion_absoluta, 1, 'hPa',
      rel ? [['Presión del lugar', j.presion_absoluta != null
        && con(j.presion_absoluta, 1, 'hPa')]] : []));
  }
  if (!falta.has('temperatura_interior')) {
    lista.push(tarjeta('Interior', COLOR.interior, j.temperatura_interior, 1, '°C',
      [['Humedad', con(j.humedad_interior, 0, '%')],
        ['Punto de rocío', con(j.rocio_in, 1, '°C')]]));
  }
  $('sensores').replaceChildren(...lista);
  const sin = [...falta].filter((k) => NOMBRES[k]).map((k) => NOMBRES[k]);
  $('ausentes').hidden = !sin.length;
  $('ausentes').textContent = `${CONSOLA} no ha enviado: ${sin.join(', ')}. ` +
    'No se muestran ni se estiman.';
}

// ---------- Graficas (comparten el cursor) ----------
const GRAFICAS = [
  { k: 'temperatura', t: 'Temperatura', u: '°C', dec: 1, c: COLOR.temp },
  { k: 'humedad_relativa', t: 'Humedad', u: '%', dec: 0, c: COLOR.hum },
  { k: 'velocidad_viento', t: 'Viento', u: 'km/h', dec: 1, c: COLOR.viento, f: 3.6, cero: true,
    extra: { k: 'racha_viento', t: 'racha', f: 3.6 } },
  { k: 'radiacion_solar', t: 'Radiación solar', u: 'W/m²', dec: 0, c: COLOR.sol, cero: true },
  { k: 'indice_uv', t: 'Índice UV', u: '', dec: 1, c: COLOR.uv, cero: true },
  { k: 'lluvia_dia', t: 'Lluvia acumulada del día', u: 'mm', dec: 1, c: COLOR.lluvia, cero: true },
  { k: 'presion_barometrica', t: 'Presión a nivel del mar', u: 'hPa', dec: 1, c: COLOR.presion },
  { k: 'presion_absoluta', t: 'Presión del lugar', u: 'hPa', dec: 1, c: COLOR.presion },
  { k: 'temperatura_interior', t: 'Temperatura interior', u: '°C', dec: 1, c: COLOR.interior },
];
let serie = { puntos: [], dias: [] }, vistas = [], cursor = null, fijado = false;
let tramo = null;          // {dia} | {dias}; null = se elige al cargar
let pedido = 0;

function valorDe(g, p) { return p[g.k] == null ? null : p[g.k] * (g.f || 1); }

/** Marcas "redondas" (1, 2, 5 x 10^n) que cubren el rango. */
function marcas(lo, hi, n) {
  const bruto = (hi - lo) / n, mag = 10 ** Math.floor(Math.log10(bruto));
  const paso = [1, 2, 5, 10].map((m) => m * mag).find((m) => m >= bruto);
  const sal = [];
  for (let v = Math.ceil(lo / paso) * paso; v <= hi + paso * 1e-6; v += paso) sal.push(v);
  return { sal, dec: Math.max(0, -Math.floor(Math.log10(paso))) };
}

function crearGraficas() {
  const con_dato = GRAFICAS.filter((g) => serie.puntos.some((p) => p[g.k] != null));
  vistas = con_dato.map((g) => {
    const punto = nodo('span', 'punto-color');
    punto.style.setProperty('--c', `var(${g.c})`);
    const valor = nodo('span', 'valor'), pie = nodo('div', 'pie');
    const cv = nodo('canvas');
    cv.tabIndex = 0;
    cv.setAttribute('role', 'img');
    cv.setAttribute('aria-label', `Gráfica de ${g.t}. Flechas para recorrerla.`);
    const caja = nodo('article', 'grafica',
      nodo('div', 'grafica-cab', nodo('h3', '', punto, g.t), valor), cv, pie);
    const v = { g, cv, valor, pie, caja };
    cv.addEventListener('pointermove', (e) => { if (!fijado && e.pointerType === 'mouse') mover(v, e); });
    cv.addEventListener('pointerleave', () => { if (!fijado) { cursor = null; dibujarTodo(); } });
    cv.addEventListener('click', (e) => {
      const antes = cursor;
      mover(v, e);
      fijado = !(fijado && antes === cursor);
      if (!fijado) cursor = null;
      dibujarTodo();
    });
    cv.addEventListener('keydown', (e) => {
      const paso = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
      if (e.key === 'Escape') { cursor = null; fijado = false; dibujarTodo(); }
      if (!paso) return;
      e.preventDefault();
      const ult = serie.puntos.length - 1;
      cursor = cursor == null ? ult : Math.min(Math.max(cursor + paso, 0), ult);
      fijado = true;
      dibujarTodo();
    });
    return v;
  });
  $('graficas').replaceChildren(...vistas.map((v) => v.caja));
  if (!vistas.length) {
    $('graficas').append(nodo('p', 'nota', 'No hay lecturas en este periodo.'));
  }
}

function mover(v, e) {
  if (!v.x || !serie.puntos.length) return;
  const px = e.clientX - v.cv.getBoundingClientRect().left;
  let mejor = 0, dist = Infinity;
  serie.puntos.forEach((p, i) => {
    const d = Math.abs(v.x(p.ms) - px);
    if (d < dist) { dist = d; mejor = i; }
  });
  if (mejor !== cursor) { cursor = mejor; dibujarTodo(); }
}

/** Parte los puntos donde falto la consola: un hueco no se une con linea. */
function trozos(g) {
  const limite = Math.max(serie.minutos_por_punto * 2.5, 15) * 60000;
  const sal = [];
  let ant = null;
  serie.puntos.forEach((p) => {
    const y = valorDe(g, p);
    if (y == null) { ant = null; return; }
    if (ant == null || p.ms - ant > limite) sal.push([]);
    sal[sal.length - 1].push([p.ms, y]);
    ant = p.ms;
  });
  return sal;
}

function dibujar(v) {
  const { g, cv } = v, dpr = window.devicePixelRatio || 1;
  const W = cv.clientWidth, H = cv.clientHeight;
  if (!W) return;
  cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
  const c = cv.getContext('2d');
  c.setTransform(dpr, 0, 0, dpr, 0, 0);
  c.font = '12px "Segoe UI", system-ui, sans-serif';
  const color = tinta(g.c), suave = tinta('--texto-suave');

  const extra = g.extra && serie.puntos.some((p) => p[g.extra.k] != null)
    ? { ...g, ...g.extra } : null;
  const propios = serie.puntos.map((p) => valorDe(g, p)).filter((x) => x != null);
  const todos = extra ? propios.concat(
    serie.puntos.map((p) => valorDe(extra, p)).filter((x) => x != null)) : propios;
  let lo = Math.min(...todos), hi = Math.max(...todos);
  if (g.cero) lo = 0;
  if (hi - lo < 1) { hi += g.cero ? 1 : 0.5; if (!g.cero) lo -= 0.5; }
  const aire = (hi - lo) * 0.08;
  hi += aire; if (!g.cero) lo -= aire;

  const { sal: ejeY, dec } = marcas(lo, hi, 4);
  const izq = 12 + Math.max(...ejeY.map((m) => c.measureText(num(m, dec)).width));
  const der = 12, arr = 8, aba = 22;
  const t0 = serie.puntos[0].ms, t1 = serie.puntos[serie.puntos.length - 1].ms;
  const X = (t) => izq + (t1 === t0 ? .5 : (t - t0) / (t1 - t0)) * (W - izq - der);
  const Y = (y) => arr + (hi - y) / (hi - lo) * (H - arr - aba);
  v.x = X;

  c.fillStyle = suave; c.lineWidth = 1; c.textBaseline = 'middle';
  c.strokeStyle = tinta('--rejilla'); c.textAlign = 'right';
  ejeY.forEach((m) => {
    c.beginPath(); c.moveTo(izq, Y(m)); c.lineTo(W - der, Y(m)); c.stroke();
    c.fillText(num(m, dec), izq - 6, Y(m));
  });
  c.textBaseline = 'alphabetic';
  const caben = Math.max(2, Math.floor((W - izq) / 110));
  if (t1 - t0 > 26 * 3600000) {
    // Varios dias: la fecha va en cada medianoche (Bogota es UTC-5 fijo).
    const DIA = 86400000, cinco = 5 * 3600000;
    const paso = Math.ceil((t1 - t0) / DIA / (caben * 1.5)) * DIA;
    c.textAlign = 'center';
    for (let t = Math.ceil((t0 - cinco) / DIA) * DIA + cinco; t <= t1; t += paso) {
      c.beginPath(); c.moveTo(X(t), arr); c.lineTo(X(t), H - aba); c.stroke();
      c.fillText(fecha(t, { day: 'numeric', month: 'short' }), X(t), H - 5);
    }
  } else if (t1 > t0) {
    for (let i = 0; i <= caben; i++) {
      const t = t0 + (t1 - t0) * i / caben;
      c.textAlign = i === 0 ? 'left' : i === caben ? 'right' : 'center';
      c.fillText(hora(t), X(t), H - 5);
    }
  }

  const linea = (def, ancho, guion, trazo) => {
    c.strokeStyle = trazo; c.fillStyle = trazo; c.lineWidth = ancho;
    c.lineJoin = 'round'; c.setLineDash(guion);
    trozos(def).forEach((tr) => {
      c.beginPath();
      if (tr.length === 1) { c.arc(X(tr[0][0]), Y(tr[0][1]), 2.5, 0, 7); c.fill(); return; }
      tr.forEach(([t, y], i) => i ? c.lineTo(X(t), Y(y)) : c.moveTo(X(t), Y(y)));
      c.stroke();
    });
    c.setLineDash([]);
  };
  if (extra) linea(extra, 1.5, [4, 4], suave);
  linea(g, 2, [], color);

  // Encabezado: el valor bajo el cursor o el resumen del periodo.
  const p = cursor == null ? null : serie.puntos[cursor];
  const u = g.u ? ' ' + g.u : '';
  if (p) {
    c.strokeStyle = suave; c.lineWidth = 1;
    c.beginPath(); c.moveTo(X(p.ms), arr); c.lineTo(X(p.ms), H - aba); c.stroke();
    const y = valorDe(g, p);
    if (y != null) {
      c.beginPath(); c.arc(X(p.ms), Y(y), 5, 0, 7);
      c.fillStyle = color; c.fill(); c.lineWidth = 2; c.strokeStyle = tinta('--panel'); c.stroke();
    }
    v.valor.textContent = y == null ? 'sin dato' : num(y, g.dec) + u;
  } else {
    v.valor.textContent = '';
  }
  const media = propios.reduce((a, b) => a + b, 0) / propios.length;
  let pie = g.k === 'lluvia_dia' ? `Máximo ${num(Math.max(...propios), g.dec)}${u}`
    : `Mín ${num(Math.min(...propios), g.dec)} · Prom ${num(media, g.dec)} · ` +
      `Máx ${num(Math.max(...propios), g.dec)}${u}`;
  if (extra) {
    const r = p ? valorDe(extra, p) : Math.max(...todos);
    pie += p ? ` · Racha (punteada): ${con(r, g.dec, g.u)}`
      : ` · Racha máxima (punteada): ${con(r, g.dec, g.u)}`;
  }
  v.pie.textContent = pie;
}

function dibujarTodo() {
  vistas.forEach(dibujar);
  const p = cursor == null ? null : serie.puntos[cursor];
  const l = $('lectura');
  if (!vistas.length) { l.textContent = ''; return; }
  if (!p) {
    l.textContent = 'Toca o haz clic en una gráfica para ver los números de ese momento en todas.';
    return;
  }
  l.replaceChildren(nodo('b', '', fecha(p.t, { weekday: 'long', day: 'numeric',
    month: 'long', hour: 'numeric', minute: '2-digit' })),
  ` · ${p.n === 1 ? '1 lectura' : p.n + ' lecturas'} en ${serie.minutos_por_punto} minutos` +
    (fijado ? ' · toca de nuevo el mismo punto para soltar' : ''));
}

function pintarTabla() {
  const cols = vistas.flatMap((v) => v.g.extra
    ? [v.g, { ...v.g, ...v.g.extra, t: 'Racha' }] : [v.g]);
  const cab = nodo('tr', '', nodo('th', '', 'Hora'),
    ...cols.map((g) => nodo('th', '', g.t + (g.u ? ` (${g.u})` : ''))));
  const filas = serie.puntos.slice().reverse().map((p) => nodo('tr', '',
    nodo('td', '', fecha(p.t, { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })),
    ...cols.map((g) => nodo('td', '', num(valorDe(g, p), g.dec)))));
  $('tabla').replaceChildren(nodo('thead', '', cab), nodo('tbody', '', ...filas));
}

function pintarTramos() {
  const opciones = serie.dias.slice(-5).map((d) => [{ dia: d.dia }, diaCorto(d.dia)]);
  opciones.push([{ dias: 7 }, 'Últimos 7 días'], [{ dias: 30 }, 'Últimos 30 días']);
  $('tramos').replaceChildren(...opciones.map(([t, texto]) => {
    const b = nodo('button', '', texto);
    b.type = 'button';
    b.setAttribute('aria-pressed', JSON.stringify(t) === JSON.stringify(tramo));
    b.addEventListener('click', () => { tramo = t; cargarSerie(true); });
    return b;
  }));
}

async function cargarSerie(nuevo) {
  const mio = ++pedido;
  if (nuevo) { cursor = null; fijado = false; pintarTramos(); }
  let j;
  try {
    j = await pedir(api('serie', tramo || {}));
    // Al abrir se muestra el ultimo dia con datos, sea cual sea.
    if (!tramo && j.dias.length) {
      tramo = { dia: j.dias[j.dias.length - 1].dia };
      j = await pedir(api('serie', tramo));
    }
  } catch (e) {
    if (mio === pedido && nuevo) {
      $('lectura').textContent = 'No se pudieron cargar las lecturas. Intenta de nuevo en un momento.';
    }
    return;
  }
  if (mio !== pedido) return;          // ya se pidio otro periodo
  const t = cursor == null ? null : serie.puntos[cursor].t;
  serie = j;
  serie.puntos.forEach((p) => { p.ms = Date.parse(p.t); });
  if (t) {
    const i = serie.puntos.findIndex((p) => p.t === t);
    cursor = i < 0 ? null : i;
    if (i < 0) fijado = false;
  }
  pintarTramos();
  // Recrear solo si cambian las variables: asi no se pierde el foco.
  const claves = GRAFICAS.filter((g) => serie.puntos.some((p) => p[g.k] != null))
    .map((g) => g.k).join();
  if (!vistas.length || claves !== vistas.map((v) => v.g.k).join()) crearGraficas();
  dibujarTodo();
  pintarTabla();
  $('csv').href = api('csv', tramo || {});
  $('excel').href = api('excel', tramo || {});
  const hayHueco = vistas.some((v) => trozos(v.g).length > 1);
  $('nota-huecos').hidden = !hayHueco;
  $('nota-huecos').textContent = `Donde la línea se corta, ${CONSOLA} no estaba enviando datos. Esos ratos no se rellenan.`;
}

// ---------- Ahora en Manizales (Open-Meteo) ----------
let enVivo = false, clima = null;

/** Escena del cielo a partir del codigo WMO. */
function escenaDe(cod) {
  if (cod == null) return 'standby';
  if (cod >= 51) return 'lluvia';
  return cod >= 3 ? 'nublado' : 'despejado';
}

function pintarCielo(ultima) {
  if (!window.AmbientCielo) return;
  // El cielo sale de LUNA solo si esta en vivo; si no, del pronostico.
  if (enVivo) window.AmbientCielo.actualizar(ultima);
  else if (clima) {
    window.AmbientCielo.poner(escenaDe(clima.codigo), clima.de_dia ? 'dia' : 'noche');
  }
}

function tira(datos, celda) {
  return nodo('div', 'tira', ...datos.map((d) => nodo('div', '', ...celda(d))));
}

async function cargarPronostico() {
  const caja = $('ahora'), detalle = $('pronostico');
  let j = null;
  try { j = await pedir(api('pronostico')); } catch (e) { /* se avisa abajo */ }
  if (!j || !j.ok) {
    if (!clima) {
      caja.textContent = 'No hay conexión con Open-Meteo. Se reintenta solo.';
      detalle.textContent = caja.textContent;
    }
    return;
  }
  clima = j.actual;
  const a = j.actual;
  const lluvia = (p) => nodo('div', 'p', p == null ? '--' : `Lluvia ${num(p, 0)} %`);
  caja.replaceChildren(
    nodo('h2', '', `${LUGAR} ahora, según Open-Meteo`),
    nodo('div', 'portada-cielo-ahora', nodo('span', '', a.emoji),
      nodo('span', '', `${num(a.temp, 1)} °C, ${a.texto.toLowerCase()}`)),
    nodo('div', 'portada-datos',
      nodo('span', '', `Humedad ${con(a.humedad, 0, '%')}`),
      nodo('span', '', `Viento ${con(a.viento_kmh, 0, 'km/h')}`),
      nodo('span', '', `Anochece ${j.anochece || '--'}`)));
  detalle.className = '';
  detalle.replaceChildren(
    tira(j.horas, (h) => [nodo('div', 'h', h.hora), nodo('div', 'e', h.emoji),
      nodo('b', '', num(h.temp, 0) + '°'), lluvia(h.prob)]),
    tira(j.dias, (d) => [nodo('div', 'h', d.dia), nodo('div', 'e', d.emoji),
      nodo('b', '', num(d.tmax, 0) + '°'), nodo('span', 'm', ' / ' + num(d.tmin, 0) + '°'),
      lluvia(d.prob)]));
  pintarCielo(ultimaVista);
}

// ---------- Prediccion propia ----------
function tablaCalidad(j) {
  const q = j.calidad.lugar_nuevo.temperatura;
  const cob = Object.values(j.calidad.cobertura_rango_pct.temperatura);
  const t = nodo('table', 'prediccion-calidad',
    nodo('caption', '', 'Cuánto se equivoca en promedio la temperatura'),
    nodo('thead', '', nodo('tr', '', nodo('th', '', 'A cuántas horas'),
      nodo('th', '', 'Este modelo'), nodo('th', '', 'Repetir el último dato'))),
    nodo('tbody', '', ...['1', '3', '6'].map((k) => nodo('tr', '',
      nodo('td', '', k === '1' ? '1 hora' : k + ' horas'),
      nodo('td', '', con(q[k].modelo, 1, '°C')),
      nodo('td', '', con(q[k].repetir, 1, '°C'))))));
  const en = j.entrenamiento;
  return [nodo('div', 'tabla-marco', t), nodo('p', 'nota', `Medido con ${num(en.horas_prueba, 0)} horas posteriores a ` +
    `${en.hasta} que el modelo no vio, en una estación distinta de aquella con la que aprendió. ` +
    `La temperatura real cayó dentro del rango entre ${Math.min(...cob)} % y ${Math.max(...cob)} % ` +
    'de las veces. Todavía no se ha podido comprobar con consolas como LUNA: tienen muy pocos datos.')];
}

function pintarPrediccion(j) {
  const caja = $('prediccion');
  caja.className = '';
  if (!j.disponible) {
    const textos = {
      'datos-viejos': `No hay predicción porque ${CONSOLA} no está enviando datos. ` +
        'Necesita una hora de lecturas recientes; vuelve sola cuando se conecte.',
      'pocas-lecturas': 'Faltan lecturas de temperatura, humedad o radiación en la última hora.',
      'sin-datos': `${CONSOLA} todavía no ha enviado lecturas.`,
      'sin-modelo': 'El modelo no está entrenado (python manage.py entrenar_luna).',
    };
    caja.replaceChildren(nodo('p', 'prediccion-aviso', textos[j.motivo] || 'No disponible.'));
  } else {
    const rango = (v, u) => `${num(v.min, 0)} a ${num(v.max, 0)} ${u}`;
    const t = nodo('table', '',
      nodo('thead', '', nodo('tr', '', ...['Hora', 'Temperatura', 'Rango probable',
        'Humedad', 'Lluvia hasta esa hora'].map((x) => nodo('th', '', x)))),
      nodo('tbody', '', ...j.predicciones.map((p) => nodo('tr', '',
        nodo('td', '', hora(p.hora)),
        nodo('td', '', nodo('b', '', con(p.temperatura.valor, 1, '°C'))),
        nodo('td', '', rango(p.temperatura, '°C')),
        nodo('td', '', con(p.humedad_relativa.valor, 0, '%')),
        nodo('td', '', p.prob_lluvia_pct + ' %')))));
    caja.replaceChildren(nodo('div', 'tabla-marco', t));
  }
  if (j.calidad) caja.append(...tablaCalidad(j));
}

async function cargarPrediccion() {
  if (!$('prediccion')) return;      // esta consola usa solo Open-Meteo
  try { pintarPrediccion(await pedir(api('prediccion'))); } catch (e) {
    $('prediccion').textContent = 'No se pudo calcular la predicción.';
  }
}

// ---------- Ciclo ----------
let ultimaVista = null;

function pintarUltima(j) {
  const nueva = ultimaVista && j.timestamp !== ultimaVista.timestamp;
  ultimaVista = j;
  enVivo = !!j.en_vivo;
  pintarEstado(j);
  pintarSensores(j);
  if (j.disponible) {
    $('portada-temp').textContent = num(j.temperatura, 1);
    $('portada-hora').textContent = 'Medido el ' +
      fecha(j.timestamp, { dateStyle: 'long' }) + ' a las ' + hora(j.timestamp);
  }
  pintarCielo(j);
  return nueva;
}

async function refrescar() {
  if (document.hidden) return;
  let j;
  try { j = await pedir(api('ultima')); } catch (e) {
    $('estado-punto').className = 'punto muerto';
    $('estado').textContent = 'Sin conexión con el servidor';
    return;
  }
  if (pintarUltima(j)) {
    // Si llego el primer dato de un dia nuevo, seguir al dia nuevo.
    const ultimoDia = serie.dias.length && serie.dias[serie.dias.length - 1].dia;
    const hoy = j.timestamp.slice(0, 10);
    if (tramo && tramo.dia === ultimoDia && hoy !== ultimoDia) tramo = { dia: hoy };
    cargarSerie(false);
    cargarPrediccion();
  }
}

(async function ciclo() {
  await refrescar();
  // En vivo cada 15 s; desconectada basta con mirar cada 30 s.
  setTimeout(ciclo, enVivo ? 15000 : 30000);
})();

pintarUltima(JSON.parse($('inicial').textContent));
cargarSerie(true);
cargarPronostico();
cargarPrediccion();
setInterval(() => { if (!document.hidden) cargarPronostico(); }, 600000);
document.addEventListener('visibilitychange', () => { if (!document.hidden) refrescar(); });
document.addEventListener('cambio-tema', dibujarTodo);
let espera;
window.addEventListener('resize', () => {
  clearTimeout(espera); espera = setTimeout(dibujarTodo, 120);
});
})();
