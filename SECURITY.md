# Politique de sécurité des clés API

## Modèle actuel

- **Une seule clé OpenRouter** est définie dans l'environnement du **système**
  (`OPENROUTER_API_KEY`, par exemple via le fichier partagé
  `/etc/openrouter/openrouter.env` chargé par systemd) ou dans `st.secrets`.
  Le fichier `.env` de l'application n'est jamais lu pour cette clé.
- Aucune clé n'est saisie, stockée ou affichée depuis l'interface web.
- Les nouvelles inscriptions sont créées avec `is_approved = 0` et restent bloquées
  jusqu'à validation par l'administrateur.
- Les sessions utilisent uniquement le cookie `ea_session` ; le jeton n'apparaît
  jamais dans l'URL.

## En cas de compromission (à faire immédiatement)

1. **Révoquer la clé compromise** sur https://openrouter.ai/keys.
2. **Créer une nouvelle clé** avec un quota ou un plafond de dépenses bas.
3. **Remplacer la variable serveur** :

```bash
OPENROUTER_API_KEY=sk-or-v1-...
```

Modifiez l'environnement du service (fichier partagé
`/etc/openrouter/openrouter.env` via systemd, Docker, Streamlit Secrets) puis
redémarrez l'application. Ne la placez pas dans le dossier de l'application et ne
committez jamais cette valeur.

4. **Supprimer l'ancienne clé des autres emplacements** :
   - l'ancien fichier `~/Projects/openrouter API key.txt` (supprimez-le) ;
   - les anciennes archives de sauvegarde exportées avant ce correctif ;
   - toute copie locale dans un fichier texte ou un gestionnaire non sécurisé.

5. **Vérifier les sauvegardes et Google Drive** : les archives exportées avant ce
   correctif peuvent contenir l'ancienne base SQLite et des jetons OAuth. Supprimez-les
   ou conservez-les uniquement dans un emplacement chiffré.

## Stockage actuel

- La clé OpenRouter de production reste dans l'environnement serveur, jamais en base.
  Le champ `OPENROUTER_API_KEY` en base n'est plus consulté (les anciennes valeurs
  éventuelles sont supprimées des exports).
- Les anciens secrets restés en base (clés, jetons OAuth) sont chiffrés au repos avec
  Fernet (`services/secret_store.py`, préfixe `enc:v1:`). La clé maître vient de
  `EA_SECRET_KEY` ; à défaut `storage/.ea_master_key` (0600) est créé.
- Les sauvegardes globales exportent une copie **nettoyée** de la base : les secrets
  sont supprimés, `VACUUM` est exécuté, et `credentials.json` / `token.json` /
  `.env` / `.ea_master_key` / clés privées sont exclus de l'archive.
- La dictée vocale est transcrite **côté serveur** ; aucune clé n'est envoyée au
  JavaScript du navigateur.
- Les journaux masquent les motifs `sk-or-v1-…`, `AIza…`, `sk-…` et les en-têtes
  `Authorization: Bearer …`.

## Inscriptions et sessions

- Premier compte : administrateur approuvé automatiquement.
- Tous les autres comptes : `is_approved = 0` jusqu'à validation dans
  **Gestion des Utilisateurs**.
- La révocation de l'approbation ou la suspension supprime immédiatement les sessions
  actives.
- La suppression définitive d'un élève efface son compte, ses cours et ses fichiers.
- Le cookie `ea_session` est posé avec `Secure` en HTTPS et `SameSite=Lax`. Aucun
  jeton de session n'est écrit dans l'URL.
- La migration ajoute `is_approved` avec la valeur par défaut `1` aux comptes
  existants : les élèves déjà actifs (dont Adnane) conservent leurs données.

## Règles pour les développeurs

- Ne jamais ajouter de champ de saisie de clé API dans l'interface.
- Ne jamais passer une clé API à `st.components.v1.html`, à un template HTML ou à du
  JavaScript.
- La clé OpenRouter doit être lue via `config_manager.get_openrouter_api_key()`
  (environnement, `st.secrets`, `.env` uniquement).
- Ajouter tout nouveau secret stocké en base à `SECRET_SETTING_KEYS` dans
  `services/secret_store.py` afin qu'il soit chiffré et exclu des exports.
- Avant de committer : `git diff` puis rechercher les motifs de clés dans les fichiers
  suivis.
