/* Lista de consolas (/ambient/): se refresca sola cada 15 s. */
(function () {
'use strict';
const caja = document.getElementById('consolas');
const num = (v, dec) => v == null ? '--' : Number(v).toLocaleString('es-CO',
  { minimumFractionDigits: dec, maximumFractionDigits: dec });

function nodo(etq, clase, texto) {
  const n = document.createElement(etq);
  if (clase) n.className = clase;
  if (texto != null) n.textContent = texto;
  return n;
}

let consolas = [], visto = '';

function pintar(lista) {
  consolas = lista;
  // Si nada visible cambio no se redibuja: no se pierde el foco del teclado.
  const huella = JSON.stringify(lista.map((c) => ({ ...c, hace_seg: 0, ultimo_reporte: !!c.ultimo_reporte })));
  if (huella === visto) return;
  visto = huella;
  caja.replaceChildren(...lista.map((c) => {
    const a = nodo('article', 'consola panel');
    const enlace = nodo('a', '', c.nombre);
    enlace.href = '/ambient/?consola=' + encodeURIComponent(c.device_id);
    const h = nodo('h2');
    h.append(enlace);
    const t = nodo('div', 'titulo');
    const estado = nodo('span', 'estado');
    estado.append(nodo('span', 'punto ' + (c.en_linea ? 'vivo' : c.ultimo_reporte ? 'muerto' : 'viejo')),
      c.en_linea ? (c.copia ? 'Enviando datos' : 'En vivo') : c.ultimo_reporte ? 'Desconectada' : 'Esperando datos');
    t.append(h, estado);
    const fecha = c.timestamp && new Date(c.timestamp).toLocaleString('es-CO',
      { timeZone: 'America/Bogota', dateStyle: 'long', timeStyle: 'short' });
    const d = nodo('div', 'datos');
    [[num(c.temperatura, 1) + ' °C', 'temperatura'],
      [num(c.humedad_relativa, 0) + ' %', 'humedad'],
      [num(c.velocidad_viento == null ? null : c.velocidad_viento * 3.6, 1)
        + ' km/h', 'viento']].forEach(([v, k]) => {
      const s = nodo('span'); s.append(nodo('b', '', v), ' ' + k); d.append(s);
    });
    a.append(t, nodo('p', '', fecha ? 'Última lectura: ' + fecha
      : 'Todavía no ha enviado lecturas'), d);
    if (window.accionesConsola) a.append(window.accionesConsola(c));
    return a;
  }));
  if (!lista.length) {
    caja.append(nodo('p', 'nota', 'Todavía no se ha conectado ninguna consola.'));
  }
}

async function actualizar() {
  try {
    const r = await fetch('/api/v1/ambient/consolas/');
    if (r.ok) pintar((await r.json()).consolas);
  } catch (e) { /* sin servidor: se deja lo ultimo que se vio */ }
}

window.listaConsolas = {
  actualizar,
  buscar: (id) => consolas.find((c) => c.device_id === id),
  redibujar: () => { visto = ''; pintar(consolas); },
};
pintar(JSON.parse(document.getElementById('inicial').textContent));
setInterval(() => { if (!document.hidden) actualizar(); }, 15000);
})();
