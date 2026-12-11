"""Simulation interactive sûre, construite à partir du cours et du quiz existants."""

import html
import json
import re
from typing import Any, Dict, List, Optional

LABELS = {
    "ar": {
        "kicker": "مُخْتَبَرٌ تَفَاعُلِيٌّ",
        "intro": "اِسْتَكْشِفْ الدَّرْسَ خُطْوَةً بِخُطْوَة",
        "start": "اِبْدَأِ الِاسْتِكْشَاف",
        "next": "التالي",
        "prev": "السابق",
        "finish": "إِنْهَاء",
        "concepts": "المفاهيم الأساسية",
        "click": "اِنْقُرْ عَلَى الْبِطَاقَةِ لِكَشْفِ الشَّرْح",
        "quiz": "اِخْتَبِرْ نَفْسَك",
        "choices": "مَاذَا لَوْ…؟",
        "launch": "تَشْغِيلُ الْمُحَاكَاة",
        "correct": "أَحْسَنْت! إِجَابَةٌ صَحِيحَة",
        "wrong": "حَاوِلْ مَرَّةً أُخْرَى",
        "score": "النَّتِيجَة",
        "restart": "إِعَادَة",
    },
    "en": {
        "kicker": "INTERACTIVE LAB",
        "intro": "Explore the lesson step by step",
        "start": "Start exploring",
        "next": "Next",
        "prev": "Previous",
        "finish": "Finish",
        "concepts": "Key concepts",
        "click": "Tap a card to reveal the explanation",
        "quiz": "Test yourself",
        "choices": "What if…?",
        "launch": "Launch simulation",
        "correct": "Correct!",
        "wrong": "Not quite, try again",
        "score": "Score",
        "restart": "Restart",
    },
    "fr": {
        "kicker": "LABORATOIRE INTERACTIF",
        "intro": "Explore le cours étape par étape",
        "start": "Commencer l'exploration",
        "next": "Suivant",
        "prev": "Précédent",
        "finish": "Terminer",
        "concepts": "Notions clés",
        "click": "Clique sur une carte pour révéler l'explication",
        "quiz": "Teste-toi",
        "choices": "Et si… ?",
        "launch": "Lancer la simulation",
        "correct": "Bonne réponse !",
        "wrong": "Pas encore, réessaie",
        "score": "Score",
        "restart": "Recommencer",
    },
}


def _clean(value: str) -> str:
    value = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", value or "")
    value = value.replace("**", "").replace("__", "").replace("`", "")
    return re.sub(r"\s+", " ", value).strip()


def _sections(markdown: str, fallback_title: str) -> List[Dict[str, Any]]:
    sections: List[Dict[str, Any]] = []
    current = {"title": fallback_title, "items": []}
    for raw in (markdown or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("## ") or line.startswith("### "):
            if current["items"]:
                sections.append(current)
            current = {"title": _clean(re.sub(r"^#{2,3}\s*", "", line)), "items": []}
            continue
        if line.startswith(("- ", "* ", "+ ")):
            text = _clean(line[2:])
            term = text
            detail = ""
            match = re.match(r"^(.{1,120}?)\s*[:：]\s*(.+)$", text)
            if match:
                term, detail = match.group(1).strip(), match.group(2).strip()
            elif len(text) > 90:
                term, detail = text[:85].rstrip() + "…", text
            current["items"].append({"term": term, "detail": detail})
    if current["items"]:
        sections.append(current)
    return [s for s in sections if s["items"]][:4]


def build_safe_simulation(
    course: Dict[str, Any],
    mindmap_markdown: str,
    summary_markdown: str,
    quiz: Dict[str, Any] | None,
    ai_spec: Dict[str, Any] | None = None,
) -> str:
    language = (course.get("language") or "fr").lower()
    labels = LABELS.get(language, LABELS["fr"])
    rtl = language == "ar"
    title = _clean(course.get("title") or "Cours")
    subject = html.escape(course.get("subject") or "Général")
    sections = _sections(mindmap_markdown or summary_markdown, labels["concepts"])
    questions = []
    for q in (quiz or {}).get("questions") or []:
        if isinstance(q, dict) and q.get("question") and isinstance(q.get("options"), list):
            questions.append({
                "question": _clean(str(q["question"])),
                "options": [_clean(str(o)) for o in q["options"]],
                "answer": int(q.get("answer_index", 0)),
            })
        if len(questions) >= 5:
            break

    slides = []
    if isinstance(ai_spec, dict) and (ai_spec.get("steps") or ai_spec.get("cards")):
        ai_title = _clean(str(ai_spec.get("title") or title))
        cards = []
        for c in (ai_spec.get("cards") or [])[:6]:
            if isinstance(c, dict):
                cards.append({"term": _clean(str(c.get("term") or "")), "detail": _clean(str(c.get("detail") or ""))})
        slides.append({"kind": "intro", "title": ai_title, "body": _clean(str(ai_spec.get("intro") or labels["intro"])), "cards": cards})
        for step in (ai_spec.get("steps") or [])[:6]:
            if not isinstance(step, dict):
                continue
            slides.append({
                "kind": "step",
                "title": _clean(str(step.get("title") or "")),
                "body": _clean(str(step.get("text") or "")),
                "visual": str(step.get("visual") or "✨")[:8],
                "tip": _clean(str(step.get("tip") or "")),
            })
        sim = ai_spec.get("simulator")
        if isinstance(sim, dict) and str(sim.get("formula") or "").strip():
            try:
                sim_min = float(sim.get("min", 0))
                sim_max = float(sim.get("max", 10))
                sim_value = float(sim.get("value", sim_min))
                sim_step = float(sim.get("step", 1)) or 1
            except (TypeError, ValueError):
                sim_min, sim_max, sim_value, sim_step = 0.0, 10.0, 1.0, 0.1
            if sim_max <= sim_min:
                sim_max = sim_min + 10
            sim_value = max(sim_min, min(sim_max, sim_value))
            sim_kind = str(sim.get("kind") or "graph").lower()
            if sim_kind not in {"graph", "square", "number_line"}:
                sim_kind = "graph"
            slides.append({
                "kind": "simulator",
                "title": _clean(str(sim.get("title") or "Simulateur")),
                "instructions": _clean(str(sim.get("instructions") or "")),
                "sim": {
                    "kind": sim_kind,
                    "min": sim_min,
                    "max": sim_max,
                    "value": sim_value,
                    "step": sim_step,
                    "formula": str(sim.get("formula") or "x")[:120],
                    "output_label": _clean(str(sim.get("output_label") or "Résultat")),
                    "unit": _clean(str(sim.get("unit") or "")),
                },
            })
        choices = []
        for c in (ai_spec.get("choices") or [])[:5]:
            if isinstance(c, dict):
                choices.append({"label": _clean(str(c.get("label") or "")), "result": _clean(str(c.get("result") or "")), "icon": str(c.get("icon") or "🔎")[:8]})
        if choices:
            slides.append({"kind": "choice", "title": labels["choices"], "choices": choices})
        ai_questions = []
        for q in (ai_spec.get("quiz") or [])[:5]:
            if not isinstance(q, dict):
                continue
            opts = q.get("options") if isinstance(q.get("options"), list) else []
            if q.get("question") and len(opts) >= 2:
                try:
                    answer = int(q.get("answer_index", 0))
                except (TypeError, ValueError):
                    answer = 0
                ai_questions.append({
                    "question": _clean(str(q.get("question"))),
                    "options": [_clean(str(o)) for o in opts],
                    "answer": max(0, min(len(opts) - 1, answer)),
                })
        if ai_questions:
            slides.append({"kind": "quiz", "title": labels["quiz"], "questions": ai_questions})
        if len(slides) < 2:
            ai_spec = None
    if not ai_spec:
        intro_cards = []
        for section in sections:
            for item in section["items"][:3]:
                intro_cards.append(item)
        intro_cards = intro_cards[:6]
        slides.append({"kind": "intro", "title": title, "body": labels["intro"], "cards": intro_cards})
        for section in sections:
            slides.append({"kind": "concept", "title": section["title"], "cards": section["items"][:5]})
        if questions:
            slides.append({"kind": "quiz", "title": labels["quiz"], "questions": questions})
    if ai_spec:
        sim = next((s for s in slides if s.get("kind") == "simulator"), None)
        intro = next((s for s in slides if s.get("kind") == "intro"), None)
        steps = [s for s in slides if s.get("kind") == "step"]
        choices_slides = [s for s in slides if s.get("kind") == "choice"]
        quiz_slides = [s for s in slides if s.get("kind") == "quiz"]
        if sim:
            if intro:
                sim["instructions"] = ((intro.get("body") or "") + " " + (sim.get("instructions") or "")).strip()
            ordered = [sim] + steps
            if intro and intro.get("cards"):
                ordered.append({"kind": "concept", "title": labels["concepts"], "cards": intro["cards"]})
            ordered += choices_slides + quiz_slides
            slides = ordered
        elif intro:
            slides = [intro] + steps + choices_slides + quiz_slides
    slides_json = json.dumps(slides, ensure_ascii=False).replace("</", "<\\/")
    labels_json = json.dumps(labels, ensure_ascii=False)
    payload = f'<script type="application/json" id="sim-data">{slides_json}</script>\n<script>const SIM_LABELS={labels_json};</script>'
    font_link = '<link href="https://fonts.googleapis.com/css2?family=Noto+Naskh+Arabic:wght@400;500;600;700&family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet">'
    return f'''<!doctype html>
<html lang="{language}" dir="{'rtl' if rtl else 'ltr'}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)} · {labels['kicker']}</title>
{font_link}
<style>
:root {{ --bg:#0b1220; --card:#111c31; --soft:#17243d; --line:rgba(148,163,184,.18); --text:#e6edf7; --muted:#93a4bd; --blue:#4f8ef7; --violet:#7c5cff; --green:#34d399; --amber:#fbbf24; --red:#fb7185; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; min-height:100vh; color:var(--text); background:radial-gradient(800px 500px at 15% -10%,rgba(79,142,247,.22),transparent 60%),radial-gradient(700px 500px at 100% 0%,rgba(124,92,255,.18),transparent 60%),var(--bg); font-family:{'“Noto Naskh Arabic”,Amiri,serif' if rtl else 'Inter,system-ui,sans-serif'}; }}
.lab {{ max-width:980px; margin:0 auto; padding:22px 16px 42px; }}
.hero {{ padding:24px; border-radius:24px; background:linear-gradient(135deg,#111c31,#17243d); border:1px solid var(--line); box-shadow:0 20px 50px -28px #000; position:relative; overflow:hidden; }}
.hero:after {{ content:""; position:absolute; width:280px;height:280px; right:-100px; top:-140px; background:radial-gradient(circle,rgba(124,92,255,.28),transparent 70%); }}
.kicker {{ display:inline-block; font-size:11px; font-weight:800; letter-spacing:.1em; color:#8bb4ff; border:1px solid rgba(79,142,247,.35); background:rgba(79,142,247,.1); padding:4px 9px; border-radius:999px; }}
h1 {{ margin:10px 0 6px; font-size:clamp(24px,4vw,38px); line-height:1.2; }}
.hero p {{ margin:0; color:var(--muted); }}
.bar {{ height:9px; border-radius:999px; background:rgba(148,163,184,.16); margin:18px 0 0; overflow:hidden; }}
.bar span {{ display:block; height:100%; width:0; background:linear-gradient(90deg,var(--blue),var(--green)); transition:width .35s; }}
.stage {{ margin-top:18px; }}
.slide {{ display:none; animation:fade .25s ease; }}
.slide.active {{ display:block; }}
@keyframes fade {{ from {{ opacity:.35; transform:translateY(5px); }} to {{ opacity:1; transform:none; }} }}
.card {{ padding:20px; border-radius:20px; background:var(--card); border:1px solid var(--line); box-shadow:0 18px 40px -28px #000; }}
.card h2 {{ margin:0 0 14px; font-size:1.2rem; }}
.grid {{ display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:10px; }}
.flip {{ border:1px solid var(--line); border-radius:13px; background:var(--soft); padding:13px; cursor:pointer; min-height:96px; }}
.flip strong {{ display:block; font-size:.92rem; }}
.flip small {{ display:block; color:var(--muted); margin-top:5px; line-height:1.45; }}
.flip .detail {{ display:none; margin-top:7px; color:var(--text); font-size:.9rem; line-height:1.55; }}
.flip.open .detail {{ display:block; }}
.hint {{ color:var(--dim,#72839c); font-size:.76rem; margin-bottom:10px; }}
.quiz-q {{ padding:14px; border:1px solid var(--line); border-radius:13px; margin-bottom:10px; background:var(--soft); }}
.quiz-q h3 {{ margin:0 0 9px; font-size:.95rem; }}
.opt {{ display:block; width:100%; text-align:inherit; margin:6px 0; padding:9px 11px; border-radius:9px; border:1px solid var(--line); background:var(--card); color:var(--text); cursor:pointer; font:inherit; }}
.opt:hover {{ border-color:var(--blue); }}
.opt.good {{ border-color:var(--green); background:rgba(52,211,153,.12); }}
.opt.bad {{ border-color:var(--red); background:rgba(251,113,133,.1); }}
.feedback {{ font-size:.78rem; margin-top:5px; color:var(--muted); }}
.feedback.good {{ color:var(--green); }}
.feedback.bad {{ color:var(--red); }}
.nav {{ display:flex; justify-content:space-between; gap:9px; margin-top:14px; }}
.btn {{ border:1px solid transparent; border-radius:11px; padding:10px 16px; font:inherit; font-weight:700; cursor:pointer; }}
.btn-main {{ color:#fff; background:linear-gradient(135deg,var(--blue),var(--violet)); }}
.btn-soft {{ color:var(--text); background:var(--soft); border-color:var(--line); }}
.btn:disabled {{ opacity:.35; cursor:not-allowed; }}
.score {{ font-size:22px; font-weight:900; color:var(--amber); margin:8px 0; }}
.visual-big {{ font-size:64px; text-align:center; margin:14px 0 6px; }}
.step-body {{ font-size:1rem; line-height:1.7; color:var(--text); }}
.step-tip {{ margin-top:12px; padding:11px 13px; border-radius:11px; background:rgba(251,191,36,.1); border:1px solid rgba(251,191,36,.25); color:#fcd34d; font-size:.85rem; }}
.choice-grid {{ display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:9px; }}
.choice-btn {{ display:flex; align-items:center; gap:9px; padding:12px; border-radius:11px; border:1px solid var(--line); background:var(--soft); color:var(--text); cursor:pointer; text-align:inherit; font:inherit; }}
.choice-btn:hover {{ border-color:var(--blue); }}
.choice-btn span {{ font-size:1.3rem; }}
.choice-result {{ display:none; margin-top:12px; padding:13px; border-radius:11px; background:rgba(52,211,153,.1); border:1px solid rgba(52,211,153,.28); color:var(--text); line-height:1.6; }}
.choice-result.show {{ display:block; }}
.sim-controls {{ display:flex; align-items:center; gap:10px; margin:12px 0; padding:10px 12px; border-radius:11px; background:var(--soft); border:1px solid var(--line); }}
.sim-controls input[type=range] {{ flex:1; accent-color:var(--blue); }}
.sim-controls output {{ min-width:54px; text-align:right; font-weight:800; color:var(--amber); }}
.sim-canvas {{ width:100%; max-height:380px; border-radius:12px; border:1px solid var(--line); display:block; }}
.sim-result {{ margin-top:10px; text-align:center; font-size:1.15rem; font-weight:800; color:var(--green); }}
@media(max-width:640px) {{ .grid, .choice-grid {{ grid-template-columns:1fr; }} .hero {{ padding:18px; }} }}
</style>
</head>
<body>
<div class="lab">
  <header class="hero">
    <span class="kicker">{html.escape(labels['kicker'])} · {subject}</span>
    <h1>{html.escape(title)}</h1>
    <p>{html.escape(labels['intro'])}</p>
    <div class="bar"><span id="progress"></span></div>
  </header>
  <main class="stage" id="stage"></main>
  <nav class="nav">
    <button class="btn btn-soft" id="prev" type="button">{html.escape(labels['prev'])}</button>
    <button class="btn btn-main" id="next" type="button">{html.escape(labels['next'])}</button>
  </nav>
</div>
{payload}
<script>
(function() {{
  const slides = JSON.parse(document.getElementById('sim-data').textContent);
  const stage = document.getElementById('stage');
  const progress = document.getElementById('progress');
  const prev = document.getElementById('prev');
  const next = document.getElementById('next');
  let index = 0;
  let score = 0;
  let answered = new Set();
  function esc(v) {{ return String(v ?? ''); }}
  function render() {{
    stage.innerHTML = '';
    const s = slides[index];
    const wrap = document.createElement('section');
    wrap.className = 'slide active card';
    const h = document.createElement('h2');
    h.textContent = s.title || '';
    wrap.appendChild(h);
    if (s.kind === 'step') {{
      const visual = document.createElement('div'); visual.className = 'visual-big'; visual.textContent = s.visual || '✨'; wrap.appendChild(visual);
      const body = document.createElement('p'); body.className = 'step-body'; body.textContent = s.body || ''; wrap.appendChild(body);
      if (s.tip) {{ const tip = document.createElement('div'); tip.className = 'step-tip'; tip.textContent = s.tip; wrap.appendChild(tip); }}
    }} else if (s.kind === 'simulator') {{
      renderSimulator(wrap, s);
    }} else if (s.kind === 'choice') {{
      const p = document.createElement('p'); p.className = 'hint'; p.textContent = SIM_LABELS.choices; wrap.appendChild(p);
      const grid = document.createElement('div'); grid.className = 'choice-grid';
      const result = document.createElement('div'); result.className = 'choice-result'; result.textContent = '';
      (s.choices || []).forEach(c => {{
        const b = document.createElement('button'); b.type = 'button'; b.className = 'choice-btn';
        const icon = document.createElement('span'); icon.textContent = c.icon || '🔎';
        const label = document.createElement('strong'); label.textContent = c.label || '';
        b.appendChild(icon); b.appendChild(label);
        b.addEventListener('click', () => {{ result.textContent = c.result || ''; result.classList.add('show'); }});
        grid.appendChild(b);
      }});
      wrap.appendChild(grid); wrap.appendChild(result);
    }} else if (s.kind === 'quiz') {{
      const intro = document.createElement('p');
      intro.className = 'hint'; intro.textContent = SIM_LABELS.quiz;
      wrap.appendChild(intro);
      (s.questions || []).forEach((q, qi) => {{
        const box = document.createElement('div'); box.className = 'quiz-q';
        const qh = document.createElement('h3'); qh.textContent = (qi + 1) + '. ' + q.question; box.appendChild(qh);
        (q.options || []).forEach((opt, oi) => {{
          const b = document.createElement('button'); b.className = 'opt'; b.type = 'button'; b.textContent = opt;
          b.addEventListener('click', () => {{
            if (answered.has(qi)) return;
            answered.add(qi);
            const fb = box.querySelector('.feedback');
            if (oi === q.answer) {{ b.classList.add('good'); score++; fb.textContent = SIM_LABELS.correct; fb.className = 'feedback good'; }}
            else {{ b.classList.add('bad'); fb.textContent = SIM_LABELS.wrong; fb.className = 'feedback bad'; box.querySelectorAll('.opt')[q.answer]?.classList.add('good'); }}
            const scoreLine = document.getElementById('sim-score');
            if (scoreLine) scoreLine.textContent = SIM_LABELS.score + ' : ' + score + '/' + (s.questions || []).length;
          }});
          box.appendChild(b);
        }});
        const fb = document.createElement('div'); fb.className = 'feedback'; box.appendChild(fb);
        wrap.appendChild(box);
      }});
      const scoreLine = document.createElement('div'); scoreLine.className = 'score'; scoreLine.textContent = SIM_LABELS.score + ' : 0/' + (s.questions || []).length; scoreLine.id = 'sim-score'; wrap.appendChild(scoreLine);
    }} else if (s.kind === 'intro') {{
      const p = document.createElement('p'); p.className = 'hint'; p.textContent = s.body || ''; wrap.appendChild(p);
      const grid = document.createElement('div'); grid.className = 'grid';
      (s.cards || []).forEach(c => grid.appendChild(cardEl(c)));
      wrap.appendChild(grid);
    }} else {{
      const p = document.createElement('p'); p.className = 'hint'; p.textContent = SIM_LABELS.click; wrap.appendChild(p);
      const grid = document.createElement('div'); grid.className = 'grid';
      (s.cards || []).forEach(c => grid.appendChild(cardEl(c)));
      wrap.appendChild(grid);
    }}
    stage.appendChild(wrap);
    progress.style.width = Math.round(((index + 1) / slides.length) * 100) + '%';
    prev.disabled = index === 0;
    const nextSlide = slides[index + 1];
    next.textContent = index === slides.length - 1 ? SIM_LABELS.restart : (nextSlide && nextSlide.kind === 'simulator' ? SIM_LABELS.launch : (index === 0 ? SIM_LABELS.start : SIM_LABELS.next));
  }}
  function cardEl(c) {{
    const el = document.createElement('button'); el.type = 'button'; el.className = 'flip';
    const t = document.createElement('strong'); t.textContent = c.term || ''; el.appendChild(t);
    if (c.detail) {{ const p = document.createElement('div'); p.className = 'detail'; p.textContent = c.detail; el.appendChild(p); }}
    el.addEventListener('click', () => el.classList.toggle('open'));
    return el;
  }}
  function evaluator(expr) {{
    let src = String(expr || 'x').replace(/√/g, 'sqrt').replace(/×/g, '*').replace(/÷/g, '/').replace(/π/g, 'pi');
    const tokens = src.match(/\\d*\\.?\\d+|[a-zA-Z]+|[+\\-*/^()]/g) || [];
    let pos = 0;
    function peek() {{ return tokens[pos]; }}
    function take() {{ return tokens[pos++]; }}
    function parseExpr() {{
      let v = parseTerm();
      while (peek() === '+' || peek() === '-') {{ const op = take(); const r = parseTerm(); v = op === '+' ? v + r : v - r; }}
      return v;
    }}
    function parseTerm() {{
      let v = parseFactor();
      while (peek() === '*' || peek() === '/') {{ const op = take(); const r = parseFactor(); v = op === '*' ? v * r : v / r; }}
      return v;
    }}
    function parseFactor() {{
      let base = parsePrimary();
      if (peek() === '^') {{ take(); base = Math.pow(base, parseFactor()); }}
      return base;
    }}
    function parsePrimary() {{
      const tok = take();
      if (tok === undefined) return NaN;
      if (tok === '(') {{ const v = parseExpr(); if (peek() === ')') take(); return v; }}
      if (tok === '-') return -parsePrimary();
      if (/^\\d/.test(tok)) return Number(tok);
      if (tok === 'x') return Number(xValue);
      if (tok.toLowerCase() === 'pi') return Math.PI;
      if (tok.toLowerCase() === 'e') return Math.E;
      const name = tok.toLowerCase();
      const fn = {{ sqrt: Math.sqrt, sin: Math.sin, cos: Math.cos, tan: Math.tan, log: Math.log, exp: Math.exp, abs: Math.abs, floor: Math.floor, round: Math.round }}[name];
      if (fn && peek() === '(') {{ take(); const v = parseExpr(); if (peek() === ')') take(); return fn(v); }}
      return NaN;
    }}
    let xValue = 0;
    return (x) => {{ xValue = x; pos = 0; try {{ const v = parseExpr(); return Number.isFinite(v) ? v : NaN; }} catch (e) {{ return NaN; }} }};
  }}
  function renderSimulator(wrap, s) {{
    const sim = s.sim || {{}};
    const intro = document.createElement('p'); intro.className = 'hint'; intro.textContent = s.instructions || '';
    wrap.appendChild(intro);
    const controls = document.createElement('div'); controls.className = 'sim-controls';
    const label = document.createElement('span'); label.textContent = 'x =';
    const slider = document.createElement('input'); slider.type = 'range'; slider.min = sim.min; slider.max = sim.max; slider.step = sim.step || 0.1; slider.value = sim.value;
    const val = document.createElement('output'); val.textContent = String(slider.value);
    controls.appendChild(label); controls.appendChild(slider); controls.appendChild(val);
    wrap.appendChild(controls);
    const canvas = document.createElement('canvas'); canvas.className = 'sim-canvas'; wrap.appendChild(canvas);
    const result = document.createElement('div'); result.className = 'sim-result'; wrap.appendChild(result);
    const evaluate = evaluator(sim.formula);
    function draw() {{
      const x = Number(slider.value); val.textContent = String(x);
      const out = evaluate(x);
      result.textContent = (sim.output_label || 'Résultat') + ' = ' + (Number.isFinite(out) ? Math.round(out * 1000) / 1000 : '—') + (sim.unit ? ' ' + sim.unit : '');
      const ctx = canvas.getContext('2d');
      const ratio = Math.min(2, window.devicePixelRatio || 1);
      const w = 640, h = 340;
      canvas.width = w * ratio; canvas.height = h * ratio; canvas.style.width = '100%'; canvas.style.height = 'auto';
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      ctx.clearRect(0, 0, w, h);
      ctx.fillStyle = '#111c31'; ctx.fillRect(0, 0, w, h);
      const pad = 34;
      const min = Number(sim.min), max = Number(sim.max);
      if (sim.kind === 'square') {{
        const side = Math.sqrt(Math.max(0, x));
        const maxSide = Math.max(1, Math.sqrt(Math.max(1, max)));
        const size = Math.min(w - 2 * pad, h - 2 * pad) * (side / maxSide);
        const ox = (w - size) / 2, oy = (h - size) / 2;
        ctx.fillStyle = 'rgba(79,142,247,.22)'; ctx.fillRect(ox, oy, size, size);
        ctx.strokeStyle = '#4f8ef7'; ctx.lineWidth = 2; ctx.strokeRect(ox, oy, size, size);
        ctx.fillStyle = '#e6edf7'; ctx.font = '16px Inter, sans-serif'; ctx.fillText('côté = ' + (Math.round(side * 100) / 100), ox, oy - 9);
      }} else if (sim.kind === 'number_line') {{
        const y = h / 2, x0 = pad, x1 = w - pad;
        ctx.strokeStyle = '#93a4bd'; ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(x0, y); ctx.lineTo(x1, y); ctx.stroke();
        for (let i = 0; i <= 10; i++) {{ const xx = x0 + (x1 - x0) * i / 10; ctx.beginPath(); ctx.moveTo(xx, y - 5); ctx.lineTo(xx, y + 5); ctx.stroke(); }}
        const px = x0 + (x1 - x0) * ((x - min) / (max - min || 1));
        ctx.fillStyle = '#fbbf24'; ctx.beginPath(); ctx.arc(px, y, 8, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = '#e6edf7'; ctx.font = '15px Inter, sans-serif'; ctx.fillText('x = ' + x, Math.min(px + 12, w - 80), y - 18);
      }} else {{
        const plotW = w - 2 * pad, plotH = h - 2 * pad;
        const samples = [];
        for (let i = 0; i <= 120; i++) {{ const xv = min + (max - min) * i / 120; const yv = evaluate(xv); if (Number.isFinite(yv)) samples.push({{ x: xv, y: yv }}); }}
        const ys = samples.map(p => p.y);
        let ymin = Math.min(...ys), ymax = Math.max(...ys);
        if (!Number.isFinite(ymin) || !Number.isFinite(ymax) || ymin === ymax) {{ ymin -= 1; ymax += 1; }}
        ctx.strokeStyle = 'rgba(148,163,184,.45)'; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(pad, h - pad); ctx.lineTo(w - pad, h - pad); ctx.stroke();
        ctx.strokeStyle = '#4f8ef7'; ctx.lineWidth = 2.5; ctx.beginPath();
        samples.forEach((p, i) => {{ const px = pad + plotW * ((p.x - min) / (max - min || 1)); const py = h - pad - plotH * ((p.y - ymin) / (ymax - ymin || 1)); if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py); }});
        ctx.stroke();
        const px = pad + plotW * ((x - min) / (max - min || 1));
        const py = h - pad - plotH * ((out - ymin) / (ymax - ymin || 1));
        ctx.fillStyle = '#34d399'; ctx.beginPath(); ctx.arc(px, py, 6, 0, Math.PI * 2); ctx.fill();
      }}
    }}
    slider.addEventListener('input', draw);
    draw();
  }}
  prev.addEventListener('click', () => {{ if (index > 0) {{ index--; render(); }} }});
  next.addEventListener('click', () => {{
    if (index === slides.length - 1) {{ index = 0; score = 0; answered = new Set(); render(); return; }}
    index++; render();
  }});
  render();
}})();
</script>
</body>
</html>'''


def generate_ai_simulation_html(
    course: Dict[str, Any],
    mindmap_markdown: str,
    summary_markdown: str,
    quiz: Dict[str, Any] | None,
    user_id: Optional[int] = None,
) -> str:
    """Demande à l'IA un scénario JSON, puis le rend dans un moteur HTML fiable."""
    from services.ai_engine import call_llm, clean_json_output

    language = (course.get("language") or "fr").lower()
    lang_rule = (
        "Tout le texte doit être en arabe soigné." if language == "ar"
        else ("All text must be in English." if language == "en" else "Tout le texte doit être en français soigné.")
    )
    prompt = f"""Tu conçois un laboratoire interactif pédagogique pour un élève.
Matière : {course.get('subject') or 'Général'}
Titre : {course.get('title') or 'Cours'}
{lang_rule}

CONTENU :
{(summary_markdown or '')[:2200]}
{(mindmap_markdown or '')[:1800]}

Renvoie UNIQUEMENT un JSON valide, sans texte autour, avec exactement cette structure :
{{
  "title": "...",
  "intro": "Une phrase d'accroche",
  "cards": [{{"term":"...", "detail":"..."}}],
  "steps": [{{"title":"Étape ...", "text":"explication courte", "visual":"un emoji", "tip":"conseil"}}],
  "simulator": {{"kind":"graph|square|number_line", "title":"...", "instructions":"...", "min":0, "max":100, "step":1, "value":16, "formula":"sqrt(x)", "output_label":"√x", "unit":""}},
  "choices": [{{"label":"Et si ... ?", "result":"ce qui se passe", "icon":"emoji"}}],
  "quiz": [{{"question":"...", "options":["A","B","C"], "answer_index":0, "explanation":"..."}}]
}}
Contraintes : 3 à 5 étapes, 3 à 5 cartes, 3 choix, 3 à 4 questions, et UN simulateur interactif pertinent.
Le simulateur doit utiliser la variable x, une formule mathématique simple (sqrt, sin, cos, ^, *, /, +, -) et le type graph, square ou number_line. Aucune réponse hors JSON.
"""
    try:
        raw = call_llm(
            prompt,
            system_instruction="Tu es un concepteur de simulations pédagogiques. Tu produis uniquement du JSON strict, exact et complet.",
            json_mode=True,
            temperature=0.4,
            user_id=user_id,
            max_tokens=6500,
        )
        spec = json.loads(clean_json_output(raw))
        if isinstance(spec, dict):
            return build_safe_simulation(course, mindmap_markdown, summary_markdown, quiz, ai_spec=spec)
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning("Simulation IA indisponible, repli sur le parcours local : %s", e)
    return build_safe_simulation(course, mindmap_markdown, summary_markdown, quiz)
