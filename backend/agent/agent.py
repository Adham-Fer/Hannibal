"""
Module D - Agent superviseur.

Construit l'agent qui combine :
- l'outil RAG (Module A)
- les outils SQL avec guardrails (Module B)
- une memoire conversationnelle (Module C)

Le choix de l'outil a appeler (routage) est fait par l'agent lui-meme,
grace au function calling et au prompt systeme (voir prompt.py).
"""

from llama_index.core import Settings
from llama_index.core.agent.workflow import FunctionAgent
from llama_index.core.memory import ChatMemoryBuffer

from backend.llm_setup import configure_llama_index
from backend.agent.tools import get_all_tools
from backend.agent.prompt import SYSTEM_PROMPT


def build_agent() -> FunctionAgent:
    """
    Construit l'agent superviseur qui orchestre l'ensemble des outils du
    chatbot (RAG documentaire + outils SQL avec guardrails).

    Étapes :
    1. configure_llama_index() initialise le LLM et le modèle d'embeddings
       globaux (Settings) s'ils ne le sont pas déjà.
    2. get_all_tools() assemble la liste des outils exposés à l'agent
       (outil_documentation, consulter_dossier, consulter_info_dossier,
       verifier_cin_existe, requete_sql_client).
    3. Un FunctionAgent est créé avec ces outils, le LLM configuré et le
       prompt système (SYSTEM_PROMPT) qui décrit les règles de routage et
       de sécurité. C'est le LLM lui-même qui décide, via function
       calling, quel outil appeler selon l'intention détectée dans le
       message utilisateur.
    """
    configure_llama_index()

    tools = get_all_tools()

    return FunctionAgent(
        tools=tools,
        llm=Settings.llm,
        system_prompt=SYSTEM_PROMPT,
    )


def new_memory() -> ChatMemoryBuffer:
    """
    Crée une mémoire conversationnelle indépendante (ChatMemoryBuffer),
    destinée à être attachée à une session utilisateur unique.

    Le `token_limit=2500` borne la quantité d'historique conservée pour
    rester dans la fenêtre de contexte du LLM ; au-delà, les messages les
    plus anciens sont tronqués automatiquement par LlamaIndex.
    """
    return ChatMemoryBuffer.from_defaults(llm=Settings.llm, token_limit=2500)
