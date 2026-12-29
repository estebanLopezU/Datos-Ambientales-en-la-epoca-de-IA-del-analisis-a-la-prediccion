/* Agregar, editar, eliminar y probar consolas (solo en el PC del servidor). */
(function () {
'use strict';
const $ = (id) => document.getElementById(id);
const BASE = '/api/v1/ambient/consolas/';
const dlg = { form: $('dlg-consola'), eliminar: $('dlg-eliminar'), probar: $('dlg-probar') };
const form = $('form-consola'), formEliminar = $('form-eliminar');
let actual = null;          // consola que se edita, elimina o prueba

function nodo(etq, clase, ...hijos) {
  const n = document.createElement(etq);
  if (clase) n.className = clase;
  n.append(...hijos);
  return n;
}
const url = (accion, id) => BASE + accion + '/' +
  (id == null ? '' : '?consola=' + encodeURIComponent(id));

async function enviar(accion, id, datos) {
  try {
    const r = await fetch(url(accion, id), {
      method: 'POST', body: datos,
      headers: { 'X-CSRFToken': form.elements.csrfmiddlewaretoken.value },
    });
    return await r.json();
  } catch (e) {
    return { ok: false, error: 'No se pudo guardar: el servidor no respondió.' };
  }
}

function mostrarErrores(f, j) {
  const errores = j && !j.ok ? j.errores || { general: [j.error] } : {};
  let primero = null;
  f.querySelectorAll('[data-error]').forEach((p) => {
    const e = errores[p.dataset.error];
    p.textContent = e ? e.join(' ') : '';
    const campo = f.elements[p.dataset.error];
    if (!campo || !campo.setAttribute) return;
    if (e) { campo.setAttribute('aria-invalid', 'true'); primero = primero || campo; }
    else campo.removeAttribute('aria-invalid');
  });
  if (primero) primero.focus();
}

// Evita el doble envio mientras responde el servidor.
async function ocupado(f, tarea) {
  const b = f.querySelector('button:not([type="button"])');
  if (b.disabled) return;
  b.disabled = true;
  try { await tarea(); } finally { b.disabled = false; }
}

// ---------- Agregar y editar ----------
function abrirForm(c) {
  actual = c || null;
  form.reset();
  mostrarErrores(form, null);
  $('dlg-titulo').textContent = c ? 'Editar ' + c.nombre : 'Agregar consola';
  const id = form.elements.device_id;
  id.disabled = !!c;
  if (c) {
    const valores = { device_id: c.device_id, nombre: c.nombre, ip: c.ip_origen,
      umbral_min: c.umbral_min, lugar: c.lugar, latitud: c.latitud,
      longitud: c.longitud, prediccion: c.prediccion };
    Object.entries(valores).forEach(([k, v]) => { form.elements[k].value = v ?? ''; });
  }
  dlg.form.showModal();
  (c ? form.elements.nombre : id).focus();
}

form.addEventListener('submit', (ev) => {
  ev.preventDefault();
  ocupado(form, async () => {
    const editando = actual;
    const j = await enviar(editando ? 'editar' : 'crear',
      editando ? editando.device_id : null, new FormData(form));
    mostrarErrores(form, j);
    if (!j.ok) return;
    dlg.form.close();
    await window.listaConsolas.actualizar();
    if (!editando) abrirProbar(j.consola, j.recuperada);
  });
});

// ---------- Eliminar ----------
const borraTodo = () => formEliminar.elements.borrar_datos.value === '1';

function abrirEliminar(c) {
  actual = c;
  formEliminar.reset();
  mostrarErrores(formEliminar, null);
  $('eli-titulo').textContent = '¿Eliminar ' + c.nombre + '?';
  $('caja-confirmar').hidden = true;
  $('caja-confirmar').querySelector('label').textContent =
    'Para confirmar, escribe ' + c.device_id;
  dlg.eliminar.showModal();
}
formEliminar.addEventListener('change', () => { $('caja-confirmar').hidden = !borraTodo(); });
formEliminar.addEventListener('submit', (ev) => {
  ev.preventDefault();
  ocupado(formEliminar, async () => {
    const j = await enviar('eliminar', actual.device_id, new FormData(formEliminar));
    mostrarErrores(formEliminar, j);
    if (!j.ok) return;
    dlg.eliminar.close();
    window.listaConsolas.actualizar();
  });
});

// ---------- Probar la conexion ----------
let turno = 0, reloj = null;

const paso = (clase, texto) => nodo('li', '', nodo('span', 'punto ' + clase), nodo('span', '', texto));

function pintarPrueba(j) {
  const pasos = [];
  if (j.reporta) {
    pasos.push(paso('vivo', 'Está conectada y enviando datos.'));
  } else {
    if (j.responde === true) pasos.push(paso('vivo', `Responde en la red (${j.ip}).`));
    else if (j.responde === false) {
      pasos.push(paso('muerto', `No responde en ${j.ip}. Revisa que esté encendida, en la misma red y que la IP sea esa.`));
    } else pasos.push(paso('viejo', 'No tiene IP guardada, así que no se puede buscar en la red.'));
    pasos.push(paso(j.hace_seg == null ? 'viejo' : 'muerto', j.hace_seg == null
      ? 'Todavía no ha enviado ningún dato.' : 'Ahora mismo no está enviando datos.'));
    if (j.otra) {
      pasos.push(paso('viejo', `Desde esa misma IP está enviando datos «${j.otra}». ` +
        `Si es el mismo aparato, pon el identificador ${j.device_id} en la consola.`));
    }
    if (!j.servidor_aceptado) {
      pasos.push(paso('muerto', `El servidor todavía no acepta la dirección ${j.servidor}. Reinícialo y prueba otra vez.`));
    }
  }
  $('pro-pasos').replaceChildren(...pasos);
  const guia = $('pro-guia');
  if (j.reporta) { guia.replaceChildren(); return; }
  const dl = nodo('dl', '');
  [['Protocolo', 'Wunderground'], ['Servidor', j.servidor], ['Puerto', j.puerto],
    ['Ruta', '/weatherstation/updateweatherstation.php'],
    ['Identificador (ID)', j.device_id]].forEach(([k, v]) => {
    dl.append(nodo('dt', '', k), nodo('dd', '', nodo('code', '', v)));
  });
  guia.replaceChildren(nodo('h3', '', 'Pon esto en la consola, en Custom Server'), dl,
    nodo('p', 'nota', 'Deja esta ventana abierta: avisa sola cuando llegue el primer dato.'));
}

async function probar() {
  const mio = ++turno;
  clearTimeout(reloj);
  let j = null;
  try {
    const r = await fetch(url('probar', actual.device_id));
    j = await r.json();
  } catch (e) { /* se avisa abajo */ }
  if (mio !== turno || !dlg.probar.open) return;
  if (j && j.ok) pintarPrueba(j);
  else $('pro-pasos').replaceChildren(paso('muerto', (j && j.error) || 'El servidor no respondió.'));
  if (j && j.reporta) window.listaConsolas.actualizar();
  else reloj = setTimeout(probar, 10000);
}

function abrirProbar(c, recuperada) {
  actual = c;
  $('pro-titulo').textContent = 'Conexión de ' + c.nombre;
  $('pro-guia').replaceChildren(...(recuperada
    ? [nodo('p', 'nota', 'Se recuperó con las lecturas que ya tenía.')] : []));
  $('pro-pasos').replaceChildren(paso('', 'Buscando la consola…'));
  dlg.probar.showModal();
  probar();
}
$('pro-otra').addEventListener('click', () => {
  $('pro-pasos').replaceChildren(paso('', 'Buscando la consola…'));
  probar();
});
dlg.probar.addEventListener('close', () => { turno++; clearTimeout(reloj); });

// ---------- Botones ----------
document.querySelectorAll('[data-cerrar]').forEach((b) =>
  b.addEventListener('click', () => b.closest('dialog').close()));
$('agregar').addEventListener('click', () => abrirForm());

window.accionesConsola = (c) => nodo('div', 'acciones', ...[
  ['Probar conexión', abrirProbar], ['Editar', abrirForm], ['Eliminar', abrirEliminar],
].map(([texto, abrir]) => {
  const b = nodo('button', 'boton', texto);
  b.type = 'button';
  b.setAttribute('aria-label', `${texto}: ${c.nombre}`);
  // La lista pudo refrescarse: se abre con los datos de ahora.
  b.addEventListener('click', () => abrir(window.listaConsolas.buscar(c.device_id) || c));
  return b;
}));
window.listaConsolas.redibujar();

const editar = new URLSearchParams(location.search).get('editar');
if (editar) {
  history.replaceState(null, '', '/ambient/');
  const c = window.listaConsolas.buscar(editar);
  if (c) abrirForm(c);
}
})();
