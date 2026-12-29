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

function pintar(consolas) {
  caja.replaceChildren(...consolas.map((c) => {
    const a = nodo('a', 'consola panel');
    a.href = '/ambient/?consola=' + encodeURIComponent(c.device_id);
    const t = nodo('div', 'titulo');
    const estado = nodo('span', 'estado');
    estado.append(nodo('span', 'punto ' + (c.en_linea ? 'vivo' : 'muerto')),
      c.en_linea ? 'En vivo' : 'Desconectada');
    t.append(nodo('h2', '', c.nombre), estado);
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
    return a;
  }));
  if (!consolas.length) {
    caja.append(nodo('p', 'nota', 'Todavía no se ha conectado ninguna consola.'));
  }
}

pintar(JSON.parse(document.getElementById('inicial').textContent));
setInterval(async () => {
  if (document.hidden) return;
  try {
    const r = await fetch('/api/v1/ambient/consolas/');
    if (r.ok) pintar((await r.json()).consolas);
  } catch (e) { /* sin servidor: se deja lo ultimo que se vio */ }
}, 15000);
})();
