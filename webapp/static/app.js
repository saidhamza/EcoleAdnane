(function () {
  const root = document.documentElement;
  const saved = localStorage.getItem('ea-theme');
  if (saved) root.setAttribute('data-theme', saved);
  const toggle = document.getElementById('theme-toggle');
  if (toggle) {
    const sync = () => { toggle.textContent = root.getAttribute('data-theme') === 'light' ? '🌙' : '☀️'; };
    sync();
    toggle.addEventListener('click', () => {
      const next = root.getAttribute('data-theme') === 'light' ? 'dark' : 'light';
      root.setAttribute('data-theme', next);
      localStorage.setItem('ea-theme', next);
      sync();
    });
  }
  document.querySelectorAll('[data-audio-src]').forEach((btn) => {
    let audio = null;
    btn.addEventListener('click', () => {
      if (!audio) {
        audio = new Audio(btn.getAttribute('data-audio-src'));
        audio.addEventListener('ended', () => { btn.textContent = '🔊 Écouter'; });
        audio.addEventListener('error', () => { btn.textContent = 'Audio indisponible'; });
      }
      if (audio.paused) {
        window.document.querySelectorAll('audio').forEach((a) => a.pause());
        audio.play();
        btn.textContent = '⏸️ Arrêter';
      } else {
        audio.pause();
        btn.textContent = '🔊 Écouter';
      }
    });
  });
})();

document.querySelectorAll('[data-concept-search]').forEach((input) => {
  input.addEventListener('input', () => {
    const query = input.value.trim().toLowerCase();
    document.querySelectorAll('[data-concept-section]').forEach((section) => {
      let visible = 0;
      section.querySelectorAll('[data-concept-text]').forEach((item) => {
        const match = !query || (item.getAttribute('data-concept-text') || '').includes(query);
        item.style.display = match ? '' : 'none';
        if (match) visible += 1;
      });
      section.style.display = visible ? '' : 'none';
    });
  });
});

(function () {
  const stack = document.getElementById('toast-stack');
  if (!stack) return;
  let busy = false;
  async function poll() {
    if (busy) return;
    busy = true;
    try {
      const response = await fetch('/api/notifications', { credentials: 'same-origin', cache: 'no-store' });
      if (!response.ok) return;
      const data = await response.json();
      const jobs = data.jobs || [];
      if (!jobs.length) return;
      const ids = [];
      jobs.forEach((job) => {
        ids.push(job.id);
        const toast = document.createElement('div');
        toast.className = 'toast ' + (job.status === 'error' ? 'toast-error' : 'toast-success');
        const title = document.createElement('strong');
        title.textContent = job.status === 'error' ? '⚠️ Génération interrompue' : '✅ C’est prêt !';
        const label = document.createElement('span');
        label.textContent = (job.label || 'Votre support') + (job.message ? ' — ' + job.message : '');
        toast.appendChild(title);
        toast.appendChild(label);
        if (job.url) {
          const link = document.createElement('a');
          link.href = job.url;
          link.textContent = 'Ouvrir';
          toast.appendChild(link);
        }
        const close = document.createElement('button');
        close.type = 'button';
        close.textContent = '×';
        close.addEventListener('click', () => toast.remove());
        toast.appendChild(close);
        stack.appendChild(toast);
        setTimeout(() => toast.remove(), 15000);
      });
      await fetch('/api/notifications/ack', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ids }),
      });
    } catch (e) {
    } finally {
      busy = false;
    }
  }
  setTimeout(poll, 1200);
  setInterval(poll, 7000);
})();

(function () {
  const chat = document.getElementById('sanad-chat');
  if (chat) window.scrollTo({ top: document.body.scrollHeight, behavior: 'auto' });
  const form = document.getElementById('sanad-composer');
  if (!form) return;
  form.addEventListener('submit', () => {
    const btn = form.querySelector('button.btn-primary');
    if (btn) { btn.disabled = true; btn.textContent = 'Sanad réfléchit…'; }
    const typing = document.createElement('div');
    typing.className = 'bubble-row assistant';
    typing.innerHTML = '<div class="chat-avatar">🤖</div><div class="bubble assistant"><div class="bubble-role">Sanad</div><div class="typing-dots"><span></span><span></span><span></span></div></div>';
    if (chat) chat.appendChild(typing);
    if (chat) typing.scrollIntoView({ behavior: 'smooth', block: 'end' });
  });
})();
