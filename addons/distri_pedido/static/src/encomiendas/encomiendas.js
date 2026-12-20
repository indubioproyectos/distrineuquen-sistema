/* 19.0.1.129.131: «Encomiendas» (controllers/encomiendas.py,
   views/encomiendas_app.xml). The page works without this file: every
   action is a form post (WhatsApp in a new tab) and a thumbnail opens the
   photo. With it:
   - «Enviar por WhatsApp» / «Reenviar» open the tab first (so the phone
     does not block it), post with fetch (X-Distri-Fetch) and send that tab
     to the wa.me link the server answers; then the list reloads, already
     «Avisada»; an error shows in the banner and closes the tab;
   - a thumbnail shows the guide big in the kit's sheet, with «Descargar». */
(function () {
  'use strict';
  var doc = document;

  function sendWhatsApp(form) {
    return function (ev) {
      if (!window.fetch || !window.DN) { return; }
      ev.preventDefault();
      var button = form.querySelector('button');
      var tab = window.open('', '_blank');
      if (button) { button.disabled = true; }
      fetch(form.action, {method: 'POST', body: new FormData(form), credentials: 'same-origin',
                          headers: {'X-Distri-Fetch': '1'}})
        .then(function (res) { return res.json(); })
        .then(function (data) {
          if (!data.ok) { throw new Error(data.error || 'No se pudo enviar.'); }
          if (tab) { tab.location.href = data.url; } else { location.href = data.url; return; }
          location.reload();
        })
        .catch(function (err) {
          if (tab) { tab.close(); }
          if (button) { button.disabled = false; }
          window.DN.banner(err.message || 'No se pudo enviar.', 'err');
        });
    };
  }

  function init() {
    var DN = window.DN;
    Array.prototype.forEach.call(doc.querySelectorAll('form[data-enc-wa]'), function (form) {
      form.addEventListener('submit', sendWhatsApp(form));
    });
    var zoom = doc.getElementById('enc-zoom');
    if (!zoom || !DN || !DN.sheet) { return; }
    zoom.hidden = false;
    var sheet = DN.sheet(zoom);
    var img = zoom.querySelector('[data-enc-zoom-img]');
    sheet.onclose = function () { img.removeAttribute('src'); };
    Array.prototype.forEach.call(doc.querySelectorAll('a[data-enc-zoom]'), function (a) {
      a.addEventListener('click', function (ev) {
        if (ev.ctrlKey || ev.metaKey || ev.shiftKey) { return; }
        ev.preventDefault();
        img.src = a.getAttribute('data-enc-zoom');
        zoom.querySelector('[data-enc-zoom-n]').textContent = a.getAttribute('data-enc-number');
        zoom.querySelector('[data-enc-zoom-dl]').href = a.getAttribute('data-enc-download');
        sheet.open();
      });
    });
  }
  if (doc.readyState === 'loading') { doc.addEventListener('DOMContentLoaded', init); } else { init(); }
})();
