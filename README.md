# Assistant Leasing - RAG + Agent SQL

Chatbot combinant :
- un moteur RAG sur les documents de procedures dans `backend/documents`
- un agent SQL avec guardrails sur PostgreSQL (`clients`, `dossiers`)
- une memoire conversationnelle
- un frontend statique dans `frontend/index.html`

## 1. Prerequis

- Python 3.12+
- PostgreSQL
- Une cle API Groq dans `.env`

## 2. Base de donnees

Creer la base :

```sql
CREATE DATABASE leasing;
```

Puis executer le script :

```powershell
psql -U postgres -d leasing -f backend/database/database.txt
```

## 3. Configuration `.env`

Exemple :

```env
DB_HOST=localhost
DB_PORT=5432
DB_NAME=leasing
DB_USER=postgres
DB_PASSWORD=admin

ENVIRONMENT=development

GROQ_API_KEY=ta_cle_groq
GROQ_MODEL=qwen/qwen3-32b
EMBEDDING_MODEL=BAAI/bge-m3
```

## 4. Installation

Depuis la racine du projet :

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install --no-deps llama-index-llms-groq==0.5.0
```

## 5. Lancer le backend

Depuis la racine du projet, avec la venv active :

```powershell
uvicorn backend.main:app --reload
```

L'API tourne ensuite sur :

```text
http://localhost:8000
```

Endpoints :
- `GET /health`
- `POST /chat`
- `POST /simulate`

Voir la section [9. Workflow des fonctionnalités](#9-workflow-des-fonctionnalites) pour le détail du fonctionnement de chaque endpoint.

## 6. Ouvrir le frontend

Ouvrir directement ce fichier dans le navigateur :

```text
frontend/index.html
```

Le backend doit rester lance pendant l'utilisation du chatbot.

## 7. CLI

Pour tester sans frontend :

```powershell
python -m backend.cli
```

Taper `exit` pour quitter.

## 8. Structure

```text
chatbot/
  backend/
    main.py
    cli.py
    config.py
    llm_setup.py
    simulation.py
    agent/
    database/
    documents/
    rag/
  frontend/
    index.html
    style.css
    script.js
    media/logo.png
  requirements.txt
  README.md
```

## 9. Workflow des fonctionnalites

Le site propose deux fonctionnalités principales, accessibles depuis le
frontend via le sélecteur de mode ("Information" / "Simulation") : le
**chatbot** (questions/réponses) et le **simulateur de financement**.

### 9.1 Chatbot (`POST /chat`)

```
Utilisateur (frontend/script.js)
        │  POST /chat { session_id, message }
        ▼
backend/main.py : chat()
        │
        ├─► fast_common_response()      → salutations/remerciements (réponse instantanée, sans LLM)
        │
        ├─► fast_dossier_response()     → question sur un champ/dossier déjà identifiable
        │       │                          par mots-clés (numéro de dossier détecté ou
        │       │                          réutilisé depuis la session)
        │       ├─► consulter_info_dossier()  (champ précis : statut, remarque, ...)
        │       └─► consulter_dossier()        (résumé complet du dossier)
        │
        └─► agent.run() (backend/agent/agent.py)   → pour toute autre demande
                │
                │  L'agent (FunctionAgent LlamaIndex) lit SYSTEM_PROMPT
                │  (backend/agent/prompt.py) et choisit lui-même l'outil
                │  à appeler via function calling :
                │
                ├─► outil_documentation (RAG, backend/rag/engine.py)
                │       → questions générales (procédures, conditions,
                │         documents requis), recherche dans l'index
                │         vectoriel construit depuis backend/documents.
                │
                └─► outils SQL avec guardrails (backend/database/sql_tools.py)
                        → questions sur un client ou ses dossiers :
                        1. verifier_cin_existe(cin)   (obligatoire avant
                           toute donnée personnelle)
                        2. requete_sql_client(cin, question)  (Text-to-SQL
                           limité aux tables clients/dossiers, filtré sur
                           le CIN validé)
```

Chaque session (`session_id`, généré côté frontend et stocké dans
`localStorage`) conserve sa propre mémoire conversationnelle
(`ChatMemoryBuffer`, backend/agent/agent.py) et son dernier numéro de
dossier mentionné, ce qui permet de résoudre les références implicites
("et son statut ?", "ce dossier").

### 9.2 Simulateur de financement (`POST /simulate`)

```
Utilisateur (frontend/script.js, formulaire de simulation)
        │  POST /simulate { budget_initial, salaire, duree_mois, option_profile }
        ▼
backend/main.py : simulate()
        │  (exécuté dans un thread séparé car bloquant)
        ▼
backend/simulation.py : simulate_vehicle_plan()
        │
        ├─► load_vehicles()        → lit backend/documents/vehicules.xlsx
        │                             (catalogue de véhicules), mis en cache
        │
        ├─► score_vehicle()         → pour chaque véhicule : calcule apport,
        │      (pour chaque véhicule)  montant financé, mensualité
        │                             (monthly_payment), vérifie l'affordabilité
        │                             (apport minimum + mensualité ≤ 35% du
        │                             salaire) et calcule un score de classement
        │
        ├─► sélection des 3 meilleurs véhicules (les plus adaptés parmi les
        │   abordables, ou les moins inadaptés si aucun n'est abordable) à
        │   comparer entre eux (ex : i20 vs Rio vs Clio 5)
        │
        ├─► _build_vehicle_option()  → pour chacun des 3 véhicules : plan de
        │      (pour chaque véhicule)  financement complet (apport, montant
        │                              financé, mensualité, durée ajustée
        │                              selon le profil de paiement choisi,
        │                              coût total, intérêts totaux,
        │                              échéancier via build_payment_schedule)
        │
        └─► build_llm_explanation()  → texte en français comparant les 3
                                       options entre elles (mensualité, coût
                                       total, abordabilité) et recommandant
                                       la plus adaptée (pas une justification
                                       de type "explainable AI" du score
                                       interne)
```

Le frontend (`frontend/script.js`) affiche ensuite le résultat : les 3
options de véhicules comparées (avec la recommandation mise en avant),
indicateurs clés de l'option recommandée (coût total, intérêts, taux
d'endettement), un tableau comparatif entre les 3 options, le texte
d'explication, et deux graphiques (évolution du capital restant,
répartition du coût) pour l'option recommandée.

### 9.3 CLI (`python -m backend.cli`)

Réutilise le même agent superviseur que `/chat` (backend/agent/agent.py),
mais dans une boucle terminal sans frontend ni session HTTP — utile pour
tester rapidement le routage RAG/SQL et les guardrails sans lancer
l'API ni le frontend.
