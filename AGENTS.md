# AGENTS.md — Guide pour les agents IA

Ce fichier décrit les règles, l'architecture et les pièges de ce dépôt. Il s'adresse à tout agent IA (ou développeur) qui modifie le projet. Lire ce document avant toute intervention.

## 1. Mission du projet

Application web **Python / FastAPI + Jinja** de révision scolaire pour la **3e Année de Collège marocaine (3AC)** :

- multi-utilisateurs (Google OAuth, premier compte connecté = administrateur, les suivants = élèves) ;
- ingestion de PDF, déduplication SHA-256, détection FR / AR / EN et classification de la matière ;
- génération IA de fiches de révision, quiz, cartes mentales, simulations animées, histoires illustrées et guides visuels ;
- tuteur socratique « Sanad », synthèse vocale (TTS), trophées/badges et suivi de progression ;
- cloisonnement strict des données par élève, sauvegardes/restaurations ZIP, Google Classroom et Google Drive.

Le public principal est un collégien de 14 ans, mais l'application gère plusieurs niveaux et plusieurs élèves. L'interface, les prompts et les messages sont en **français / arabe / anglais**.

## 2. Démarrage et commandes

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn webapp.main:app --reload --port 8502
```

- `webapp/` : application de production (FastAPI, Jinja2, HTML/CSS/JS, port 8502).
- `app.py` : ancienne application Streamlit conservée pour rollback uniquement.
- `streamlit_app.py` : ancien bootstrap Cloud (legacy).
- Configuration Streamlit : `.streamlit/config.toml` (thème clair, port 8501, CORS/XSRF, static serving).

Vérifications utiles :

```bash
# Compilation syntaxique de tout le code
python -m compileall -q app.py streamlit_app.py models services scripts tests

# Tests unitaires (framework unittest, pas pytest)
python -m unittest discover -s tests -v
python -m unittest tests.test_core -v
python -m unittest tests.test_explanatory_guide tests.test_openrouter_and_simulations -v
```

Le dépôt ne configure **aucun linter ni typechecker** (pas de `pyproject.toml`, `ruff`, `mypy`). La validation minimale est `compileall` + tests. `tests/conftest.py` existe pour pytest, mais pytest n'est pas dans `requirements.txt` : les tests fonctionnent avec `unittest` seul. Si le `.venv` local est incomplet, réinstaller `requirements.txt` avant de conclure qu'un test échoue.

## 3. Carte du code

```
webapp/                 # FastAPI : routes, templates, assets (production)
app.py                  # Ancienne application Streamlit (legacy, rollback)
models/database.py      # Toute la persistance SQLite, schéma, migrations, badges, sessions
services/
  ai_engine.py          # Couche LLM unifiée (Gemini/OpenRouter/OpenAI), prompts 3AC, quiz, mindmap, simulation
  config_manager.py     # Clés API et priorités de configuration (chiffrement au repos)
  secret_store.py       # Chiffrement Fernet, rédaction des logs, registre des secrets
  auth_manager.py       # Google OAuth, sessions persistantes, redirection Cloud
  downloader.py         # Ingestion PDF, stockage par élève, SHA-256, Google Classroom
  pdf_parser.py         # Extraction pypdf + OCR Tesseract, langue, matière 3AC
  backup_manager.py     # Sauvegardes/restaurations ZIP élève et globale (anti path traversal)
  google_drive_manager.py # Sauvegarde automatique Google Drive
  voice_manager.py      # Edge TTS / gTTS, lecteurs audio serveur et client, micro
  story_engine.py       # Génération d'histoires illustrées + PDF + lecteur HTML
  course_prep.py        # Préparation automatique après import : fiche, carte mentale, quiz
  course_sharing.py     # Promotion admin d'un cours personnel en cours global partagé
webapp/learning_plan.py # Plan d'apprentissage progressif adapté à l'âge (affichage)
  explanatory_guide_engine.py # Guides visuels (slides, images, PDF, lecteur HTML)
  pdf_compiler.py       # Rendu HTML -> PDF via navigateur headless
scripts/                # seed de démonstration, vocalisation de masse des cours arabes
tests/                  # test_core, test_explanatory_guide, test_openrouter_and_simulations
assets/                 # polices arabes, images du guide Gemini, sons de trophées
deploy/nginx/           # reverse proxy HTTPS pour ecole.code-xpert.net
storage/                # base SQLite, PDF, MP3, sauvegardes (non versionné en principe)
```

### `app.py`

Fichier monolithique volontairement simple à déployer. Il contient :

1. imports « résilients au hot-reload » de `models.database` et `services.ai_engine` (deux blocs `try/except` quasi identiques) ;
2. `init_db()` et auto-réparation au démarrage ;
3. `st.set_page_config(...)`, redirection Cloud, CSS énorme dans `get_custom_css()` ;
4. l'écran de connexion / OAuth ;
5. `render_authenticated_app()` : barre latérale, sélecteur d'espace admin, menus admin/élève ;
6. les pages : supervision, gestion utilisateurs, ajout de cours, cours, progrès, trophées, paramètres, sauvegardes ;
7. l'espace cours avec 8 onglets : Document, Fiche Express, Schéma, Notions, Simulation, Quiz, Tuteur, Trophées.

Repères : `st.tabs` est utilisé vers la fin du fichier ; les libellés d'onglets sont construits selon `is_ar`, `is_en`, sinon français.

## 4. Données, stockage et invariants

### Base SQLite

Tables principales créées/migrées dans `models/database.py::init_db()` :

- `users` (rôle `admin`/`student`, `is_blocked`, `is_approved`, `age`, `level`, `has_custom_name`) ;
- `user_settings`, `settings` ;
- `courses` (PDF, texte brut, résumé, concepts, mindmap, animation, `user_id`) ;
- `quizzes`, `quiz_attempts`, `chat_messages`, `flashcards` ;
- `user_sessions`, `concept_mastery`, `user_badges`.

Règles structurantes :

- **Premier utilisateur = admin** (voir `create_or_get_google_user`) ; tout autre compte est `student`.
- `courses.user_id IS NULL` signifie **cours global/partagé** de l'établissement. Un cours personnel appartient à un seul élève.
- Unicité du hash : `(user_id, file_hash)` pour les cours personnels, `file_hash` seul pour les cours globaux.
- Les fonctions de lecture de cours doivent recevoir `user_id` pour garantir l'isolation (`get_course_by_id`, `list_courses`, etc.). Ne jamais exposer un cours d'un autre élève.
- `init_db()` est exécuté à l'import de l'application et doit rester **idempotent**. Toute évolution de schéma doit être ajoutée sous forme de migration défensive (`PRAGMA table_info`, `ALTER TABLE`, `CREATE TABLE IF NOT EXISTS`) pour les bases existantes.
- Ne jamais supprimer/renommer une colonne existante sans migration complète et test de restauration.

### Arborescence physique

```
storage/
  ecole_adnane.db            # base (surchargée par DATABASE_PATH)
  users/<user_id>/cours/     # PDF et fichiers personnels
  users/<user_id>/credentials.json, token.json
  users/<user_id>/cours/fiche_<course_id>.mp3
  cours/                     # anciens cours globaux (legacy)
  token.json, credentials.json, backups éventuels
```

Les fichiers importés sont nommés `<hash[:10]>_<nom_sécurisé>.pdf`. Les cartes mentales sont aussi persistées sur disque (`*.mindmap.md`). Les PDF d'histoires/guides sont synchronisés entre `storage/` et `static/` : la restauration en dépend.

### Sauvegardes

`backup_manager` exporte/restaure les données d'un élève et la base globale. Toute nouvelle donnée persistée (table, fichier généré, colonne) doit être ajoutée aux exports **et** aux restaurations élève + globale, et aux résumés (`get_student_backup_summary`, `get_backup_summary`). Conserver la protection anti path traversal (`is_safe_extract_path`).

## 5. Conventions de code

- Code, docstrings, messages UI et commits existants sont majoritairement en **français**. Conserver ce style.
- Typage léger avec `typing` (`Optional`, `Dict`, `List`, `Any`, `Tuple`) et retours de dictionnaires stables.
- Pas de nouvelle dépendance sans l'ajouter à `requirements.txt` et justifier son usage.
- Ne pas ajouter de commentaires décoratifs ; commenter uniquement les invariants ou contournements non évidents.
- Les fonctions publiques de `models/database.py` doivent être ajoutées à `__all__` et importées dans les **deux** blocs d'import de `app.py` si l'UI en a besoin.
- Les modules `services/*` sont importés directement ; `app.py` utilise parfois des rechargements `importlib` pour résister aux mises à jour à chaud. Ne pas supprimer ce mécanisme sans raison.

### Règles pédagogiques et linguistiques (non négociables)

- **Parité stricte des langues** : un cours arabe produit une fiche/quiz/tuteur en arabe uniquement ; un cours français en français ; un cours anglais en anglais. Aucun mélange.
- L'arabe doit être affiché **RTL** et, pour la vocalisation, porter les **harakat/tashkeel** (les prompts et `diacritize_arabic_text` le garantissent ; le script de vocalisation cible un ratio >= 0.40).
- Les matières officielles sont définies dans `services/pdf_parser.py` (`SUBJECTS_FR`, `SUBJECTS_AR`, `SUBJECTS_EN`, `ALL_SUBJECTS`). L'UI ajoute des matières secondaires (Histoire-Géographie, Informatique, Philosophie, English) : garder la cohérence entre parser, mapping des pastilles de `app.py` et tests.
- Les contenus générés doivent rester adaptés à l'âge/niveau (`resolve_student_age`, `resolve_student_level`, `get_pedagogical_cycle`) et au programme marocain.

## 6. Couche IA et configuration

- **Une seule clé OpenRouter définie côté serveur** (`OPENROUTER_API_KEY` dans l'environnement système ou `st.secrets`) est utilisée pour tous les élèves approuvés. Le `.env` de l'application n'est **pas** lu pour cette clé. Aucune saisie de clé depuis le web.
- Le point d'entrée IA tente OpenRouter en priorité, puis les clés Gemini/OpenAI serveur si elles existent (repli facultatif, notamment pour la transcription audio). Les clés personnelles en base ne sont plus consultées par `call_llm`.
- Les secrets encore stockés en base (anciennes clés, jetons OAuth) sont chiffrés au repos ; les sauvegardes les suppriment.

- **Point d'entrée unique** : `services/ai_engine.py::call_llm`.
- Priorité de configuration (`config_manager.get_config_value`) : variable d'environnement → `st.secrets` → `.env` → table `settings` → défaut.
- Les réponses IA sont souvent du JSON : utiliser `clean_json_output` et prévoir un fallback propre en cas d'échec ou de clé absente.
- Pour les prompts, conserver le trilinguisme et les consignes de niveau 3AC. Les fonctions principales : `classify_and_extract_metadata`, `generate_revision_sheet`, `generate_quiz`, `generate_course_mindmap`, `socratic_tutor_response`, `generate_course_animation_simulation`, `transcribe_audio_with_ai`.

- Les clés Gemini / OpenAI / OpenRouter et les jetons OAuth sont **chiffrés au repos** dans SQLite par `services/secret_store.py` (Fernet, préfixe `enc:v1:`).
- La clé maître vient de `EA_SECRET_KEY` ; à défaut, `storage/.ea_master_key` est créé en 0600. Ce fichier et les sauvegardes ne doivent jamais être commités.
- `save_config_value` ne doit **jamais** écrire une clé API dans `.env` ; utiliser `save_global_secret` / `save_user_secret`. `migrate_plaintext_secrets()` chiffre les anciens secrets en clair restés en base.
- **Ne jamais préremplir un champ `st.text_input` avec une clé** (`value=current_key`), même en `type="password"` : la valeur part vers le navigateur. Les écrans de configuration des clés ont été supprimés.
- **Ne jamais transmettre une clé API au JavaScript client**. La dictée vocale utilise `st.audio_input` + `transcribe_audio_with_ai` côté serveur. L'ancien injecteur `generate_chat_mic_injector_html` ignore désormais `gemini_api_key` et ne doit pas être réutilisé pour dupliquer une clé dans le HTML.
- `backup_manager` exclut les secrets de la copie SQLite exportée et ignore `credentials.json`, `token.json`, `.env`, `.ea_master_key`, `*.key`, `*.pem` dans les archives globales.
- `install_log_redaction()` doit être appelé au démarrage pour masquer les motifs `sk-or-v1-…`, `AIza…`, `sk-…` et les en-têtes `Authorization: Bearer …`.

### Inscription et approbation

- Le premier compte reste automatiquement administrateur et approuvé.
- Tout nouveau compte élève est créé avec `is_approved = 0` : il voit un écran d'attente et ne peut pas accéder à l'application.
- L'administrateur approuve ou refuse depuis **Gestion des Utilisateurs** (`set_user_approved_status`). La révocation supprime les sessions actives.
- La migration `ALTER TABLE users ADD COLUMN is_approved ... DEFAULT 1` garantit que tous les comptes existants (dont Adnane) restent approuvés et conservent leurs cours.

Variables d'environnement importantes :

| Variable | Usage |
| --- | --- |
| `OPENROUTER_API_KEY` | Clé unique fournie par l'environnement système (ou `st.secrets`), jamais lue depuis `.env` || `GEMINI_API_KEY`, `OPENAI_API_KEY` | Repli serveur facultatif (transcription audio) |
| `EA_SECRET_KEY` | Clé maître de chiffrement des secrets (fortement recommandée en production) |
| `DATABASE_PATH` | Chemin SQLite alternatif (utilisé par les tests) |
| `IS_DEDICATED_SERVER` | Empêche la redirection Streamlit Cloud |
| `TEST_CLOUD_REDIRECT` | Force la détection Cloud pour les tests |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` | OAuth Google |

## 7. Authentification, sessions et sécurité

- OAuth Google géré par `services/auth_manager.py`. Les sessions sont persistées en base (`user_sessions`) et restaurées uniquement via le cookie `ea_session`. Le jeton ne doit **jamais** être placé dans l'URL (`?session=...`) ; les anciens liens sont nettoyés après restauration.
- Les nouveaux comptes élèves sont créés avec `is_approved = 0` et doivent être validés par l'administrateur avant d'accéder à l'application.
- Le premier utilisateur reçoit le rôle admin ; ne pas modifier cette règle sans migration et tests.
- Un compte bloqué ou supprimé doit être éjecté en direct (`check_active_user_session`).
- `dev_mode_login` est réservé au développement et aux tests ; ne pas l'exposer dans l'UI publique.
- Ne jamais committer ni afficher `.env`, `credentials.json`, `token.json`, `*OAuth*.json`, `.streamlit/secrets.toml` ni le contenu de `storage/`. Ces fichiers existent localement mais sont ignorés par git.
- Ne jamais lire de clé API depuis un fichier texte externe ou un chemin arbitraire ; l'ancien fallback `~/Projects/openrouter API key.txt` a été supprimé volontairement.
- La redirection Cloud vers le serveur dédié est volontaire (`check_and_handle_cloud_redirect`) ; ne pas la court-circuiter.
- Les échanges HTTP Google/OpenRouter ont des timeouts et des fallbacks : préserver ces garde-fous.

## 8. Tests

- Les tests utilisent `unittest` et créent leurs propres bases temporaires via `DATABASE_PATH` / `tempfile`. **Ne jamais lancer les tests contre `storage/ecole_adnane.db`**.
- `tests/test_core.py` couvre : langues/classification, rôles et isolation, sauvegardes, OAuth, sessions, TTS, suppression de cours, mastery, trophées, migrations, Drive, redirection Cloud.
- `tests/test_secret_protection.py` couvre : chiffrement au repos, migration des secrets en clair, absence de secrets dans les exports, absence de clé dans le HTML du micro, rédaction des logs.
- `tests/test_approval.py` couvre : admin approuvé, nouvel élève en attente, validation/révocation, conservation des cours et migration des comptes existants.
- `tests/test_webapp.py` couvre l'authentification, l'onboarding, les cours, quiz, tuteur, admin, la vue élève côté admin et le cours original.
- `webapp/presenters.py` transforme la carte mentale Markdown en carte de notions lisible (sections et fiches).
- `tests/test_course_prep.py` couvre la préparation automatique (fiche, carte mentale, quiz) et la tolérance aux échecs partiels.
- `tests/test_course_sharing.py` couvre la promotion d'un cours personnel en cours global et le partage du quiz.
- `tests/test_learning_plan.py` couvre l'adaptation du parcours à l'âge et le calcul de la prochaine étape.
- Mocker les appels réseau (`requests`, `urllib`, SDK Gemini/OpenAI) ; les tests ne doivent pas consommer de clé API réelle.
- Ajouter ou adapter un test pour chaque correction de logique métier, en particulier : isolation par utilisateur, migrations, restauration, prompts/langue.

## 9. Checklist avant de modifier

1. Lire la fonction existante et ses appelants (`grep` sur le nom).
2. Pour une fonction DB : implémenter, ajouter à `__all__`, migrer si schéma, importer dans `app.py` (les deux blocs), tester.
3. Pour un nouvel artefact généré (PDF, image, MP3, HTML) : prévoir stockage, nom de fichier, nettoyage, export/restauration de sauvegarde.
4. Pour toute nouvelle donnée sensible : l'ajouter à `SECRET_SETTING_KEYS`, la chiffrer via `secret_store`, l'exclure des exports et vérifier qu'elle n'atteint jamais le HTML/JavaScript client.
5. Pour une évolution UI : gérer les trois langues, le RTL arabe, les thèmes clair **et** sombre, et ne pas casser `st.set_page_config`.
6. Pour une évolution IA : conserver la priorité des clés, le JSON valide, les fallbacks et la langue du cours.
7. Vérifier : `compileall`, tests concernés, puis `git diff` pour éliminer tout secret ou fichier de storage.

## 10. Pièges connus

- **README partiellement obsolète** : il décrit 4 onglets et l'ancienne liste de services, alors que l'UI en compte 8 et que `story_engine`, `explanatory_guide_engine`, `voice_manager`, `auth_manager`, `backup_manager`, `google_drive_manager`, `pdf_compiler` existent. Se fier au code (`AGENTS.md`) plutôt qu'au README en cas de doute.
- `app.py` importe les mêmes symboles deux fois (try/except). Un oubli dans l'un des blocs peut provoquer un `NameError` ou un rechargement partiel.
- `st.set_page_config` est placé après `init_db()` et après les imports : il doit rester la **première commande Streamlit** de rendu ; ne pas déplacer du code Streamlit avant lui.
- La base et les migrations sont exécutées à l'import : une migration destructive ou non idempotente casse le démarrage.
- Les appels `get_course_by_id` / `list_courses` sans `user_id` peuvent exposer des cours globaux ou d'autres élèves : toujours passer l'identifiant actif.
- Les identifiants de session (`session`, `ea_session`), les clés `st.session_state` et les callbacks de navigation sont nombreux et couplés ; renommer une clé casse la restauration après F5.
- Sur Linux, le TTS est généré côté serveur (Edge TTS/gTTS) car les navigateurs n'ont souvent pas de voix Web Speech ; ne pas supprimer ce branchement.
- Le PDF peut être du texte arabe illisible (mojibake) : un fallback OCR Tesseract existe dans `pdf_parser` ; le préserver.
- Le serveur de production est derrière nginx (`deploy/nginx/ecole.code-xpert.net.conf`, port 8501, `/static/`). Les chemins d'assets générés peuvent dépendre de cette configuration.
- Quelques PDF d'exemple sont déjà suivis par git malgré `.gitignore` ; ne pas en ajouter de nouveaux, ne pas supprimer les existants sans demande explicite.

## 11. Déploiement

- Production : serveur dédié `ecole.code-xpert.net`, Streamlit sur `127.0.0.1:8501`, nginx en reverse proxy HTTPS avec WebSocket (`/_stcore/stream`).
- Définir `IS_DEDICATED_SERVER=true` sur le serveur pour désactiver la redirection Cloud.
- Streamlit Community Cloud utilise `streamlit_app.py` comme point d'entrée et redirige normalement vers le domaine officiel.
- Sauvegardes Google Drive : l'admin connecte son compte Google, les sauvegardes sont déposées dans un dossier dédié et purgées au-delà de 10 archives.
