(function () {
  const host = document.getElementById('pdf-viewer');
  if (!host) return;
  if (!window.pdfjsLib) {
    const status = host.querySelector('.pdf-status');
    if (status) status.innerHTML = '<div class="alert error">Visionneuse indisponible. <a href="' + host.getAttribute('data-src') + '" target="_blank">Ouvrir le PDF</a></div>';
    return;
  }
  const url = host.getAttribute('data-src');
  if (!url) return;
  const stage = host.querySelector('.pdf-stage');
  const status = host.querySelector('.pdf-status');
  const pageLabel = host.querySelector('.pdf-page-label');
  const zoomLabel = host.querySelector('.pdf-zoom-label');
  let pdf = null;
  let scale = 1.2;
  let currentPage = 1;
  let rendering = false;
  let canvases = [];

  pdfjsLib.GlobalWorkerOptions.workerSrc = '/assets/vendor/pdf.worker.min.js?v=2';

  function updateUi() {
    if (pageLabel) pageLabel.textContent = 'Page ' + currentPage + ' / ' + (pdf ? pdf.numPages : 0);
    if (zoomLabel) zoomLabel.textContent = Math.round(scale * 100) + '%';
  }

  async function renderAll() {
    if (!pdf) return;
    stage.innerHTML = '';
    canvases = [];
    for (let pageNumber = 1; pageNumber <= pdf.numPages; pageNumber++) {
      const page = await pdf.getPage(pageNumber);
      const viewport = page.getViewport({ scale: scale });
      const outputScale = Math.min(2, window.devicePixelRatio || 1);
      const wrap = document.createElement('div');
      wrap.className = 'pdf-page';
      wrap.dataset.page = String(pageNumber);
      const canvas = document.createElement('canvas');
      canvas.width = Math.floor(viewport.width * outputScale);
      canvas.height = Math.floor(viewport.height * outputScale);
      canvas.style.width = viewport.width + 'px';
      canvas.style.height = viewport.height + 'px';
      wrap.appendChild(canvas);
      const number = document.createElement('div');
      number.className = 'pdf-page-number';
      number.textContent = 'Page ' + pageNumber;
      wrap.appendChild(number);
      stage.appendChild(wrap);
      const ctx = canvas.getContext('2d');
      const task = page.render({
        canvasContext: ctx,
        viewport,
        transform: outputScale !== 1 ? [outputScale, 0, 0, outputScale, 0, 0] : null,
      });
      await task.promise;
      canvases.push(wrap);
    }
    currentPage = 1;
    updateUi();
  }

  async function init() {
    try {
      status.textContent = 'Chargement du cours original…';
      const response = await fetch(url, { credentials: 'same-origin' });
      if (!response.ok) throw new Error('HTTP ' + response.status);
      const data = await response.arrayBuffer();
      pdf = await pdfjsLib.getDocument({ data }).promise;
      await renderAll();
      status.textContent = '';
      host.classList.add('ready');
      if (host.querySelector('.pdf-total')) host.querySelector('.pdf-total').textContent = pdf.numPages + ' page(s)';
    } catch (e) {
      status.innerHTML = '<div class="alert error">Impossible d’afficher le PDF intégré. <a href="' + url + '" target="_blank">Ouvrir le fichier</a></div>';
    }
  }

  host.querySelectorAll('[data-pdf-prev]').forEach((btn) => btn.addEventListener('click', () => {
    if (!pdf) return;
    currentPage = Math.max(1, currentPage - 1);
    const target = canvases[currentPage - 1];
    if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' });
    updateUi();
  }));
  host.querySelectorAll('[data-pdf-next]').forEach((btn) => btn.addEventListener('click', () => {
    if (!pdf) return;
    currentPage = Math.min(pdf.numPages, currentPage + 1);
    const target = canvases[currentPage - 1];
    if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' });
    updateUi();
  }));
  host.querySelectorAll('[data-pdf-zoom]').forEach((btn) => btn.addEventListener('click', () => {
    const delta = Number(btn.getAttribute('data-pdf-zoom'));
    scale = Math.max(0.6, Math.min(2.5, scale + delta));
    if (pdf) renderAll();
    updateUi();
  }));
  host.querySelectorAll('[data-pdf-fullscreen]').forEach((btn) => btn.addEventListener('click', async () => {
    try {
      if (document.fullscreenElement) {
        await document.exitFullscreen();
      } else if (host.requestFullscreen) {
        await host.requestFullscreen();
      }
    } catch (e) {}
  }));
  document.addEventListener('fullscreenchange', () => {
    host.querySelectorAll('[data-pdf-fullscreen]').forEach((btn) => {
      btn.textContent = document.fullscreenElement ? '⛶ Quitter le plein écran' : '⛶ Plein écran';
    });
  });

  init();
})();
