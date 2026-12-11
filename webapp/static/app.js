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
  document.querySelectorAll('[data-speak]').forEach((btn) => {
    btn.addEventListener('click', () => {
      if (!('speechSynthesis' in window)) return;
      window.speechSynthesis.cancel();
      const utterance = new SpeechSynthesisUtterance(btn.getAttribute('data-speak'));
      utterance.lang = document.documentElement.lang === 'ar' ? 'ar-MA' : 'fr-FR';
      window.speechSynthesis.speak(utterance);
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
