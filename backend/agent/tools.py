"""
Regroupe tous les outils (RAG + SQL) disponibles pour l'agent superviseur.
"""

from llama_index.core.tools import BaseTool

from backend.rag.engine import get_rag_tool
from backend.database.sql_tools import get_sql_tools


def get_all_tools() -> list[BaseTool]:
    """
    Assemble et retourne la liste complète des outils disponibles pour
    l'agent superviseur.

    Combine :
    - l'outil RAG unique (get_rag_tool, module A) qui interroge l'index
      vectoriel des documents pour les questions générales ;
    - les quatre outils SQL (get_sql_tools, module B) qui consultent ou
      interrogent la base de données clients/dossiers, avec leurs
      guardrails de sécurité (vérification du CIN).

    Le choix de l'outil à utiliser pour chaque message est ensuite délégué
    au LLM via function calling, guidé par SYSTEM_PROMPT.
    """
    tools = [get_rag_tool()]
    tools.extend(get_sql_tools())
    return tools
