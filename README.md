# 🎓 Ecole Adnane — Révision & Préparation au Brevet 3AC (Maroc)

Application web directe propulsée par **FastAPI**, **Jinja/HTML/CSS**, **SQLite** et **OpenRouter**, spécialement conçue pour un collégien de 14 ans préparant ses examens normalisés (local et régional) de **3ème Année de Collège au Maroc (3AC)**.

---

## 🌟 Points Forts & Spécificités 3AC Maroc

- **Parité linguistique stricte & Rendu RTL (Droite à Gauche) :**
  - **Matières Biof (Français) :** Mathématiques, Physique-Chimie, SVT, Français, Anglais.
  - **Matières en Arabe :** التربية الإسلامية، الاجتماعيات، اللغة العربية.
  - Détection automatique de la langue : les résumés, quiz et tuteurs sont générés **strictement dans la langue du cours**, sans aucun mélange, avec alignement RTL fluide pour l'arabe.
- **Espace de Révision en 4 Onglets par Cours :**
  1. 📄 **Le Document :** Téléchargement du PDF original et consultation du texte extrait balisé.
  2. ⚡ **Fiche Express :** Synthèse ultra-visuelle (Définitions incontournables, Formules/Dates clés, *Pièges fréquents à l'examen normalisé*, Astuce rédaction).
  3. 🎯 **Entraînement Examen :** Quiz interactifs (QCM) avec calcul instantané du score, explications pas à pas et alertes pièges.
  4. 🤖 **Tuteur Virtuel Socratique (Sanad) :** Assistant bienveillant qui guide l'élève étape par étape sans jamais donner les réponses toutes faites des devoirs.
- **Ingestion & Déduplication :**
  - Glisser-déposer de plusieurs PDFs simultanément.
  - Détection automatique des doublons par hachage cryptographique **SHA-256**.
  - Module prêt pour la synchronisation Google Classroom.
- **Clé OpenRouter centralisée côté serveur :**
  - Une seule clé `OPENROUTER_API_KEY` est définie dans l'environnement du serveur et utilisée par tous les élèves approuvés.
  - Aucune clé API n'est demandée, affichée ou stockée depuis le navigateur.
- **Préparation automatique après import :**
  - Dès qu'un PDF est ajouté, l'application prépare la fiche de révision, la carte mentale et un premier quiz.
  - L'élève n'a plus à cliquer sur une série de boutons de génération.
- **Interface élève simplifiée :**
  - Un accueil avec « Continuer », les cours et les progrès.
  - Cinq onglets maximum par cours : Apprendre, S'entraîner, Créer, Sanad, Document.
  - Le cours original est consultable sur le site (PDF + texte extrait).
  - Carte des notions interactive sous forme de fiches classées par thème, avec recherche.
  - Plan d'apprentissage personnalisé selon l'âge : fiche, notions, quiz par niveau, Sanad et support créatif.
  - Quiz préparé une seule fois avec trois niveaux (facile, moyen, difficile), sans bouton de régénération.
  - L'administrateur peut ouvrir l'espace d'un élève en lecture seule.
  - Depuis ce cours, l'admin peut le rendre global : PDF, fiche, carte, quiz et supports sont alors partagés.
- **Inscriptions contrôlées :**
  - À la première connexion, l'élève renseigne son prénom, son âge et son niveau scolaire.
  - Le premier compte devient administrateur ; les nouveaux élèves restent en attente jusqu'à validation par l'administrateur.

---

## 🏗️ Architecture du Projet

```
EcoleAdnane/
│
├── app.py                      # Application Streamlit principale avec support RTL et navigation
├── requirements.txt            # Dépendances Python légères
├── .env.example                # Modèle des variables d'environnement
├── README.md                   # Documentation complète
│
├── models/
│   ├── __init__.py
│   └── database.py             # Gestion SQLite (cours, quiz, fiches, scores, messages, réglages)
│
├── services/
│   ├── __init__.py
│   ├── config_manager.py       # Clé OpenRouter serveur, priorités de configuration, chiffrement des anciens secrets
│   ├── secret_store.py         # Chiffrement Fernet et rédaction des secrets dans les logs
│   ├── pdf_parser.py           # Extraction pypdf, détection linguistique (FR/AR) et heuristiques 3AC
│   ├── downloader.py           # Stockage persistant, SHA-256 déduplication, Classroom API
│   └── ai_engine.py            # Couche LLM unifiée (OpenRouter prioritaire, repli Gemini/OpenAI serveur)
│
└── storage/                    # Stockage local sécurisé
    ├── ecole_adnane.db         # Base de données SQLite
    └── cours/                  # Fichiers PDF originaux
```

---

## 🚀 Installation & Démarrage Rapide

### 1. Cloner ou ouvrir le dossier du projet
```bash
cd /home/syfodias/Projects/EcoleAdnane
```

### 2. Créer et activer un environnement virtuel Python
```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Installer les dépendances
```bash
pip install -r requirements.txt
```

### 4. Lancer l'application Streamlit
```bash
streamlit run app.py
```
L'application s'ouvrira automatiquement dans votre navigateur à l'adresse : `http://localhost:8501`.

---

## 🔑 Ajouter la clé OpenRouter (variable d'environnement système)

L'application n'accepte plus aucune clé API depuis le navigateur. Une **seule clé OpenRouter** est définie dans l'environnement du **système** et utilisée par tous les élèves approuvés.

> La clé n'est **jamais lue depuis le `.env` de l'application**. Ne la placez pas dans le dossier du projet. Utilisez l'environnement systemd, Docker, le shell, ou Streamlit Secrets sur le Cloud.

### 1. Créer la clé

1. Ouvrez [openrouter.ai/keys](https://openrouter.ai/keys).
2. Cliquez sur **Create Key**, donnez-lui un nom (par exemple `ecole-adnane`).
3. Définissez si possible un **plafond de dépenses** adapté.
4. Copiez la clé `sk-or-v1-...` : elle ne sera plus affichée ensuite.

### 2. Déclarer la variable sur le serveur (systemd)

Créez un fichier d'environnement **hors du dossier de l'application** :

```bash
sudo install -d -m 700 /etc/openrouter
sudo install -m 600 /dev/null /etc/openrouter/openrouter.env
sudo nano /etc/openrouter/openrouter.env
```

Contenu :

```bash
OPENROUTER_API_KEY=sk-or-v1-...
```

Puis créez un drop-in systemd :

```bash
sudo install -d -m 755 /etc/systemd/system/ecoleadnane.service.d
sudo tee /etc/systemd/system/ecoleadnane.service.d/openrouter.conf >/dev/null <<'EOF'
[Service]
EnvironmentFile=/etc/openrouter/openrouter.env
EOF
sudo systemctl daemon-reload
sudo systemctl restart ecoleadnane
```

Le fichier `/etc/openrouter/openrouter.env` doit rester en `root:root` mode `600`.

### 2 bis. Partager la clé avec les autres applications

Le même fichier peut alimenter toutes les applications du serveur. Pour chaque
service systemd concerné, créez un drop-in identique :

```bash
sudo install -d -m 755 /etc/systemd/system/<service>.service.d
sudo tee /etc/systemd/system/<service>.service.d/openrouter.conf >/dev/null <<'EOF'
[Service]
EnvironmentFile=-/etc/openrouter/openrouter.env
EOF
sudo systemctl daemon-reload
sudo systemctl restart <service>
```

Sur ce serveur, `ecoleadnane`, `school-arabee` et `mizane` utilisent déjà ce
fichier partagé. Pour un conteneur Docker : `--env-file /etc/openrouter/openrouter.env`
(ou `env_file` dans Compose). Ne dupliquez pas la clé dans les `.env` des projets.

### 3. Autres environnements

- **Docker** : `docker run -e OPENROUTER_API_KEY=...` ou `--env-file` externe.
- **Shell (développement local)** : `export OPENROUTER_API_KEY=sk-or-v1-...` avant `streamlit run app.py`.
- **Streamlit Community Cloud** : dans **Settings > Secrets** :

```toml
OPENROUTER_API_KEY = "sk-or-v1-..."
```

### 4. Vérifier sans afficher la clé

```bash
sudo systemctl restart ecoleadnane
systemctl is-active ecoleadnane
curl -I https://ecole.code-xpert.net

# Vérifie que la variable est bien transmise au processus, sans afficher sa valeur
PID=$(systemctl show -p MainPID --value ecoleadnane)
tr '\0' '\n' < /proc/$PID/environ | grep -q '^OPENROUTER_API_KEY=' && echo "VARIABLE_PRESENTE"
```

Dans **Configuration Système**, l'administrateur voit un badge vert si la clé système est détectée. Aucun champ de saisie de clé n'est exposé aux élèves.

### 5. Rotation / compromission

1. Révoquez l'ancienne clé sur [openrouter.ai/keys](https://openrouter.ai/keys).
2. Créez une nouvelle clé et remplacez-la dans `/etc/openrouter/openrouter.env`.
3. Redémarrez le service : `sudo systemctl restart ecoleadnane`.
4. Supprimez les anciennes copies de la clé (fichiers texte, `.env` obsolètes, sauvegardes exportées avant ce correctif).

> Ne committez jamais `openrouter.env` ni une clé réelle. En cas d'exposition, la révocation côté OpenRouter est prioritaire : changer la variable système ne suffit pas si l'ancienne clé reste active.

Le modèle OpenRouter par défaut est `deepseek/deepseek-v4-flash` (texte, 1M de contexte, très économique). Il reste configurable dans l'interface admin (`OPENROUTER_MODEL` dans `.env`). Les illustrations utilisent un modèle image séparé ; la dictée vocale reste facultative via Gemini/OpenAI côté serveur.

---

## 🖼️ Images générées via OpenRouter

L'application reste **100 % OpenRouter** : aucune autre clé ni fournisseur externe.
OpenRouter ne propose actuellement que des modèles image Google/OpenAI ; il n'existe
pas d'alternative non-Google réellement moins chère dans son catalogue.

Modèles image OpenRouter utilisables via `OPENROUTER_IMAGE_MODEL` :

| Modèle | Coût indicatif / image | Remarque |
|---|---:|---|
| `google/gemini-3.1-flash-lite-image` | ~0,034 $ | Le moins cher, mais peut ajouter du texte |
| `google/gemini-nano-banana-2.1` (défaut) | ~0,036 $ | Bon rendu aquarelle, sans texte |
| `google/gemini-2.5-flash-image` | ~0,039 $ | Ancien défaut |
| `openai/gpt-5.4-image-2` | plus élevé | Alternative OpenAI, pas économique |

Le modèle se règle dans `.env` :

```bash
OPENROUTER_IMAGE_MODEL=google/gemini-nano-banana-2.1
```

Les images déjà générées sont réutilisées et ne sont pas régénérées. Pour réduire
davantage le coût, limiter le nombre d'images par histoire/guide et privilégier les
visuels locaux (SVG/PIL) pour les schémas sans illustration artistique.

---

## 🧪 Tests Automatisés

Un ensemble complet de tests unitaires et d'intégration est fourni :
```bash
python -m unittest tests/test_core.py
```
Ce test valide la détection linguistique (Arabe / Français), la classification des matières du collège marocain, la déduplication SHA-256, la persistance SQLite et la structure des données.
