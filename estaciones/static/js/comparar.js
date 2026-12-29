/* Comparador de periodos. JS puro, sin dependencias. */
(function () {
'use strict';

const $ = (id) => document.getElementById(id);
const ESTACIONES = JSON.parse($('estaciones').textContent);
const MAX = 6;
const MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio',
  'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre'];
const NOMBRE_UNIDAD = { momento: 'hora', dia: 'día', semana: 'semana', mes: 'mes',
  anio: 'año', rango: 'rango' };
// p: prefijo en stats. mas/menos: como se cuenta en una frase.
const VARIABLES = {
  temperatura: { txt: 'Temperatura', p: 't', u: '°C', dec: 1, mas: 'más cálido', menos: 'más frío' },
  precipitacion: { txt: 'Lluvia', p: 'l', u: 'mm', dec: 1, mas: 'más lluvioso', menos: 'menos lluvioso' },
  humedad_relativa: { txt: 'Humedad', p: 'h', u: '%', dec: 0, mas: 'más húmedo', menos: 'menos húmedo' },
  velocidad_viento: { txt: 'Viento', p: 'v', u: 'm/s', dec: 1, mas: 'más ventoso', menos: 'más calmado' },
  radiacion_solar: { txt: 'Radiación', p: 'r', u: 'W/m²', dec: 0, mas: 'más soleado', menos: 'menos soleado' },
  presion_barometrica: { txt: 'Presión', p: 'p', u: 'hPa', dec: 1, mas: 'de mayor presión', menos: 'de menor presión' },
};

let unidad = 'dia', horas = '0-24', variable = 'temperatura';
// dia: la fecha que eligio la persona, para no perderla al pasar por meses o
// anios.
let periodos = [];              // [{ est, clave, dia }]
let datos = null, elegido = null, turno = 0, geo = null;

// ---------- Utilidades ----------
function nodo(etq, clase, ...hijos) {
  const n = document.createElement(etq);
  if (clase) n.className = clase;
  n.append(...hijos.filter((h) => h != null));
  return n;
}
const num = (v, dec) => v == null ? '--' : Number(v).toLocaleString('es-CO',
  { minimumFractionDigits: dec, maximumFractionDigits: dec });
const conU = (v, x) => v == null ? '--' : `${num(v, x.dec)}\u00a0${x.u}`;
const tinta = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const color = (i) => `--s${i + 1}`;
const cuadro = (i) => { const s = nodo('span', 'color'); s.style.setProperty('--c', `var(${color(i)})`); return s; };
const estacion = (c) => ESTACIONES.find((e) => e.codigo === c) || ESTACIONES[0];
const iso = (d) => d.toISOString().slice(0, 10);
const aFecha = (s) => new Date(s + 'T00:00:00Z');
const sumarDias = (s, n) => { const d = aFecha(s); d.setUTCDate(d.getUTCDate() + n); return iso(d); };

// Misma fecha en otro anio; el 29 de febrero pasa al 28.
function otroAnio(f, n) {
  const a = String(+f.slice(0, 4) + n).padStart(4, '0');
  const resto = f.slice(4);
  const bisiesto = new Date(Date.UTC(+a, 1, 29)).getUTCMonth() === 1;
  return a + (resto.startsWith('-02-29') && !bisiesto ? '-02-28' + resto.slice(6) : resto);
}
function mover(clave, n) {
  if (unidad === 'anio') return String(+clave + n);
  return clave.split('~').map((f) => otroAnio(f, n)).join('~');
}

// Dia de referencia de una clave, para pasar de un tipo de periodo a otro.
function diaDe(clave) {
  const f = clave.split('~')[0].slice(0, 10);
  return f.length === 4 ? f + '-01-01' : f.length === 7 ? f + '-01' : f;
}
function claveDesde(dia, u) {
  return { momento: dia + 'T14:00', dia, semana: dia, mes: dia.slice(0, 7),
    anio: dia.slice(0, 4), rango: `${sumarDias(dia, -29)}~${dia}` }[u];
}

// ---------- Elegir periodos ----------
function lista(valores, valor, alCambiar, etiqueta) {
  const s = nodo('select');
  s.setAttribute('aria-label', etiqueta);
  valores.forEach(([v, t]) => s.append(new Option(t, v, false, String(v) === String(valor))));
  s.addEventListener('change', () => alCambiar(s.value));
  return s;
}
function entrada(tipo, valor, alCambiar, etiqueta, limites) {
  const e = nodo('input');
  e.type = tipo; e.value = valor;
  if (limites) { e.min = limites.desde; e.max = limites.hasta; }
  e.setAttribute('aria-label', etiqueta);
  // Al escribir a mano pasa por fechas a medias: se espera a que sea valida.
  e.addEventListener('change', () => { if (e.value && e.validity.valid) alCambiar(e.value); });
  return e;
}

function controles(p, i) {
  const e = estacion(p.est), cual = `periodo ${i + 1}`;
  const poner = (c) => { p.clave = c; p.dia = null; cargar(); };
  const anios = [];
  for (let a = +e.hasta.slice(0, 4); a >= +e.desde.slice(0, 4); a--) anios.push([a, a]);
  if (unidad === 'anio') return [lista(anios, p.clave, poner, 'Año del ' + cual)];
  if (unidad === 'mes') {
    const [a, m] = p.clave.split('-');
    return [
      lista(MESES.map((t, k) => [String(k + 1).padStart(2, '0'), t]), m,
        (v) => poner(`${p.clave.slice(0, 4)}-${v}`), 'Mes del ' + cual),
      lista(anios, a, (v) => poner(`${v}-${p.clave.slice(5)}`), 'Año del ' + cual)];
  }
  if (unidad === 'rango') {
    const [a, b] = p.clave.split('~');
    return [
      entrada('date', a, (v) => poner(`${v}~${p.clave.split('~')[1]}`), 'Desde, ' + cual, e),
      nodo('span', 'cual', 'a'),
      entrada('date', b, (v) => poner(`${p.clave.split('~')[0]}~${v}`), 'Hasta, ' + cual, e)];
  }
  if (unidad === 'momento') {
    const [f, h] = p.clave.split('T');
    return [
      entrada('date', f, (v) => poner(`${v}T${p.clave.split('T')[1]}`), 'Fecha del ' + cual, e),
      entrada('time', h, (v) => poner(`${p.clave.split('T')[0]}T${v.slice(0, 5)}`), 'Hora del ' + cual)];
  }
  return [entrada('date', p.clave, poner,
    (unidad === 'semana' ? 'Un día de la semana, ' : 'Fecha del ') + cual, e)];
}

function pintarPeriodos() {
  $('periodos').replaceChildren(...periodos.map((p, i) => {
    const quitar = nodo('button', 'boton', 'Quitar');
    quitar.type = 'button';
    quitar.disabled = periodos.length === 1;
    quitar.setAttribute('aria-label', `Quitar el periodo ${i + 1}`);
    quitar.addEventListener('click', () => { periodos.splice(i, 1); cargar(true); });
    const r = datos && datos.unidad === unidad && datos.periodos[i];
    const semana = unidad === 'semana' && r ? nodo('span', 'cual', `Semana del ${r.etiqueta}`) : null;
    return nodo('li', '', cuadro(i),
      lista(ESTACIONES.map((e) => [e.codigo, e.nombre]), p.est,
        (v) => { p.est = +v; cargar(true); }, `Estación del periodo ${i + 1}`),
      ...controles(p, i), semana, quitar);
  }));
  const lleno = periodos.length >= MAX;
  $('agregar').disabled = $('anterior').disabled = lleno;
  $('otra').disabled = lleno || ESTACIONES.length < 2;
  $('horario').hidden = unidad === 'momento';
  document.querySelectorAll('#unidades button').forEach((b) =>
    b.setAttribute('aria-pressed', b.dataset.unidad === unidad));
  const [a, b] = horas.split('-');
  $('hora-a').value = a; $('hora-b').value = b;
}

function agregar(...nuevos) {
  nuevos.forEach((n) => {
    if (periodos.length < MAX &&
        !periodos.some((p) => p.est === n.est && p.clave === n.clave)) periodos.push(n);
  });
  cargar(true);
}

// ---------- Cargar ----------
function consulta() {
  const q = new URLSearchParams({ unidad });
  if (unidad !== 'momento' && horas !== '0-24') q.set('horas', horas);
  periodos.forEach((p) => q.append('p', `${p.est}:${p.clave}`));
  return q;
}

async function pedir(url) {
  const r = await fetch(url);
  const j = await r.json().catch(() => null);
  if (!j) throw new Error('El servidor no respondió bien. Intenta otra vez.');
  if (!j.ok) throw new Error(j.error);
  return j;
}

async function cargar(redibujar) {
  const mio = ++turno, q = consulta();
  if (redibujar) pintarPeriodos();
  $('resultado').classList.add('cargando');
  let j = null, error = '';
  try { j = await pedir('/api/v1/comparar/?' + q); } catch (e) {
    error = e instanceof TypeError ? 'No hay conexión con el servidor.' : e.message;
  }
  if (mio !== turno) return;
  $('resultado').classList.remove('cargando');
  $('error').textContent = error;
  if (error) { $('resultado').hidden = true; return; }
  // Dos fechas de la misma semana son el mismo periodo: el servidor deja uno.
  const unidos = j.periodos.length !== periodos.length;
  periodos = j.periodos.map((p, i) => ({ est: p.estacion, clave: p.clave,
    dia: unidos ? null : periodos[i].dia }));
  if (unidos) $('error').textContent = 'Había periodos repetidos: se dejó uno.';
  datos = j; elegido = null;
  if (unidos || redibujar || unidad === 'semana') pintarPeriodos();
  $('resultado').hidden = false;
  guardarEnlace();
  pintarResultado();
  pintarComun();
  pintarBuscar();
}

function guardarEnlace() {
  const q = consulta(); q.set('v', variable);
  history.replaceState(null, '', '?' + q);
  ponerExcel();
}

function ponerExcel() {
  $('excel').href = `/api/v1/comparar/excel/?${consulta()}&en=${$('donde').value}`;
}

// ---------- Resultado ----------
const valorDe = (p) => p.stats[variable === 'precipitacion' ? 'lluvia' : VARIABLES[variable].p + '_avg'];
// Se resta lo que se ve en pantalla, para que las cuentas cuadren.
const redondo = (v, x) => v == null ? null : +v.toFixed(x.dec);
const variasEst = () => new Set(datos.periodos.map((p) => p.estacion)).size > 1;
const titulo = (p) => variasEst() ? `${p.etiqueta} · ${p.nombre}` : p.etiqueta;

function pintarResultado() {
  const x = VARIABLES[variable];
  $('t-grafica').textContent = x.txt;
  document.querySelectorAll('#variables button').forEach((b) =>
    b.setAttribute('aria-pressed', b.dataset.variable === variable));
  $('leyenda').replaceChildren(...datos.periodos.map((p, i) =>
    nodo('li', '', cuadro(i), titulo(p))));
  pintarFrase(x);
  pintarTabla(x);
  const cada = { momento: 'Cada punto es una lectura original, de media hora antes a media hora después.',
    dia: 'Cada punto resume una hora.', semana: 'Cada punto resume una hora, de lunes a domingo.',
    mes: 'Cada punto resume un día.', anio: 'Cada punto resume un mes.',
    rango: 'Cada punto resume un día, contando desde el primero de cada rango.' }[datos.unidad];
  $('nota-grafica').textContent = cada + (variable === 'precipitacion' ? '' : ' Donde no hay datos la línea se corta.');
  $('avisos').replaceChildren(...[...new Set(datos.periodos.flatMap((p) => p.avisos))]
    .map((t) => nodo('p', 'aviso', t)));
  dibujar();
}

function pintarFrase(x) {
  const f = $('frase');
  let con = datos.periodos.map((p) => [redondo(valorDe(p), x), p]).filter(([v]) => v != null);
  // Con pocos datos no se corona a nadie, sobre todo en lluvia acumulada.
  const enteros = con.filter(([, p]) => p.cobertura[variable] >= 80);
  const fuera = con.filter((c) => !enteros.includes(c)).map(([, p]) => titulo(p));
  let nota = '';
  if (fuera.length && enteros.length > 1) {
    con = enteros;
    nota = ` Sin contar ${fuera.join(', ')}: faltan datos.`;
  } else if (fuera.length) nota = ' Ojo: hay periodos con datos incompletos.';
  if (!con.length) { f.textContent = `No hay datos de ${x.txt.toLowerCase()} en lo que elegiste.`; return; }
  if (con.length === 1) {
    f.textContent = datos.periodos.length > 1
      ? `Solo hay datos de ${x.txt.toLowerCase()} en ${titulo(con[0][1])}: ${conU(con[0][0], x)}.`
      : `${titulo(con[0][1])}: ${conU(con[0][0], x)}. Agrega otro periodo para comparar.`;
    return;
  }
  con.sort((a, b) => b[0] - a[0]);
  const [max, a] = con[0], [min, b] = con[con.length - 1];
  if (num(max, x.dec) === num(min, x.dec)) { f.textContent = `Todos coinciden: ${conU(max, x)}.${nota}`; return; }
  f.replaceChildren('El ' + x.mas + ' fue ', nodo('b', '', titulo(a)), ` (${conU(max, x)}) y el ${x.menos}, `,
    nodo('b', '', titulo(b)), ` (${conU(min, x)}). Diferencia: ${conU(max - min, x)}.${nota}`);
}

function pintarTabla(x) {
  const lluvia = variable === 'precipitacion', momento = datos.unidad === 'momento';
  const base = redondo(valorDe(datos.periodos[0]), x);
  const cab = ['Periodo', momento ? 'Valor' : lluvia ? 'Total' : 'Promedio', 'Frente al primero'];
  if (!momento) cab.push(...(lluvia ? ['Punto más lluvioso'] : ['Mínimo', 'Máximo']), 'Horas con datos');
  const extremo = (p, k) => {
    const v = p.stats[k];
    return v == null ? nodo('td', '', '--') : nodo('td', '', conU(v, x), nodo('small', '', p.cuando[k]));
  };
  const filas = datos.periodos.map((p, i) => {
    const v = redondo(valorDe(p), x), dif = v == null || base == null ? null : v - base;
    const tr = nodo('tr', '', nodo('td', '', nodo('span', '', cuadro(i), titulo(p))),
      nodo('td', '', nodo('b', '', conU(v, x)),
        momento && p.cuando.lectura ? nodo('small', '', 'leído a las ' + p.cuando.lectura) : null),
      nodo('td', '', i === 0 ? '' : dif == null ? '--' : (dif > 0 ? '+' : '') + conU(dif, x)));
    if (momento) return tr;
    if (lluvia) {
      const m = p.puntos.reduce((a, q) => (q[variable] || 0) > (a ? a[variable] : 0) ? q : a, null);
      tr.append(m ? nodo('td', '', conU(m[variable], x), nodo('small', '', datos.eje[m.i])) : nodo('td', '', '--'));
    } else {
      // Viento y radiacion no guardan minimo: es cero (calma, noche).
      tr.append(extremo(p, x.p + '_min'), extremo(p, x.p + '_max'));
    }
    const c = p.cobertura[variable];
    tr.append(nodo('td', c < 80 ? 'poco' : '', c + ' %', c < 80 ? nodo('small', '', 'incompleto') : null));
    return tr;
  });
  $('tabla').replaceChildren(nodo('thead', '', nodo('tr', '', ...cab.map((t) => nodo('th', '', t)))),
    nodo('tbody', '', ...filas));
}

// ---------- Grafica ----------
function dibujar() {
  const c = $('grafica'), ctx = c.getContext('2d'), x = VARIABLES[variable];
  const dpr = window.devicePixelRatio || 1, W = c.clientWidth, H = c.clientHeight;
  geo = null; mostrar(null);
  if (!W || !datos) return;
  c.width = Math.round(W * dpr); c.height = Math.round(H * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.font = '12px "Segoe UI", system-ui, sans-serif';
  const n = datos.eje.length, series = datos.periodos.map((p) => {
    const s = Array(n).fill(null);
    p.puntos.forEach((q) => { if (q.i >= 0 && q.i < n) s[q.i] = q[variable]; });
    return s;
  });
  const todos = series.flat().filter((v) => v != null);
  ctx.fillStyle = tinta('--texto-suave');
  if (!todos.length) {
    ctx.textAlign = 'center'; ctx.fillText('Sin datos de esta variable', W / 2, H / 2); return;
  }
  const barras = variable === 'precipitacion' && n * series.length <= 200;
  const cero = ['precipitacion', 'velocidad_viento', 'radiacion_solar'].includes(variable);
  let lo = cero ? 0 : Math.min(...todos), hi = Math.max(...todos);
  if (hi === lo) { hi += 1; if (!cero) lo -= 1; }
  // Marcas redondas: 1, 2 o 5 por una potencia de 10.
  const bruto = (hi - lo) / 4, pot = 10 ** Math.floor(Math.log10(bruto));
  const paso = [1, 2, 5, 10].map((k) => k * pot).find((k) => k >= bruto);
  lo = Math.floor(lo / paso) * paso; hi = Math.ceil(hi / paso) * paso;
  const dec = Math.max(0, -Math.floor(Math.log10(paso) + 1e-9));
  const m = { a: 12, d: 14, b: 28, i: 54 }, w = W - m.i - m.d, h = H - m.a - m.b;
  const banda = w / n;
  const X = (i) => m.i + (i + .5) * banda, Y = (v) => m.a + (1 - (v - lo) / (hi - lo)) * h;
  ctx.textBaseline = 'middle'; ctx.textAlign = 'right'; ctx.lineWidth = 1;
  ctx.strokeStyle = tinta('--rejilla');
  for (let v = lo; v <= hi + paso / 2; v += paso) {
    ctx.beginPath(); ctx.moveTo(m.i, Y(v)); ctx.lineTo(W - m.d, Y(v)); ctx.stroke();
    ctx.fillText(num(v, dec), m.i - 8, Y(v));
  }
  ctx.textAlign = 'center'; ctx.textBaseline = 'top';
  const semana = datos.unidad === 'semana';
  const salto = semana ? 24 : datos.unidad === 'momento' ? 15 : Math.max(1, Math.ceil(n * 58 / w));
  for (let i = 0; i < n; i += salto) {
    const t = semana ? datos.eje[i].slice(0, 3) : datos.eje[i];
    const px = semana ? m.i + (i + 12) * banda : X(i);
    if (px + ctx.measureText(t).width / 2 <= W) ctx.fillText(datos.unidad === 'momento' && t.startsWith('La') ? '0' : t, px, m.a + h + 9);
  }
  if (barras) {
    const k = series.length, ab = Math.max(1.5, Math.min(22, banda * .8 / k));
    series.forEach((s, j) => {
      ctx.fillStyle = tinta(color(j));
      s.forEach((v, i) => {
        if (!v) return;
        const x0 = X(i) - ab * k / 2 + j * ab, alto = Y(0) - Y(v), sep = ab > 5 ? 2 : 0;
        ctx.beginPath();
        ctx.roundRect(x0 + sep / 2, Y(v), ab - sep, alto, [Math.min(4, ab / 3, alto), Math.min(4, ab / 3, alto), 0, 0]);
        ctx.fill();
      });
    });
  } else {
    ctx.lineJoin = ctx.lineCap = 'round';
    // Las lecturas originales van cada 5 min: ese hueco no es falta de datos.
    const hueco = datos.unidad === 'momento' ? 11 : 1;
    // El primero va encima y mas grueso: es la referencia.
    for (let j = series.length - 1; j >= 0; j--) {
      ctx.strokeStyle = ctx.fillStyle = tinta(color(j));
      ctx.lineWidth = j ? 2 : 3;
      let previo = null;
      ctx.beginPath();
      series[j].forEach((v, i) => {
        if (v == null) return;
        if (previo != null && i - previo <= hueco) ctx.lineTo(X(i), Y(v)); else ctx.moveTo(X(i), Y(v));
        previo = i;
      });
      ctx.stroke();
      // Un punto suelto entre dos huecos no formaria linea.
      const hay = (i, d) => { for (let e = 1; e <= hueco; e++) if (series[j][i + d * e] != null) return true; return false; };
      series[j].forEach((v, i) => {
        if (v == null || (n > 62 && (hay(i, -1) || hay(i, 1)))) return;
        ctx.beginPath(); ctx.arc(X(i), Y(v), n > 31 ? 2.5 : 3.5, 0, 7); ctx.fill();
      });
    }
  }
  geo = { n, X, m, h, W, banda, series, conDato: [...Array(n).keys()].filter((i) => series.some((s) => s[i] != null)) };
  mostrar(elegido);
}

function mostrar(i) {
  const g = geo, ver = g && i != null && i < g.n;
  $('guia').hidden = $('globo').hidden = !ver;
  if (!ver) return;
  const x = VARIABLES[variable], px = g.X(i), globo = $('globo');
  Object.assign($('guia').style, { left: px + 'px', top: g.m.a + 'px', height: g.h + 'px' });
  globo.replaceChildren(nodo('strong', '', datos.eje[i]), ...datos.periodos.map((p, j) =>
    nodo('div', '', cuadro(j), titulo(p), nodo('b', '', conU(g.series[j][i], x)))));
  const cabe = px + 14 + globo.offsetWidth <= g.W;
  globo.style.left = Math.max(0, cabe ? px + 14 : px - 14 - globo.offsetWidth) + 'px';
  globo.style.top = g.m.a + 'px';
}

// El punto con datos mas cercano al cursor.
function cercano(ev) {
  if (!geo || !geo.conDato.length) return null;
  const i = (ev.clientX - $('grafica').getBoundingClientRect().left - geo.m.i) / geo.banda - .5;
  return geo.conDato.reduce((a, b) => Math.abs(b - i) < Math.abs(a - i) ? b : a);
}
$('grafica').addEventListener('pointermove', (ev) => mostrar(cercano(ev)));
$('grafica').addEventListener('pointerleave', () => mostrar(elegido));
$('grafica').addEventListener('click', (ev) => {
  const i = cercano(ev); elegido = i === elegido ? null : i; mostrar(elegido);
});
$('grafica').addEventListener('keydown', (ev) => {
  if (ev.key === 'Escape') { elegido = null; mostrar(null); return; }
  const d = { ArrowLeft: -1, ArrowRight: 1 }[ev.key];
  if (!d || !geo || !geo.conDato.length) return;
  ev.preventDefault();
  const k = geo.conDato.indexOf(elegido), u = geo.conDato.length - 1;
  elegido = geo.conDato[k < 0 ? (d > 0 ? 0 : u) : Math.min(u, Math.max(0, k + d))];
  mostrar(elegido);
});

// ---------- En que se parecen ----------
const rasgos = (l) => nodo('ul', '', ...l.map((r) => nodo('li', '', nodo('span', '',
  datos.unidad === 'momento' ? r.rasgo.replace(' promedio', '') : r.rasgo), nodo('b', '', r.valor))));
const plural = (u, n) => n === 1 ? NOMBRE_UNIDAD[u] : u === 'mes' ? 'meses' : NOMBRE_UNIDAD[u] + 's';

function pintarComun() {
  const s = datos.similitud, cuerpo = [];
  $('comun').hidden = !s;
  if (!s) return;
  const faltan = s.faltan.map((v, i) => !v.length ? null : titulo(datos.periodos[i]) +
    ` (${v.length === 5 ? 'todo' : v.map((k) => VARIABLES[k].txt.toLowerCase()).join(', ')})`).filter(Boolean);
  if (faltan.length) {
    cuerpo.push(nodo('p', 'nota ancho', `No se tiene en cuenta por falta de datos: ${faltan.join('; ')}.`));
  }
  s.puestos.forEach((q, i) => {
    if (!q.puesto) return;
    const [a, b] = [datos.periodos[0], datos.periodos[i + 1]];
    cuerpo.push(nodo('p', 'ancho', nodo('b', '', titulo(b)), ' es el número ',
      nodo('b', '', num(q.puesto, 0)), ` en parecido a ${titulo(a)}, entre ${num(q.de, 0)} ${plural(datos.unidad, q.de)} con datos completos.`));
  });
  const bloque = (t, l, vacio) => nodo('div', '', nodo('h3', '', t), l.length ? rasgos(l) : nodo('p', 'nota', vacio));
  cuerpo.push(bloque('Casi igual en', s.en_comun, 'Nada quedó casi igual entre todos.'),
    bloque('Muy distinto en', s.distintos, 'Ninguna diferencia grande.'));
  $('comun-cuerpo').replaceChildren(...cuerpo);
}

// ---------- Buscar parecidos ----------
let buscado = '';

function pintarBuscar() {
  const puede = !['momento', 'rango'].includes(unidad);
  $('buscar').hidden = !puede;
  if (!puede) return;
  const p = datos.periodos[0];
  $('t-buscar').textContent = `¿A qué otros ${plural(unidad, 2)} se parece ${titulo(p)}?`
    .replace('otros semanas', 'otras semanas');
  const clave = [unidad, horas, p.estacion, p.clave].join('|');
  if (clave !== buscado) { buscado = clave; $('parecidos').replaceChildren(); }
}

async function buscar() {
  const p = datos.periodos[0], clave = buscado, caja = $('parecidos'), b = $('btn-buscar');
  const q = new URLSearchParams({ unidad, p: `${p.estacion}:${p.clave}`, en: $('donde').value });
  if (horas !== '0-24') q.set('horas', horas);
  b.disabled = true;
  caja.replaceChildren(nodo('p', 'nota', 'Buscando en toda la historia…'));
  let j;
  try { j = await pedir('/api/v1/comparar/parecidos/?' + q); } catch (e) {
    j = { motivo: e instanceof TypeError ? 'No hay conexión con el servidor.' : e.message };
  }
  b.disabled = false;
  if (clave !== buscado) return;
  if (j.motivo || !j.parecidos.length) {
    caja.replaceChildren(nodo('p', 'nota', j.motivo || 'No hay otros con datos completos.')); return;
  }
  const v = j.valores;
  const resumen = (x) => `${x.t_avg} de promedio (${x.t_min} a ${x.t_max}), humedad ${x.h_avg}, ` +
    `viento ${x.v_avg}, radiación ${x.r_avg}, lluvia ${x.lluvia}`;
  caja.replaceChildren(
    nodo('p', 'nota', `Se revisaron ${num(j.revisados, 0)} ${plural(unidad, j.revisados)} con datos completos. ` +
      `${titulo(p)}: ${resumen(v)}.`),
    nodo('ol', 'lista-parecidos', ...j.parecidos.map((x, i) => {
      const otro = nodo('button', 'boton', 'Comparar');
      otro.type = 'button';
      otro.setAttribute('aria-label', 'Comparar con ' + x.etiqueta);
      otro.addEventListener('click', () => {
        if (periodos.length >= MAX) {
          $('error').textContent = `Ya hay ${MAX} periodos. Quita uno para agregar otro.`;
          $('t-elegir').scrollIntoView({ block: 'center' });
          return;
        }
        agregar({ est: x.estacion, clave: x.clave });
        $('t-grafica').scrollIntoView({ block: 'start' });
      });
      const nombres = (l) => l.map((r) => r.rasgo.toLowerCase()).join(', ');
      return nodo('li', 'parecido', nodo('h3', '', `${i + 1}. ${x.etiqueta} · ${x.nombre}`),
        nodo('p', '', resumen(x.valores)),
        nodo('p', '', nodo('b', '', 'En común: '), nombres(x.en_comun) || 'nada casi igual',
          ...(x.distintos.length ? [nodo('b', '', '. Muy distinto: '), nombres(x.distintos)] : []), '.'),
        otro);
    })));
}

// ---------- Descargar y compartir ----------
function csv() {
  const vs = Object.entries(VARIABLES);
  const celda = (t) => /[;"\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t;
  const filas = [['estacion', 'periodo', 'punto', ...vs.map(([k, x]) => `${k} (${x.u})`)]];
  datos.periodos.forEach((p) => p.puntos.forEach((q) => filas.push([p.nombre, p.etiqueta,
    datos.eje[q.i], ...vs.map(([k]) => q[k] == null ? '' : String(q[k]).replace('.', ','))])));
  const a = nodo('a');
  // BOM, punto y coma y coma decimal: asi lo abre bien Excel en espanol.
  a.href = URL.createObjectURL(new Blob(['\ufeff' + filas.map((f) => f.map(celda).join(';')).join('\r\n')],
    { type: 'text/csv;charset=utf-8' }));
  a.download = `comparacion_${unidad}.csv`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

$('csv').addEventListener('click', csv);
$('enlace').addEventListener('click', async () => {
  const b = $('enlace');
  try { await navigator.clipboard.writeText(location.href); b.textContent = 'Enlace copiado'; }
  catch (e) { b.textContent = 'Cópialo de la barra de direcciones'; }
  setTimeout(() => { b.textContent = 'Copiar enlace'; }, 2500);
});

// ---------- Botones ----------
document.querySelectorAll('#unidades button').forEach((b) => b.addEventListener('click', () => {
  if (b.dataset.unidad === unidad) return;
  const nueva = b.dataset.unidad, vistos = new Set();
  // Se conservan los periodos, traducidos al tipo nuevo y sin repetir.
  periodos = periodos.map((p) => ({ est: p.est, dia: p.dia || diaDe(p.clave) }))
    .map((p) => ({ ...p, clave: claveDesde(p.dia, nueva) }))
    .filter((p) => !vistos.has(p.est + p.clave) && vistos.add(p.est + p.clave));
  unidad = nueva;
  cargar(true);
}));
$('agregar').addEventListener('click', () => {
  const u = periodos[periodos.length - 1];
  // Una propuesta distinta de las que hay; luego se cambia a mano.
  let n = -1;
  while (periodos.some((p) => p.est === u.est && p.clave === mover(u.clave, n))) n--;
  agregar({ est: u.est, clave: mover(u.clave, n) });
});
$('anterior').addEventListener('click', () => {
  const u = periodos[periodos.length - 1];
  agregar({ est: u.est, clave: mover(u.clave, -1) });
});
$('cinco').addEventListener('click', () => {
  const b = periodos[0];
  periodos = [b];
  agregar(...[1, 2, 3, 4, 5].map((k) => ({ est: b.est, clave: mover(b.clave, -k) })));
});
$('otra').addEventListener('click', () => {
  const b = periodos[0];
  agregar({ est: ESTACIONES.find((e) => e.codigo !== b.est).codigo, clave: b.clave });
});
function ponerHoras(v) {
  const [a, b] = v.split('-').map(Number);
  if (a === b) { $('error').textContent = 'La hora final debe ser distinta de la inicial.'; return; }
  horas = v; cargar(true);
}
['hora-a', 'hora-b'].forEach((id) => $(id).addEventListener('change',
  () => ponerHoras(`${$('hora-a').value}-${$('hora-b').value}`)));
document.querySelectorAll('[data-horario]').forEach((b) =>
  b.addEventListener('click', () => ponerHoras(b.dataset.horario)));
$('btn-buscar').addEventListener('click', buscar);
$('donde').addEventListener('change', () => { ponerExcel(); if ($('parecidos').childElementCount) buscar(); });
$('variables').append(...Object.entries(VARIABLES).map(([k, x]) => {
  const b = nodo('button', '', x.txt);
  b.type = 'button'; b.dataset.variable = k;
  b.addEventListener('click', () => { variable = k; guardarEnlace(); pintarResultado(); });
  return b;
}));
document.addEventListener('cambio-tema', dibujar);
let espera;
window.addEventListener('resize', () => { clearTimeout(espera); espera = setTimeout(dibujar, 120); });

// ---------- Inicio: lo del enlace, o el ultimo dia frente al anio anterior ----------
const q = new URLSearchParams(location.search);
if (q.get('unidad') in NOMBRE_UNIDAD) unidad = q.get('unidad');
if (/^\d{1,2}-\d{1,2}$/.test(q.get('horas') || '')) horas = q.get('horas');
if (q.get('v') in VARIABLES) variable = q.get('v');
periodos = q.getAll('p').map((p) => ({ est: +p.split(':')[0], clave: p.slice(p.indexOf(':') + 1) }))
  .filter((p) => ESTACIONES.some((e) => e.codigo === p.est) && /^\d{4}/.test(p.clave)).slice(0, MAX);
if (!periodos.length) {
  const e = ESTACIONES[0], c = claveDesde(e.hasta, unidad);
  periodos = [{ est: e.codigo, clave: c }, { est: e.codigo, clave: mover(c, -1) }];
}
cargar(true);
})();
