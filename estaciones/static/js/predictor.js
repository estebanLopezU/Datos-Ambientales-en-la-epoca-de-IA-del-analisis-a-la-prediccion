/* Predictor IA. JS puro, sin dependencias. */
(function () {
'use strict';

const $ = (id) => document.getElementById(id);
const OP = JSON.parse($('opciones').textContent);
const VARS = {
  temperatura: { txt: 'Temperatura', u: '°C', dec: 1 },
  precipitacion: { txt: 'Lluvia', u: 'mm', dec: 0, cero: true },
  humedad_relativa: { txt: 'Humedad', u: '%', dec: 0 },
  velocidad_viento: { txt: 'Viento', u: 'm/s', dec: 1, cero: true },
  radiacion_solar: { txt: 'Radiación', u: 'W/m²', dec: 0, cero: true },
  lluvia: { txt: 'Lluvia', u: '%', dec: 0, cero: true },
};
const DIAS = ['dom', 'lun', 'mar', 'mié', 'jue', 'vie', 'sáb'];

let tipo = 'anios', variable = 'temperatura', datos = null, turno = 0, geo = null, elegido = null;
const pide = {
  anios: { estacion: '', anio: '' },
  comparar: { estacion: '', anio: '', contra: '' },
  consolas: { consolas: OP.consolas.slice(0, 1).map((c) => c.id) },
};

// ---------- Utilidades ----------
function nodo(etq, clase, ...hijos) {
  const n = document.createElement(etq);
  if (clase) n.className = clase;
  n.append(...hijos.filter((h) => h != null));
  return n;
}
// El "+ 0" evita que un casi cero salga como -0.
const num = (v, dec) => v == null ? '--' : (Number(Number(v).toFixed(dec)) + 0).toLocaleString('es-CO',
  { minimumFractionDigits: dec, maximumFractionDigits: dec });
const conU = (v, x) => v == null ? '--' : `${num(v, x.dec)}\u00a0${x.u}`;
const signo = (v, x) => v == null ? '--' : (v > 0 ? '+' : '') + conU(v, x);
const tinta = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const cuadro = (i, raya) => {
  const s = nodo('span', 'color' + (raya ? ' raya' : ''));
  s.style.setProperty('--c', i < 0 ? 'var(--texto-suave)' : `var(--s${i + 1})`);
  return s;
};
function lista(opciones, valor, alCambiar, etiqueta) {
  const s = nodo('select');
  s.setAttribute('aria-label', etiqueta);
  opciones.forEach(([v, t]) => s.append(new Option(t, v, false, String(v) === String(valor))));
  s.addEventListener('change', () => alCambiar(s.value));
  return s;
}
const deEstacion = (c) => OP.estaciones.find((e) => String(e.codigo) === String(c));
// Las horas vienen sin zona: son las locales de la estacion.
const hora = (t) => {
  const d = new Date(t);
  return `${DIAS[d.getDay()]} ${String(d.getHours()).padStart(2, '0')}:00`;
};

// ---------- Controles ----------
function pintarControles() {
  document.querySelectorAll('#tipos button').forEach((b) =>
    b.setAttribute('aria-pressed', b.dataset.tipo === tipo));
  const q = pide[tipo], caja = $('controles');
  const cambia = (k) => (v) => { q[k] = v; revisar(); pintarControles(); cargar(); };
  if (tipo === 'consolas') {
    if (!OP.consolas.length) { caja.replaceChildren('Todavía no hay consolas con datos.'); return; }
    caja.replaceChildren(...OP.consolas.map((c) => {
      const i = nodo('input');
      i.type = 'checkbox'; i.checked = q.consolas.includes(c.id);
      i.addEventListener('change', () => {
        const nuevas = i.checked ? [...q.consolas, c.id] : q.consolas.filter((x) => x !== c.id);
        if (!nuevas.length || nuevas.length > OP.max_consolas) {
          i.checked = !i.checked;
          $('error').textContent = nuevas.length ? `Se comparan hasta ${OP.max_consolas} consolas.` : 'Deja al menos una consola.';
          return;
        }
        q.consolas = nuevas; cargar();
      });
      return nodo('label', 'casilla', i, c.nombre);
    }), ...(OP.consolas.length > 1 ? [nodo('span', 'nota', 'Marca varias para compararlas.')] : []));
    return;
  }
  const e = deEstacion(q.estacion);
  const hijos = [lista(OP.estaciones.map((x) => [x.codigo, x.nombre]), q.estacion, cambia('estacion'), 'Estación'),
    lista(e.anios.map((a) => [a, a]), q.anio, cambia('anio'), 'Año que se predice')];
  if (tipo === 'comparar') {
    hijos.push(nodo('span', '', 'frente a'), lista(opcionesContra(e, q), q.contra, cambia('contra'), 'Con qué se compara'));
  }
  caja.replaceChildren(...hijos);
}
function opcionesContra(e, q) {
  const anios = [];
  for (let a = Math.min(+q.anio, e.anios[0] + 1) - 1; a >= e.desde; a--) anios.push([a, `su año ${a}`]);
  return [...OP.estaciones.filter((x) => x !== e).map((x) => [x.codigo, x.nombre]), ...anios];
}
function revisar() {
  for (const q of [pide.anios, pide.comparar]) {
    const e = deEstacion(q.estacion) || OP.estaciones[0];
    q.estacion = String(e.codigo);
    if (!e.anios.map(String).includes(String(q.anio))) q.anio = String(e.anios[1]);
  }
  const e = deEstacion(pide.comparar.estacion), c = opcionesContra(e, pide.comparar).map(([v]) => String(v));
  if (!c.includes(String(pide.comparar.contra))) pide.comparar.contra = c[0];
}

// ---------- Cargar ----------
async function cargar() {
  const mio = ++turno, q = new URLSearchParams(pide[tipo]);
  $('resultado').classList.add('cargando');
  $('error').textContent = '';
  let j = null, error = '';
  try {
    const r = await fetch(`/api/v1/predictor/${tipo}/?${q}`);
    j = await r.json();
    if (!j.ok) error = j.error;
  } catch (e) { error = 'El servidor no respondió. Intenta otra vez.'; }
  if (mio !== turno) return;
  $('resultado').classList.remove('cargando');
  $('error').textContent = error;
  $('resultado').hidden = !!error;
  if (error) return;
  datos = { ...j, tipo }; elegido = null;
  history.replaceState(null, '', `?tipo=${tipo}&${q}`);
  pintarVariables();
  pintar();
  pintarFichas();
  pintarExtra();
}

function hayVariable(v) {
  if (datos.tipo === 'consolas') {
    return datos.consolas.some((c) => v === 'lluvia' ? c.lluvia.some((b) => b.prob != null) : c.puntos.some((p) => p[v]));
  }
  return !!datos.variables[v];
}
function pintarVariables() {
  const vs = (datos.tipo === 'consolas'
    ? ['temperatura', 'lluvia', 'humedad_relativa', 'velocidad_viento', 'radiacion_solar']
    : ['temperatura', 'precipitacion', 'humedad_relativa', 'velocidad_viento', 'radiacion_solar']).filter(hayVariable);
  if (!vs.includes(variable)) variable = vs[0] || 'temperatura';
  $('variables').replaceChildren(...vs.map((v) => {
    const b = nodo('button', '', VARS[v].txt);
    b.type = 'button';
    b.setAttribute('aria-pressed', v === variable);
    b.addEventListener('click', () => { variable = v; elegido = null; pintarVariables(); pintar(); });
    return b;
  }));
}

// ---------- Cada tipo arma: {titulo, frase, nota, ejes, series, tabla} ----------
// serie: {nombre, color, v: [], lo, hi, raya, grueso}
function tabla(cab, filas) {
  return [nodo('thead', '', nodo('tr', '', ...cab.map((t) => nodo('th', '', t)))),
    nodo('tbody', '', ...filas.map((f) => nodo('tr', '', ...f.map((c) => c instanceof Node && c.tagName === 'TD' ? c : nodo('td', '', c)))))];
}
const rango = (f, x) => f.min == null ? '--' : `${num(f.min, x.dec)} a ${conU(f.max, x)}`;

function vistaAnios() {
  const x = VARS[variable], d = datos.variables[variable], q = pide.anios, suma = variable === 'precipitacion';
  const m = d.meses, t = d.total, u = m.findIndex((f) => f.valor != null);
  // La prediccion arranca en el ultimo mes medido, para que no quede suelta.
  const pred = m.map((f, i) => f.valor ?? (i === u - 1 ? f.real : null));
  const frase = [];
  if (t) {
    frase.push(`${suma ? 'La lluvia total' : 'El promedio'} de ${q.anio} sería de `, nodo('b', '', conU(t.valor, x)));
    if (t.min != null) frase.push(`, probablemente entre ${num(t.min, x.dec)} y ${conU(t.max, x)}`);
    frase.push(`. Quedaría en el puesto ${t.puesto} de ${t.de} años, del más alto al más bajo.`);
  } else frase.push('Faltan meses para calcular el año completo.');
  const mejora = d.error_simple && d.error < d.error_simple * .97
    ? ` El promedio de siempre se equivoca ${conU(d.error_simple, { ...x, dec: 1 })}.` : '';
  return {
    titulo: `${x.txt} en ${q.anio}`, frase, x,
    nota: `Último mes medido completo: ${d.ultimo_mes}. Al probarlo con los últimos 10 años, un mes se equivocó en promedio ` +
      `${conU(d.error, { ...x, dec: 1 })}.${mejora} La franja muestra dónde cayeron 8 de cada 10 casos.`,
    ejes: m.map((f) => f.mes),
    series: [
      { nombre: 'Lo normal (10 años)', color: -1, v: m.map((f) => f.normal), raya: true },
      { nombre: `Año anterior (${q.anio - 1})`, color: 1, v: m.map((f) => f.anterior) },
      { nombre: 'Medido', color: 0, v: m.map((f) => f.real), grueso: 3 },
      { nombre: 'Predicción', color: 0, v: pred, lo: m.map((f) => f.min), hi: m.map((f) => f.max), grueso: 3, raya: true },
    ].filter((s) => s.v.some((v) => v != null)),
    tabla: tabla(['Mes', 'Valor', 'Margen', 'Lo normal', 'Año anterior'], m.map((f) => [f.mes,
      f.real != null ? nodo('td', 'medido', conU(f.real, x), nodo('small', '', 'medido')) : nodo('b', '', conU(f.valor, x)),
      f.real != null ? '' : rango(f, x), conU(f.normal, x), conU(f.anterior, x)])),
  };
}

function vistaComparar() {
  const x = VARS[variable], d = datos.variables[variable], [A, B] = datos.titulos, t = d.total;
  const frase = t ? [nodo('b', '', A), `: ${conU(t.a, x)}. `, nodo('b', '', B), `: ${conU(t.b, x)}. `,
    `Diferencia: ${signo(t.dif, x)}` + (t.meses < 12 ? `, contando los ${t.meses} meses que se pueden comparar.` : '.')]
    : ['No hay meses comparables.'];
  return {
    titulo: `${x.txt}: comparación prevista`, frase, x,
    nota: 'La probabilidad sale de cuántas veces habría acertado esa diferencia en los últimos 10 años. Cerca de 50 % significa que no se puede saber.',
    ejes: d.meses.map((f) => f.mes),
    series: [{ nombre: A, color: 0, v: d.meses.map((f) => f.a), grueso: 3 },
      { nombre: B, color: 1, v: d.meses.map((f) => f.b) }],
    tabla: tabla(['Mes', A, B, 'Diferencia', 'Probabilidad de que gane el primero'], d.meses.map((f) => [f.mes,
      conU(f.a, x), conU(f.b, x), signo(f.dif, x), f.prob == null ? (f.dif == null || f.previsto ? '--' : 'ya medido') : `${f.prob} %`])),
  };
}

function vistaConsolas() {
  const x = VARS[variable], cs = datos.consolas.map((c, i) => ({ ...c, i })).filter((c) => c.disponible);
  if (!cs.length) return { titulo: 'Próximas 72 horas', frase: [datos.consolas[0].motivo], x, nota: '', ejes: [], series: [], tabla: [] };
  if (variable === 'lluvia') {
    const b = cs[0].lluvia;
    const eje = (k) => `${hora(k.desde)} a ${k.hasta.slice(11, 16)}`;
    const peor = cs.flatMap((c) => c.lluvia.map((k) => ({ ...k, c }))).filter((k) => k.prob != null).sort((p, q) => q.prob - p.prob)[0];
    return {
      titulo: 'Probabilidad de lluvia', x, barras: true, ejes: b.map((k) => hora(k.desde)),
      frase: peor ? ['Lo más probable: ', nodo('b', '', `${peor.prob} %`), ` entre ${eje(peor)}` + (cs.length > 1 ? ` (${peor.c.nombre}).` : '.')] : ['Sin datos de lluvia.'],
      nota: `Cada barra es un tramo de 6 horas. Fuente: ${[...new Set(cs.flatMap((c) => c.lluvia.map((k) => k.origen)).filter(Boolean))].join(' e ')}.`,
      series: cs.map((c) => ({ nombre: c.nombre, color: c.i, v: c.lluvia.map((k) => k.prob) })), tope: 100,
      tabla: tabla(['Tramo', ...cs.map((c) => c.nombre)], b.map((k, n) => [eje(k), ...cs.map((c) => {
        const f = c.lluvia[n];
        return f && f.prob != null ? `${f.prob} %${f.mm == null ? '' : ` (${num(f.mm, 1)} mm)`}` : '--';
      })])),
    };
  }
  // Un eje comun: 24 h medidas y las 72 h que vienen.
  const ini = Math.min(...cs.map((c) => Date.parse(c.puntos[0].t))), H = 3600e3;
  const desde = ini - 24 * H, n = Math.max(...cs.map((c) => (Date.parse(c.puntos[c.puntos.length - 1].t) - desde) / H)) + 1;
  const vacio = () => Array(n).fill(null), pos = (t) => Math.round((Date.parse(t) - desde) / H);
  const series = [], porConsola = [];
  cs.forEach((c) => {
    const med = vacio(), pre = vacio(), lo = vacio(), hi = vacio();
    c.medido.forEach((f) => { const k = pos(f.t); if (k >= 0 && k < n) med[k] = f[variable]; });
    c.puntos.forEach((f) => { const k = pos(f.t), v = f[variable]; if (v) { pre[k] = v.valor; lo[k] = v.min; hi[k] = v.max; } });
    porConsola.push({ c, pre, lo, hi });
    const k = pos(c.puntos[0].t) - 1, une = pre.slice();
    if (med[k] != null) une[k] = med[k];
    if (med.some((v) => v != null)) series.push({ nombre: cs.length > 1 ? `${c.nombre}, medido` : 'Medido', color: c.i, v: med, grueso: 3 });
    // Varias franjas encima no se entienden: con mas de una, van en la tabla.
    if (pre.some((v) => v != null)) series.push({ nombre: cs.length > 1 ? `${c.nombre}, predicción` : 'Predicción', color: c.i, v: une, raya: true, grueso: 2.5, ...(cs.length === 1 ? { lo, hi } : {}) });
  });
  const ejes = Array.from({ length: n }, (_, k) => hora(desde + k * H));
  const frase = [];
  cs.forEach((c) => {
    const v = c.puntos.map((p) => [p[variable], p.t]).filter(([p]) => p);
    if (!v.length) return;
    const a = v.reduce((p, q) => q[0].valor > p[0].valor ? q : p), b = v.reduce((p, q) => q[0].valor < p[0].valor ? q : p);
    frase.push(nodo('b', '', c.nombre), `: entre ${num(b[0].valor, x.dec)} y ${conU(a[0].valor, x)} en 72 horas; el máximo, ${hora(a[1])}. `);
  });
  const err = cs.map((c) => [c, c.variables[variable]]).filter(([, v]) => v);
  const filas = [];
  for (let k = pos(cs[0].puntos[0].t) + 2; k < n; k += 3) {
    filas.push([ejes[k], ...porConsola.map((c) => c.pre[k] == null ? '--' : nodo('td', '', nodo('b', '', conU(c.pre[k], x)),
      c.lo[k] == null ? null : nodo('small', '', rango({ min: c.lo[k], max: c.hi[k] }, x))))]);
  }
  return {
    titulo: `${x.txt}: próximas 72 horas`, frase, x, ejes, series, ahora: pos(cs[0].puntos[0].t) - 1,
    nota: err.map(([c, v]) => `${c.nombre}: ` + (Object.keys(v.error).length
      ? 'en su última semana de datos se equivocó en promedio ' + Object.entries(v.error).map(([k, e]) => `${conU(e, { ...x, dec: 1 })} (${k})`).join(', ')
      : 'sin historia suficiente para medir cuánto se equivoca') + `. Método: ${v.metodos.join('; ')}.`).join(' '),
    tabla: tabla(['Hora', ...cs.map((c) => c.nombre)], filas),
  };
}

function pintar() {
  const v = { anios: vistaAnios, comparar: vistaComparar, consolas: vistaConsolas }[datos.tipo]();
  $('t-grafica').textContent = v.titulo;
  $('frase').replaceChildren(...v.frase);
  $('nota').textContent = v.nota;
  $('leyenda').replaceChildren(...v.series.map((s) => nodo('li', '', cuadro(s.color, s.raya), s.nombre)));
  $('tabla').replaceChildren(...v.tabla);
  geo = v;
  dibujar();
}

// ---------- Fichas de consolas ----------
function pintarFichas() {
  $('fichas').replaceChildren(...(datos.tipo !== 'consolas' ? [] : datos.consolas.map((c, i) => {
    const f = nodo('article', 'ficha', nodo('h3', '', cuadro(i), c.nombre));
    if (!c.disponible) { f.append(nodo('p', '', c.motivo)); return f; }
    f.append(nodo('div', 'dias', ...c.dias.slice(0, 4).map((d, k) => nodo('div', '',
      nodo('span', '', DIAS[new Date(d.dia + 'T12:00').getDay()] + (d.horas < 20 ? ' (parte)' : '')),
      nodo('b', '', `${num(d.min, 0)}° a ${num(d.max, 0)}°`),
      nodo('span', '', d.prob == null ? '' : `lluvia ${d.prob} %`)))));
    if (!c.fresca) {
      f.append(nodo('p', '', `No envía datos desde el ${new Date(c.ultima).toLocaleString('es-CO', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'America/Bogota' }).replace(/\.$/, '')}. ` +
        'Se usa Open-Meteo, corregido con lo que ella midió.'));
    }
    if (c.poca_historia) f.append(nodo('p', '', `Solo tiene ${c.dias_datos} ${c.dias_datos === 1 ? 'día' : 'días'} de datos: tómalo con cuidado.`));
    f.append(c.alertas.length ? nodo('ul', 'alertas', ...c.alertas.map((a) => nodo('li', '', nodo('b', '', a.titulo + ': '), a.detalle)))
      : nodo('p', '', 'Sin alertas para los próximos 3 días.'));
    return f;
  })));
}

function pintarExtra() {
  const caja = $('extra'), pares = datos.pares || [];
  caja.hidden = !pares.length;
  if (!pares.length) return;
  caja.replaceChildren(nodo('h2', '', 'Una consola frente a otra'), ...pares.flatMap((p) => {
    const [a, b] = [datos.consolas[p.a].nombre, datos.consolas[p.b].nombre];
    const vs = Object.entries(p.variables).filter(([, f]) => f.dif != null || f.dif_prevista != null);
    const t = nodo('table', '', ...tabla(['Variable', 'Diferencia medida', 'Diferencia prevista', 'Suben y bajan juntas'], vs.map(([k, f]) => {
      const x = { ...VARS[k], dec: 1 };
      return [x.txt, signo(f.dif, x), signo(f.dif_prevista, x), f.parecido == null ? '--' : f.parecido >= .9 ? 'Sí' : f.parecido >= .6 ? 'Más o menos' : 'No'];
    })));
    return [nodo('h3', '', `${a} menos ${b}`),
      nodo('p', 'nota', p.horas_comunes ? `Con ${p.horas_comunes} horas medidas a la vez en la última semana.` : 'No han medido a la vez: solo se compara lo previsto.'),
      nodo('div', 'tabla-marco', t), p.aviso ? nodo('p', 'aviso', p.aviso) : null].filter(Boolean);
  }));
}

// ---------- Chat con la IA ----------
const API_IA = '/api/v1/predictor/ia/';
const SUGIERE = {
  anios: ['Explícame esta predicción', '¿Qué meses serán los más lluviosos?', '¿Será más caliente de lo normal?'],
  comparar: ['Explícame esta comparación', '¿En qué meses se diferencian más?', '¿Qué tan seguro es esto?'],
  consolas: ['¿Qué podría pasar en las próximas horas?', '¿Cuándo es más probable que llueva?', '¿Alguna consola parece fallar?'],
};
let charla = null, corte = null;      // id de la conversacion; pregunta en curso

const enviarJson = (ruta, x, extra) => fetch(ruta, {
  method: 'POST', body: JSON.stringify(x), ...extra,
  headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('[name=csrfmiddlewaretoken]').value },
});
const fecha = (t) => new Date(t).toLocaleString('es-CO', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'America/Bogota' });

function alFinal() { const c = $('mensajes'); c.scrollTop = c.scrollHeight; }
function globoIA(m) {
  return nodo('div', 'suya', nodo('div', 'texto', m.respuesta),
    m.cifras_dudosas.length ? nodo('p', 'aviso', `Revisa estas cifras, no están tal cual en los datos: ${m.cifras_dudosas.join('; ')}.`) : null,
    nodo('details', '', nodo('summary', '', `${m.modelo.startsWith('nvidia-nim/') ? 'NVIDIA · ' : ''}${m.modelo.split('/').pop().replace(':free', '')} · ${fecha(m.creado)} · ver lo que se envió`),
      nodo('p', '', 'Esto es todo lo que salió de este equipo. La conversación completa se guarda solo aquí:'), nodo('pre', '', m.enviado)));
}
function pintarSugerencias() {
  $('sugerencias').replaceChildren(...(!OP.ia || !OP.clave || corte ? [] : SUGIERE[tipo].map((t) => {
    const b = nodo('button', 'boton', t);
    b.type = 'button';
    b.addEventListener('click', () => preguntar(t));
    return b;
  })));
}
async function pintarHistorial() {
  let j;
  try { j = await (await fetch(API_IA + 'historial/')).json(); } catch (e) { return; }
  if (!j.ok) return;
  $('historial').replaceChildren(...(j.conversaciones.length ? j.conversaciones.map((c) => {
    const abre = nodo('button', 'abrir', nodo('span', '', c.titulo), nodo('small', '', fecha(c.actualizado)));
    abre.type = 'button'; abre.title = c.titulo;
    abre.addEventListener('click', () => abrirCharla(c.id));
    const borra = nodo('button', 'borrar', '✕');
    borra.type = 'button';
    borra.setAttribute('aria-label', `Borrar: ${c.titulo}`);
    // Dos toques para borrar, sin ventanas.
    borra.addEventListener('click', async () => {
      if (!borra.classList.contains('seguro')) {
        borra.classList.add('seguro'); borra.textContent = '¿Borrar?';
        setTimeout(() => { borra.classList.remove('seguro'); borra.textContent = '✕'; }, 4000);
        return;
      }
      await enviarJson(API_IA + 'borrar/', { id: c.id }).catch(() => {});
      if (charla === c.id) nuevaCharla();
      pintarHistorial();
    });
    return nodo('li', c.id === charla ? 'activa' : '', abre, borra);
  }) : [nodo('li', 'nota', 'Aquí quedan tus conversaciones.')]));
}
function nuevaCharla() {
  if (corte) corte.abort();
  corte = null; charla = null;
  $('mensajes').replaceChildren();
  $('enviar').disabled = false;
  pintarSugerencias();
}
async function abrirCharla(id) {
  nuevaCharla();
  let j;
  try { j = await (await fetch(`${API_IA}historial/?id=${id}`)).json(); } catch (e) { return; }
  if (!j.ok) { pintarHistorial(); return; }
  charla = id;
  $('mensajes').replaceChildren(...j.mensajes.flatMap((m) => [nodo('div', 'mia', m.pregunta), globoIA(m)]));
  alFinal();
  pintarHistorial();
  // Vuelve a la prediccion de la que se hablaba.
  const u = j.mensajes[j.mensajes.length - 1];
  if (!u || !(u.tipo in pide) || !Object.keys(u.consulta).length) return;
  if (u.tipo === 'consolas') {
    const c = u.consulta.consolas.filter((x) => OP.consolas.some((k) => k.id === x));
    if (!c.length) return;
    pide.consolas.consolas = c;
  } else Object.assign(pide[u.tipo], u.consulta);
  tipo = u.tipo;
  if (OP.estaciones.length) revisar();
  empezar();
}

async function preguntar(texto) {
  texto = texto.trim();
  if (!texto || corte) return;
  const mia = corte = new AbortController(), t0 = Date.now();
  const caja = nodo('div', 'texto'), globo = nodo('div', 'suya', caja), pregunta = nodo('div', 'mia', texto);
  $('mensajes').append(pregunta, globo);
  $('pregunta').value = ''; crecer();
  $('enviar').disabled = true;
  pintarSugerencias();
  let llego = false, fin = null, error = '';
  const decir = () => {
    const s = Math.round((Date.now() - t0) / 1000);
    if (!llego) caja.textContent = s < 6 ? 'Pensando…' : `Los modelos rápidos están llenos; sigo intentando… ${s} s`;
  };
  decir(); alFinal();
  const reloj = setInterval(decir, 1000);
  try {
    const r = await enviarJson(API_IA, { tipo, datos: pide[tipo], pregunta: texto, conversacion: charla, nvidia: OP.nvidia && $('nvidia').checked }, { signal: mia.signal });
    if (!(r.headers.get('Content-Type') || '').includes('ndjson')) {
      error = (await r.json()).error;
    } else {
      const lector = r.body.getReader(), dec = new TextDecoder();
      let resto = '';
      for (;;) {
        const { done, value } = await lector.read();
        if (done) break;
        const lineas = (resto + dec.decode(value, { stream: true })).split('\n');
        resto = lineas.pop();
        for (const l of lineas) {
          const j = JSON.parse(l);
          if (j.texto) {
            const c = $('mensajes'), abajo = c.scrollHeight - c.scrollTop - c.clientHeight < 60;
            llego = true; caja.textContent = j.texto;
            if (abajo) alFinal();
          }
          if (j.ocultos) pregunta.after(nodo('p', 'ocultado', `Protegido: antes de enviar se ocultó ${j.ocultos.join(', ')}.`));
          if (j.error) error = j.error;
          if (j.fin) fin = j;
        }
      }
      if (!fin && !error) error = 'La respuesta se cortó. Intenta otra vez.';
    }
  } catch (e) { error = 'El servidor no respondió. Intenta otra vez.'; }
  clearInterval(reloj);
  if (corte !== mia) return;            // se abrio otra conversacion
  corte = null;
  $('enviar').disabled = false;
  if (fin) {
    charla = fin.conversacion;
    globo.replaceWith(globoIA(fin.fin));
    pintarHistorial();
  } else {
    globo.replaceChildren(nodo('p', '', error));
    if (!$('pregunta').value) { $('pregunta').value = texto; crecer(); }
  }
  pintarSugerencias();
  alFinal();
}

function crecer() {
  const p = $('pregunta');
  p.style.height = 'auto';
  p.style.height = Math.min(160, p.scrollHeight + 2) + 'px';
}
$('pregunta').maxLength = OP.max_pregunta;
$('pregunta').addEventListener('input', crecer);
$('pregunta').addEventListener('keydown', (ev) => {
  if (ev.key === 'Enter' && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); preguntar($('pregunta').value); }
});
$('form-ia').addEventListener('submit', (ev) => { ev.preventDefault(); preguntar($('pregunta').value); });
// Apagada hasta que la persona la marque; se recuerda en este navegador.
$('permiso').hidden = !OP.nvidia;
try { $('nvidia').checked = localStorage.getItem('ia-nvidia') !== 'no'; } catch (e) { $('nvidia').checked = true; }
$('nvidia').addEventListener('change', () => {
  try { localStorage.setItem('ia-nvidia', $('nvidia').checked ? 'si' : 'no'); } catch (e) { /* sin memoria */ }
});
$('nueva').addEventListener('click', () => { nuevaCharla(); pintarHistorial(); $('pregunta').focus(); });
if (!OP.ia || !OP.clave) {
  document.querySelector('.chat-marco').replaceChildren(nodo('p', 'nota', OP.ia
    ? 'Falta la clave de OpenRouter. En este PC ejecuta: python manage.py clave_ia'
    : 'La IA solo se consulta desde el PC del servidor. Los números de arriba no la necesitan.'));
  $('nueva').hidden = true;
} else pintarHistorial();

// ---------- Grafica ----------
function dibujar() {
  const c = $('grafica'), ctx = c.getContext('2d'), v = geo, dpr = window.devicePixelRatio || 1;
  const W = c.clientWidth, H = c.clientHeight;
  mostrar(null);
  if (!W || !v) return;
  c.width = Math.round(W * dpr); c.height = Math.round(H * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.font = '12px "Segoe UI", system-ui, sans-serif';
  const todos = v.series.flatMap((s) => [...s.v, ...(s.lo || []), ...(s.hi || [])]).filter((y) => y != null);
  ctx.fillStyle = tinta('--texto-suave');
  v.X = null;
  if (!todos.length) { ctx.textAlign = 'center'; ctx.fillText('Sin datos', W / 2, H / 2); return; }
  let lo = v.x.cero ? 0 : Math.min(...todos), hi = v.tope || Math.max(...todos);
  if (hi === lo) hi += 1;
  const bruto = (hi - lo) / 4, pot = 10 ** Math.floor(Math.log10(bruto));
  const paso = [1, 2, 5, 10].map((k) => k * pot).find((k) => k >= bruto);
  lo = Math.floor(lo / paso) * paso; hi = v.tope || Math.ceil(hi / paso) * paso;
  const dec = Math.max(0, -Math.floor(Math.log10(paso) + 1e-9));
  const m = { a: 12, d: 14, b: 28, i: 54 }, w = W - m.i - m.d, h = H - m.a - m.b, n = v.ejes.length, banda = w / n;
  const X = (i) => m.i + (i + .5) * banda, Y = (y) => m.a + (1 - (y - lo) / (hi - lo)) * h;
  Object.assign(v, { X, m, h, W, banda, conDato: v.ejes.map((_, i) => i).filter((i) => v.series.some((s) => s.v[i] != null)) });
  ctx.textBaseline = 'middle'; ctx.textAlign = 'right'; ctx.lineWidth = 1; ctx.strokeStyle = tinta('--rejilla');
  for (let y = lo; y <= hi + paso / 1000; y += paso) {
    ctx.beginPath(); ctx.moveTo(m.i, Y(y)); ctx.lineTo(W - m.d, Y(y)); ctx.stroke();
    ctx.fillText(num(y, dec), m.i - 8, Y(y));
  }
  ctx.textAlign = 'center'; ctx.textBaseline = 'top';
  const salto = Math.max(1, Math.ceil(n * 62 / w)), cada = n > 48 ? Math.max(6, Math.ceil(salto / 6) * 6) : salto;
  for (let i = 0; i < n; i += cada) ctx.fillText(v.ejes[i], X(i), m.a + h + 9);
  if (v.ahora != null) {
    ctx.strokeStyle = tinta('--texto-suave'); ctx.beginPath(); ctx.moveTo(X(v.ahora), m.a); ctx.lineTo(X(v.ahora), m.a + h); ctx.stroke();
    ctx.textAlign = 'left'; ctx.fillText('ahora', X(v.ahora) + 5, m.a);
  }
  const col = (s) => tinta(s.color < 0 ? '--texto-suave' : `--s${s.color + 1}`);
  if (v.barras) {
    const k = v.series.length, ab = Math.min(30, banda * .8 / k);
    v.series.forEach((s, j) => {
      ctx.fillStyle = col(s);
      s.v.forEach((y, i) => {
        if (!y) return;
        const alto = Y(0) - Y(y), r = Math.min(4, alto);
        ctx.beginPath(); ctx.roundRect(X(i) - ab * k / 2 + j * ab + 1, Y(y), Math.max(1, ab - 2), alto, [r, r, 0, 0]); ctx.fill();
      });
    });
    return;
  }
  ctx.lineJoin = ctx.lineCap = 'round';
  v.series.forEach((s) => {
    if (s.lo) {
      ctx.fillStyle = col(s); ctx.globalAlpha = .16;
      s.v.forEach((_, i) => {           // tramo a tramo: los huecos no se tapan
        if (s.lo[i] == null || s.lo[i + 1] == null) return;
        ctx.beginPath(); ctx.moveTo(X(i), Y(s.lo[i])); ctx.lineTo(X(i + 1), Y(s.lo[i + 1]));
        ctx.lineTo(X(i + 1), Y(s.hi[i + 1])); ctx.lineTo(X(i), Y(s.hi[i])); ctx.fill();
      });
      ctx.globalAlpha = 1;
    }
    ctx.strokeStyle = ctx.fillStyle = col(s); ctx.lineWidth = s.grueso || 2;
    ctx.setLineDash(s.raya ? [2, 6] : []);
    ctx.beginPath();
    s.v.forEach((y, i) => { if (y == null) return; if (s.v[i - 1] != null) ctx.lineTo(X(i), Y(y)); else ctx.moveTo(X(i), Y(y)); });
    ctx.stroke(); ctx.setLineDash([]);
    s.v.forEach((y, i) => {
      if (y == null || (n > 24 && (s.v[i - 1] != null || s.v[i + 1] != null)) || (s.color < 0)) return;
      ctx.beginPath(); ctx.arc(X(i), Y(y), 3.5, 0, 7); ctx.fill();
    });
  });
  mostrar(elegido);
}

function mostrar(i) {
  const v = geo, ver = v && v.X && i != null;
  $('guia').hidden = $('globo').hidden = !ver;
  if (!ver) return;
  const px = v.X(i), globo = $('globo');
  Object.assign($('guia').style, { left: px + 'px', top: v.m.a + 'px', height: v.h + 'px' });
  globo.replaceChildren(nodo('strong', '', v.ejes[i]), ...v.series.filter((s) => s.v[i] != null).map((s) =>
    nodo('div', '', cuadro(s.color, s.raya), s.nombre, nodo('b', '', conU(s.v[i], v.x)))));
  const cabe = px + 14 + globo.offsetWidth <= v.W;
  globo.style.left = Math.max(0, cabe ? px + 14 : px - 14 - globo.offsetWidth) + 'px';
  globo.style.top = v.m.a + 'px';
}
function cercano(ev) {
  if (!geo || !geo.X || !geo.conDato.length) return null;
  const i = (ev.clientX - $('grafica').getBoundingClientRect().left - geo.m.i) / geo.banda - .5;
  return geo.conDato.reduce((a, b) => Math.abs(b - i) < Math.abs(a - i) ? b : a);
}
$('grafica').addEventListener('pointermove', (ev) => mostrar(cercano(ev)));
$('grafica').addEventListener('pointerleave', () => mostrar(elegido));
$('grafica').addEventListener('click', (ev) => { const i = cercano(ev); elegido = i === elegido ? null : i; mostrar(elegido); });
$('grafica').addEventListener('keydown', (ev) => {
  if (ev.key === 'Escape') { elegido = null; mostrar(null); return; }
  const d = { ArrowLeft: -1, ArrowRight: 1 }[ev.key];
  if (!d || !geo || !geo.X) return;
  ev.preventDefault();
  const k = geo.conDato.indexOf(elegido), u = geo.conDato.length - 1;
  elegido = geo.conDato[k < 0 ? (d > 0 ? 0 : u) : Math.min(u, Math.max(0, k + d))];
  mostrar(elegido);
});
document.addEventListener('cambio-tema', dibujar);
let espera;
window.addEventListener('resize', () => { clearTimeout(espera); espera = setTimeout(dibujar, 120); });

// ---------- Inicio ----------
document.querySelectorAll('#tipos button').forEach((b) => b.addEventListener('click', () => {
  if (tipo === b.dataset.tipo) return;
  tipo = b.dataset.tipo;
  empezar();
}));
function empezar() {
  $('error').textContent = '';
  if ($('sugerencias')) pintarSugerencias();
  const falta = tipo === 'consolas' ? !OP.consolas.length : !OP.estaciones.length;
  if (falta) {
    turno++;
    $('resultado').hidden = true;
    document.querySelectorAll('#tipos button').forEach((b) => b.setAttribute('aria-pressed', b.dataset.tipo === tipo));
    $('controles').replaceChildren('Todavía no hay datos para predecir.');
    return;
  }
  pintarControles();
  cargar();
}
const q = new URLSearchParams(location.search);
if (q.get('tipo') in pide) {
  tipo = q.get('tipo');
  if (tipo === 'consolas') {
    const c = (q.get('consolas') || '').split(',').filter((x) => OP.consolas.some((k) => k.id === x));
    if (c.length) pide.consolas.consolas = c.slice(0, OP.max_consolas);
  } else Object.keys(pide[tipo]).forEach((k) => { pide[tipo][k] = q.get(k) || ''; });
}
if (OP.estaciones.length) revisar();
empezar();
})();
