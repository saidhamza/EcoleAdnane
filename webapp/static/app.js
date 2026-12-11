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
  const langRoot = document.querySelector('.sanad-top');
  const courseLang = (langRoot && langRoot.getAttribute('data-lang')) || 'fr';
  const speechLang = courseLang === 'ar' ? 'ar-SA' : (courseLang === 'en' ? 'en-US' : 'fr-FR');
  let voices = [];
  const loadVoices = () => {
    voices = window.speechSynthesis ? window.speechSynthesis.getVoices() : [];
  };
  loadVoices();
  if (window.speechSynthesis) window.speechSynthesis.onvoiceschanged = loadVoices;
  const pickMicrosoftVoice = () => {
    const prefix = speechLang.split('-')[0].toLowerCase();
    const matching = voices.filter((v) => (v.lang || '').toLowerCase().startsWith(prefix));
    return matching.find((v) => /microsoft/i.test(v.name)) || matching.find((v) => !/google/i.test(v.name)) || null;
  };
  let speakingButton = null;
  const resetButton = (btn) => { if (btn) btn.textContent = '🔊 Écouter'; };
  const speakClient = (text, btn) => {
    if (!window.speechSynthesis || !text) return false;
    const voice = pickMicrosoftVoice();
    if (!voice) return false;
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = voice.lang || speechLang;
    utterance.voice = voice;
    utterance.rate = 0.97;
    utterance.onend = () => { if (btn) resetButton(btn); };
    utterance.onerror = () => { if (btn) resetButton(btn); };
    speakingButton = btn;
    window.speechSynthesis.speak(utterance);
    if (btn) btn.textContent = '⏸️ Arrêter';
    return true;
  };
  const playServerAudio = (btn) => {
    let audio = btn._eaAudio;
    if (!audio) {
      audio = new Audio(btn.getAttribute('data-audio-src'));
      btn._eaAudio = audio;
      audio.addEventListener('ended', () => resetButton(btn));
      audio.addEventListener('error', () => { btn.textContent = 'Audio indisponible'; });
    }
    if (audio.paused) {
      document.querySelectorAll('audio').forEach((a) => a.pause());
      audio.play().then(() => { btn.textContent = '⏸️ Arrêter'; }).catch(() => { btn.textContent = '▶️ Écouter'; });
    } else {
      audio.pause();
      resetButton(btn);
    }
  };
  document.querySelectorAll('[data-audio-src]').forEach((btn) => {
    btn.addEventListener('click', () => {
      if (window.speechSynthesis && window.speechSynthesis.speaking) {
        window.speechSynthesis.cancel();
        if (speakingButton) resetButton(speakingButton);
        speakingButton = null;
        if (btn._eaAudio && !btn._eaAudio.paused) { btn._eaAudio.pause(); resetButton(btn); }
        return;
      }
      const bubble = btn.closest('.bubble');
      const text = bubble ? (bubble.querySelector('.bubble-content')?.innerText || '') : '';
      if (!speakClient(text, btn)) playServerAudio(btn);
    });
  });
  const autoToggle = document.getElementById('sanad-auto-tts');
  if (autoToggle) {
    autoToggle.checked = localStorage.getItem('ea-tts-auto') === '1';
    const autoPlay = () => {
      if (!autoToggle.checked) return;
      const bubbles = document.querySelectorAll('.bubble-row.assistant .bubble');
      const last = bubbles[bubbles.length - 1];
      if (!last) return;
      const btn = last.querySelector('.audio-btn');
      const key = 'ea-spoken-' + (langRoot?.getAttribute('data-course-id') || '') + '-' + last.getAttribute('data-msg-key');
      if (sessionStorage.getItem(key)) return;
      const text = last.querySelector('.bubble-content')?.innerText || '';
      if (!text) return;
      const spoke = speakClient(text, btn);
      if (!spoke && btn) playServerAudio(btn);
      sessionStorage.setItem(key, '1');
    };
    autoToggle.addEventListener('change', () => {
      localStorage.setItem('ea-tts-auto', autoToggle.checked ? '1' : '0');
      if (!autoToggle.checked) {
        if (window.speechSynthesis) window.speechSynthesis.cancel();
        return;
      }
      autoPlay();
    });
    setTimeout(autoPlay, 700);
  }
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

(function () {
  const mic = document.getElementById('sanad-mic');
  const form = document.getElementById('sanad-composer');
  if (!mic || !form) return;
  const area = form.querySelector('textarea[name="message"]');
  const root = document.querySelector('.sanad-top');
  const lang = (root && root.getAttribute('data-lang')) || 'fr';
  const endpoint = root && root.getAttribute('data-audio-endpoint');
  const langCode = lang === 'ar' ? 'ar-MA' : (lang === 'en' ? 'en-US' : 'fr-FR');
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  let recognition = null;
  let recorder = null;
  let chunks = [];
  let stream = null;
  let active = false;

  function setState(on) {
    active = on;
    mic.classList.toggle('recording', on);
    mic.textContent = on ? '⏹️' : '🎤';
    mic.setAttribute('aria-pressed', on ? 'true' : 'false');
    mic.title = on ? 'Arrêter l’enregistrement' : 'Parler à Sanad';
  }
  function fill(text) {
    if (!text) return;
    area.value = text.trim();
    area.focus();
    area.dispatchEvent(new Event('input', { bubbles: true }));
  }
  async function uploadRecording(blob) {
    if (!endpoint) return;
    const data = new FormData();
    const ext = (blob.type || '').includes('wav') ? 'wav' : 'webm';
    data.append('audio', blob, 'sanad_voice.' + ext);
    try {
      const response = await fetch(endpoint, { method: 'POST', body: data, credentials: 'same-origin' });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok || !payload.transcript) throw new Error(payload.error || 'Transcription indisponible.');
      fill(payload.transcript);
    } catch (e) {
      alert('Micro indisponible : ' + e.message);
    }
  }
  async function startRecorder() {
    if (!navigator.mediaDevices || !window.MediaRecorder) {
      alert('Le micro n’est pas disponible dans ce navigateur.');
      return;
    }
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      chunks = [];
      recorder = new MediaRecorder(stream);
      recorder.ondataavailable = (event) => { if (event.data && event.data.size) chunks.push(event.data); };
      recorder.onstop = () => {
        const blob = new Blob(chunks, { type: recorder.mimeType || 'audio/webm' });
        stream.getTracks().forEach((track) => track.stop());
        setState(false);
        uploadRecording(blob);
      };
      recorder.start();
      setState(true);
    } catch (e) {
      alert('Autorisez le microphone pour parler à Sanad.');
    }
  }
  function startRecognition() {
    if (!SR) { startRecorder(); return; }
    recognition = new SR();
    recognition.lang = langCode;
    recognition.interimResults = true;
    recognition.continuous = false;
    recognition.onresult = (event) => {
      let transcript = '';
      for (let i = 0; i < event.results.length; i++) transcript += event.results[i][0].transcript;
      fill(transcript);
    };
    recognition.onerror = (event) => {
      setState(false);
      if (event.error === 'not-allowed' || event.error === 'service-not-allowed') {
        alert('Autorisez le microphone pour parler à Sanad.');
      } else if (event.error === 'network' || event.error === 'audio-capture') {
        startRecorder();
      }
    };
    recognition.onend = () => setState(false);
    recognition.start();
    setState(true);
  }
  mic.addEventListener('click', () => {
    if (active) {
      if (recognition) { try { recognition.stop(); } catch (e) {} recognition = null; }
      else if (recorder && recorder.state === 'recording') recorder.stop();
      setState(false);
      return;
    }
    startRecognition();
  });
})();
