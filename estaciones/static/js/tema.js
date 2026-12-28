/* Modo claro / oscuro. La eleccion se guarda en este navegador.
   El tema inicial lo pone un script en <head> para que no parpadee. */
(function () {
'use strict';
const raiz = document.documentElement;
const boton = document.getElementById('boton-tema');

function pintar() {
  const oscuro = raiz.dataset.tema === 'oscuro';
  boton.querySelector('span').textContent = oscuro ? 'Modo claro' : 'Modo oscuro';
  boton.querySelector('use').setAttribute('href', oscuro ? '#i-sol' : '#i-luna');
}

boton.addEventListener('click', () => {
  raiz.dataset.tema = raiz.dataset.tema === 'oscuro' ? 'claro' : 'oscuro';
  try { localStorage.setItem('tema', raiz.dataset.tema); } catch (e) { /* navegacion privada */ }
  pintar();
  document.dispatchEvent(new Event('cambio-tema'));   // las graficas se redibujan
});
pintar();

// En el celular el menu es una fila: que se vea la seccion actual.
const menu = document.querySelector('.menu');
const activo = menu && menu.querySelector('.activo');
if (activo) menu.scrollLeft = activo.offsetLeft - 12;
})();
