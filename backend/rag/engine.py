"""
Module A - Moteur RAG (données non structurées)

Charge les documents PDF du dossier ./documents, construit un index
vectoriel persistant, et expose cet index sous forme d'outil
("outil_documentation") utilisable par l'agent.
"""

import glob
import os

from pypdf import PdfReader

from llama_index.core import (
    Document,
    StorageContext,
    VectorStoreIndex,
    load_index_from_storage,
)
from llama_index.core.node_parser import SentenceSplitter
from llama_index.core.postprocessor import SimilarityPostprocessor
from llama_index.core.tools import QueryEngineTool

from backend.config import RAGConfig

# Index a reconstruire si ce numero change (ex : apres une correction de
# l'extraction PDF ou un changement de chunking), pour invalider tout index
# deja persiste sur disque sans avoir a le supprimer manuellement.
INDEX_VERSION = 3
CHUNK_SIZE = 512
CHUNK_OVERLAP = 64
SIMILARITY_TOP_K = 5
# Calibre empiriquement sur le modele d'embedding BAAI/bge-m3 (multilingue) :
# les questions hors sujet ("quel temps fait-il a Tunis ?") obtiennent un
# score allant jusqu'a ~0.51 avec ce modele (faux positifs au-dessus de
# l'ancien seuil de 0.45, herite de bge-small-en-v1.5), tandis que les
# questions reellement couvertes par le document obtiennent ~0.65-0.67.
# 0.55 coupe les hors-sujet tout en gardant une marge sous les pertinents.
SIMILARITY_CUTOFF = 0.55


def _load_pdf_documents() -> list[Document]:
    """
    Charge chaque PDF du dossier documents page par page via pypdf.

    SimpleDirectoryReader (llama-index-core) n'embarque pas de lecteur PDF :
    sans le package optionnel llama-index-readers-file, il retombe sur une
    lecture en texte brut et indexe les octets bruts du fichier (flux
    compresses, objets PDF, annotations) au lieu du texte reel, ce qui
    rendait le RAG inutilisable. pypdf (deja une dependance du projet, via
    backend/simulation.py) extrait correctement le texte sans ajouter de
    nouvelle dependance.

    Un Document est cree par page (plutot qu'un seul Document par fichier)
    afin de conserver le numero de page en metadonnee, utile pour tracer
    l'origine d'une reponse.
    """
    documents = []
    for pdf_path in glob.glob(os.path.join(RAGConfig.DOCUMENTS_DIR, "*.pdf")):
        reader = PdfReader(pdf_path)
        file_name = os.path.basename(pdf_path)
        for page_number, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            if not text:
                continue
            documents.append(
                Document(
                    text=text,
                    metadata={"file_name": file_name, "page_label": str(page_number)},
                )
            )
    return documents


def _current_index_key() -> str:
    """
    Construit la cle de version complete de l'index : INDEX_VERSION (bumpe a
    la main pour les changements de pipeline d'extraction/chunking) ET le nom
    du modele d'embedding configure (Settings.embed_model).

    Le nom du modele est inclus car un index persiste sur disque contient des
    vecteurs dont la dimension et la signification dependent entierement du
    modele d'embedding qui les a produits : si EMBEDDING_MODEL change dans
    .env (ex : bge-small-en-v1.5 -> bge-m3) sans que quelqu'un n'y pense pour
    bumper INDEX_VERSION a la main, l'ancien index serait recharge tel quel,
    silencieusement incoherent avec le nouveau modele utilise pour vectoriser
    les questions (dimensions differentes ou simplement espace vectoriel non
    comparable), ce qui degraderait la recherche par similarite sans erreur
    visible. Inclure le nom du modele rend cette invalidation automatique.
    """
    from llama_index.core import Settings

    embed_model_name = getattr(Settings.embed_model, "model_name", str(Settings.embed_model))
    return f"{INDEX_VERSION}::{embed_model_name}"


def build_or_load_index() -> VectorStoreIndex:
    """
    Construit l'index vectoriel s'il n'existe pas, sinon le recharge depuis le disque.

    - Si RAGConfig.STORAGE_DIR existe déjà avec la même clé de version que
      la configuration courante (_current_index_key : INDEX_VERSION + modèle
      d'embedding actif), recharge directement l'index persisté depuis le
      disque (load_index_from_storage), ce qui évite de re-vectoriser tous
      les documents à chaque démarrage du serveur.
    - Sinon (premier lancement, INDEX_VERSION incrémenté après une correction
      du pipeline d'extraction/chunking, ou modèle d'embedding changé dans
      .env), lit les PDF du dossier RAGConfig.DOCUMENTS_DIR
      (_load_pdf_documents), découpe le texte en passages de taille maîtrisée
      (SentenceSplitter, CHUNK_SIZE/CHUNK_OVERLAP) pour une recherche par
      similarité plus précise, construit un nouvel index vectoriel
      (VectorStoreIndex, embeddings via Settings.embed_model) et le persiste
      sur disque pour les prochains démarrages.

    Retourne l'index vectoriel prêt à être interrogé.
    """
    version_file = os.path.join(RAGConfig.STORAGE_DIR, "INDEX_VERSION")
    current_key = _current_index_key()
    is_current = False
    if os.path.exists(version_file):
        with open(version_file, encoding="utf-8") as f:
            is_current = f.read().strip() == current_key

    if os.path.exists(RAGConfig.STORAGE_DIR) and is_current:
        storage_context = StorageContext.from_defaults(persist_dir=RAGConfig.STORAGE_DIR)
        index = load_index_from_storage(storage_context)
        print("Index RAG chargé depuis le disque.")
    else:
        documents = _load_pdf_documents()
        splitter = SentenceSplitter(chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP)
        index = VectorStoreIndex.from_documents(documents, transformations=[splitter])
        index.storage_context.persist(persist_dir=RAGConfig.STORAGE_DIR)
        with open(version_file, "w", encoding="utf-8") as f:
            f.write(current_key)
        print("Index RAG créé et sauvegardé sur le disque.")

    return index


def get_rag_tool() -> QueryEngineTool:
    """
    Construit (ou recharge) l'index documentaire puis l'expose sous forme
    d'outil ("outil_documentation") utilisable par l'agent superviseur via
    function calling.

    Le moteur de requête (`as_query_engine`) récupère les SIMILARITY_TOP_K
    passages les plus pertinents pour chaque question, filtre ceux dont le
    score de similarité est trop faible (SimilarityPostprocessor,
    SIMILARITY_CUTOFF) pour éviter de fonder la réponse sur des passages
    hors sujet, puis transmet les passages retenus au LLM pour synthétiser
    une réponse. La description de l'outil indique explicitement au LLM
    dans quels cas l'utiliser (questions générales sur les procédures,
    conditions de financement et règles métiers) et, à l'inverse, quand ne
    pas l'utiliser (données propres à un client ou un dossier précis),
    pour fiabiliser le routage RAG / SQL fait par l'agent.
    """
    index = build_or_load_index()
    query_engine = index.as_query_engine(
        similarity_top_k=SIMILARITY_TOP_K,
        node_postprocessors=[SimilarityPostprocessor(similarity_cutoff=SIMILARITY_CUTOFF)],
    )

    return QueryEngineTool.from_defaults(
        query_engine=query_engine,
        name="outil_documentation",
        description=(
            "Utile UNIQUEMENT pour repondre aux questions generales sur les "
            "procedures, conditions de financement et regles metiers du "
            "leasing en Tunisie (ex : documents requis, taux, duree, cadre "
            "juridique). Ne contient AUCUNE donnee personnelle ou propre a "
            "un client/dossier : pour une question sur un dossier precis "
            "(numero DOS-...), un CIN ou les informations d'un client, "
            "utiliser les outils SQL a la place, jamais cet outil."
        ),
    )
