"""
Configuration globale de LlamaIndex.

Ce module configure une seule fois :
- le LLM (Qwen via l'API Groq)
- le modèle d'embeddings (HuggingFace, local)

Tous les autres modules (RAG, agent SQL, etc.) utilisent ensuite
ces réglages via `llama_index.core.Settings`.
"""

from llama_index.core import Settings
from llama_index.llms.groq import Groq
from llama_index.embeddings.huggingface import HuggingFaceEmbedding

from backend.config import LLMConfig


def configure_llama_index():
    """
    Initialise les composants globaux de LlamaIndex (singleton `Settings`)
    utilisés par tous les modules de l'application (RAG, agent SQL, etc.).

    Étapes :
    1. Valide que GROQ_API_KEY est bien configurée (sinon lève une erreur).
    2. Crée le client LLM Groq (modèle Qwen, température basse = réponses
       peu créatives/déterministes, adapté à un assistant métier).
    3. Charge le modèle d'embeddings HuggingFace en local, utilisé pour
       vectoriser les documents du RAG (module A).

    Retourne le couple (llm, embed_model) pour un usage direct si besoin,
    bien que la plupart des appelants lisent plutôt `Settings.llm` /
    `Settings.embed_model` après cet appel.
    """
    LLMConfig.validate_groq_api_key()

    Settings.llm = Groq(
        model=LLMConfig.GROQ_MODEL,
        api_key=LLMConfig.GROQ_API_KEY,
        temperature=0.1,
        # Qwen3 est un modele "reasoning" qui emet par defaut son raisonnement
        # interne dans un bloc <think>...</think> avant la reponse finale.
        # reasoning_format="hidden" (parametre specifique a l'API Groq, donc
        # transmis via extra_body) demande au serveur de ne renvoyer que la
        # reponse finale, sans quoi ce raisonnement fuit tel quel vers
        # l'utilisateur final.
        additional_kwargs={"extra_body": {"reasoning_format": "hidden"}},
    )

    Settings.embed_model = HuggingFaceEmbedding(
        model_name=LLMConfig.EMBEDDING_MODEL
    )

    return Settings.llm, Settings.embed_model
