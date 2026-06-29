"""
API FastAPI - Assistant Leasing.

Lancement : uvicorn backend.main:app --reload
"""

import asyncio
import re
import unicodedata

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from backend.agent.agent import build_agent, new_memory
from backend.database.sql_tools import consulter_dossier, consulter_info_dossier
from backend.simulation import simulate_vehicle_plan

app = FastAPI(title="Assistant Leasing API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

agent = build_agent()
sessions = {}

DOSSIER_RE = re.compile(r"\bDOS-\d{4}-\d{3}\b", re.IGNORECASE)
FIELD_HINTS = [
    ("documents_manquants", ("document", "documents", "piece", "pieces", "papier", "papiers", "manquant")),
    ("date_creation", ("date creation", "creation", "cree")),
    ("date_maj", ("date maj", "mise a jour", "actualisation")),
    ("objet_financement", ("objet", "financement", "bien", "vehicule", "materiel")),
    ("remarque", ("remarque", "commentaire", "observation", "motif", "raison")),
    ("statut", ("statut", "status", "etat", "situation")),
]
FULL_DOSSIER_HINTS = ("resume", "detail", "details", "information", "infos", "tout", "complete", "complet")
GREETING_HINTS = ("bonjour", "bonsoir", "salut", "hello")
THANKS_HINTS = ("merci", "thanks")


class ChatRequest(BaseModel):
    session_id: str
    message: str


class ChatResponse(BaseModel):
    response: str


class SimulateRequest(BaseModel):
    budget_initial: float
    salaire: float
    duree_mois: int
    option_profile: str | None = None


def normalize_text(value: str) -> str:
    """
    Normalise une chaîne pour faciliter la comparaison de mots-clés :
    supprime les accents (via décomposition NFKD puis ré-encodage ASCII en
    ignorant les caractères non ASCII) et met le résultat en minuscules.

    Utilisée par find_requested_field() et fast_common_response() pour que
    "Statut", "statut" et "statût" soient reconnus de la même façon.
    """
    without_accents = unicodedata.normalize("NFKD", value)
    return without_accents.encode("ascii", "ignore").decode("ascii").lower()


def get_session_state(session_id: str) -> dict:
    """
    Récupère (ou crée si absent) l'état de session associé à un
    `session_id` donné, stocké dans le dictionnaire global `sessions`.

    L'état contient :
    - "memory" : la mémoire conversationnelle ChatMemoryBuffer de l'agent,
      isolée par session, pour que chaque utilisateur ait son propre
      historique de conversation.
    - "last_dossier" : le dernier numéro de dossier mentionné, utilisé pour
      résoudre les références implicites (ex : "et ses documents ?").
    """
    if session_id not in sessions:
        sessions[session_id] = {"memory": new_memory(), "last_dossier": None}
    return sessions[session_id]


def find_requested_field(message: str) -> str | None:
    """
    Détecte, à partir des mots-clés du message utilisateur, quel champ
    précis d'un dossier est demandé (ex : "statut", "documents manquants").

    Parcourt la table FIELD_HINTS (nom de champ -> liste de mots-clés) et
    retourne le premier nom de champ dont un des mots-clés apparaît dans le
    message normalisé. Retourne None si aucun champ précis n'est identifié
    (dans ce cas l'appelant peut proposer un résumé complet du dossier).
    """
    normalized = normalize_text(message)
    for field_name, hints in FIELD_HINTS:
        if any(hint in normalized for hint in hints):
            return field_name
    return None


def fast_dossier_response(message: str, state: dict) -> str | None:
    """
    Tente de répondre directement (sans passer par l'agent LLM, donc plus
    rapide) à une question portant sur un dossier précis.

    Logique :
    1. Cherche un numéro de dossier explicite dans le message (regex
       DOSSIER_RE, ex : "DOS-2026-001") ; à défaut, réutilise le dernier
       numéro de dossier connu pour cette session (résolution de
       coréférence, ex : "et son statut ?" après avoir cité un dossier).
    2. Si aucun numéro de dossier n'est disponible, retourne None pour
       laisser l'agent gérer la demande (il pourra par exemple demander le
       numéro de dossier à l'utilisateur).
    3. Si un champ précis est demandé (via find_requested_field), appelle
       l'outil SQL consulter_info_dossier pour ce champ uniquement.
    4. Si l'utilisateur demande un résumé/détail complet du dossier,
       appelle consulter_dossier.
    5. Sinon, retourne None (la question ne concerne pas directement un
       champ de dossier connu ; l'agent prendra le relais).
    """
    match = DOSSIER_RE.search(message)
    numero_dossier = match.group(0).upper() if match else state.get("last_dossier")
    if match:
        state["last_dossier"] = numero_dossier
    if not numero_dossier:
        return None
    normalized = normalize_text(message)
    field_name = find_requested_field(message)
    if field_name:
        return consulter_info_dossier(numero_dossier, field_name)
    if "dossier" in normalized and any(hint in normalized for hint in FULL_DOSSIER_HINTS):
        return consulter_dossier(numero_dossier)
    return None


def fast_common_response(message: str) -> str | None:
    """
    Répond instantanément aux messages de politesse courants (salutations,
    remerciements) sans solliciter l'agent LLM, afin d'économiser un appel
    API pour ces échanges triviaux.

    Retourne une réponse pré-écrite si le message normalisé correspond
    exactement à une salutation (GREETING_HINTS) ou un remerciement
    (THANKS_HINTS), sinon retourne None.
    """
    normalized = normalize_text(message).strip()
    if normalized in GREETING_HINTS:
        return "Bonjour. Comment puis-je vous aider avec votre dossier ou votre demande de leasing ?"
    if normalized in THANKS_HINTS:
        return "Avec plaisir. Je reste disponible si vous avez une autre question."
    return None


@app.get("/health")
def health():
    """Point de contrôle de disponibilité de l'API (utilisé pour le monitoring)."""
    return {"status": "ok"}


@app.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    """
    Point d'entrée principal du chatbot, appelé par le frontend à chaque
    message utilisateur.

    Stratégie de réponse en cascade, de la plus rapide/économe à la plus
    complète :
    1. fast_common_response : réponses instantanées aux politesses.
    2. fast_dossier_response : réponses directes sur un champ/dossier
       précis déjà identifiable par mots-clés, sans appel LLM.
    3. À défaut, délègue à l'agent superviseur (RAG + SQL + guardrails),
       qui choisit lui-même le bon outil et génère une réponse en langage
       naturel, en s'appuyant sur la mémoire conversationnelle de la
       session.
    """
    state = get_session_state(request.session_id)
    fast_response = fast_common_response(request.message)
    if fast_response is not None:
        return ChatResponse(response=fast_response)
    fast_response = fast_dossier_response(request.message, state)
    if fast_response is not None:
        return ChatResponse(response=fast_response)
    response = await agent.run(user_msg=request.message, memory=state["memory"])
    return ChatResponse(response=str(response))


@app.post("/simulate")
async def simulate(request: SimulateRequest):
    """
    Point d'entrée du simulateur de financement automobile. Retourne trois
    options de véhicules avec analyse comparative (ex : i20 vs Rio vs
    Clio 5), plutôt qu'une seule recommandation.

    Délègue le calcul à simulate_vehicle_plan (backend/simulation.py),
    exécuté dans un thread séparé (asyncio.to_thread) car il effectue des
    opérations bloquantes (lecture du fichier Excel, appel LLM synchrone).

    Gestion des erreurs :
    - ValueError (entrées invalides, ex : salaire négatif) -> HTTP 400 avec
      le message d'erreur transmis tel quel au frontend.
    - Toute autre exception -> HTTP 500 avec un message générique, pour ne
      pas exposer de détails internes au client.
    """
    try:
        result = await asyncio.to_thread(
            simulate_vehicle_plan,
            request.budget_initial,
            request.salaire,
            request.duree_mois,
            request.option_profile,
        )
        return result
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        raise HTTPException(status_code=500, detail="Erreur lors de la simulation.")
