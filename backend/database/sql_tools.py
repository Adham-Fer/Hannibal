"""
Module B - Agent SQL avec guardrails (donnees structurees).

Expose quatre outils pour l'agent :
- consulter_dossier      : consultation complete d'un dossier par son numero
- consulter_info_dossier : consultation ciblee d'un champ d'un dossier
- verifier_cin_existe    : verifie qu'un CIN existe dans la table clients
- requete_sql_client     : Text-to-SQL sur les donnees d'un client (CIN requis)
"""

from sqlalchemy import create_engine, text

from llama_index.core import SQLDatabase
from llama_index.core.query_engine import NLSQLTableQueryEngine
from llama_index.core.tools import FunctionTool

from backend.config import DatabaseConfig

# Connexion SQLAlchemy partagee + objet SQLDatabase limite aux 2 tables autorisees
_engine = create_engine(DatabaseConfig.get_connection_string())
sql_database = SQLDatabase(_engine, include_tables=["clients", "dossiers"])
_nl_sql_query_engine = None

DOSSIER_FIELDS = {
    "numero_dossier": {
        "column": "numero_dossier",
        "label": "Numero de dossier",
        "aliases": {"numero", "reference", "dossier"},
    },
    "objet_financement": {
        "column": "objet_financement",
        "label": "Objet du financement",
        "aliases": {
            "objet",
            "financement",
            "bien",
            "vehicule",
            "materiel",
        },
    },
    "date_creation": {
        "column": "date_creation",
        "label": "Date de creation",
        "aliases": {"date creation", "date de creation", "creation", "cree"},
    },
    "date_maj": {
        "column": "date_maj",
        "label": "Derniere mise a jour",
        "aliases": {"date maj", "mise a jour", "actualisation"},
    },
    "statut": {
        "column": "statut",
        "label": "Statut",
        "aliases": {"statut", "status", "etat", "situation"},
    },
    "remarque": {
        "column": "remarque",
        "label": "Remarque",
        "aliases": {"remarque", "commentaire", "observation", "motif", "raison"},
    },
    "documents_manquants": {
        "column": "documents_manquants",
        "label": "Documents manquants",
        "aliases": {
            "documents",
            "documents manquants",
            "pieces",
            "papier",
            "papiers",
        },
    },
}


def _normalize_field(champ: str) -> str | None:
    """
    Résout un nom de champ exprimé en langage libre par le LLM ou
    l'utilisateur (ex : "le statut", "date_creation", "objet") vers la clé
    canonique correspondante dans DOSSIER_FIELDS (ex : "statut").

    Normalise la chaîne d'entrée (minuscules, underscores remplacés par
    des espaces), puis la compare au nom du champ, à son libellé (label)
    et à tous ses alias connus. Retourne None si aucune correspondance
    n'est trouvée.
    """
    normalized = champ.strip().lower().replace("_", " ")

    for field_name, metadata in DOSSIER_FIELDS.items():
        candidates = {field_name.replace("_", " "), metadata["label"].lower()}
        candidates.update(alias.lower() for alias in metadata["aliases"])

        if normalized in candidates:
            return field_name

    return None


def consulter_dossier(numero_dossier: str) -> str:
    """
    Retourne les informations principales d'un dossier a partir de son numero
    (ex : "DOS-2026-001").

    Exécute une requête SQL paramétrée (protégée contre les injections SQL
    via le binding `:numero`) qui récupère l'objet du financement, le
    statut, la remarque et les documents manquants. Utilisée par l'agent
    quand l'utilisateur demande un résumé complet d'un dossier (plutôt
    qu'un champ unique, voir consulter_info_dossier).

    Retourne un message d'erreur lisible si aucun dossier ne correspond au
    numéro fourni.
    """
    numero_dossier = numero_dossier.strip()

    with _engine.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT numero_dossier, objet_financement, statut,
                       remarque, documents_manquants
                FROM dossiers
                WHERE numero_dossier = :numero
                """
            ),
            {"numero": numero_dossier},
        ).fetchone()

    if row is None:
        return f"Aucun dossier trouve avec le numero {numero_dossier}."

    return (
        f"Dossier {row.numero_dossier} :\n"
        f"- Objet du financement : {row.objet_financement}\n"
        f"- Statut : {row.statut}\n"
        f"- Remarque : {row.remarque or 'Aucune'}\n"
        f"- Documents manquants : {row.documents_manquants or 'Aucun'}"
    )


def consulter_info_dossier(numero_dossier: str, champ: str) -> str:
    """
    Retourne une seule information d'un dossier a partir de son numero.

    Champs autorises : numero_dossier, objet_financement, date_creation,
    date_maj, statut, remarque, documents_manquants.
    Utiliser cet outil quand l'utilisateur demande une colonne precise
    comme le statut, la remarque ou les documents manquants.

    Résout d'abord le nom de champ libre (`champ`) vers une colonne
    canonique via _normalize_field ; si la résolution échoue, retourne la
    liste des champs disponibles plutôt que d'exécuter une requête sur une
    colonne arbitraire (protection contre l'injection de nom de colonne).
    Exécute ensuite une requête SQL paramétrée (le numéro de dossier est
    bindé via `:numero`, seul le nom de colonne — déjà validé contre une
    liste fermée — est interpolé dans le texte SQL).
    """
    numero_dossier = numero_dossier.strip()
    field_name = _normalize_field(champ)

    if field_name is None:
        allowed = ", ".join(DOSSIER_FIELDS.keys())
        return f"Champ non reconnu. Champs disponibles : {allowed}."

    field = DOSSIER_FIELDS[field_name]
    column = field["column"]

    with _engine.connect() as conn:
        row = conn.execute(
            text(
                f"""
                SELECT {column}
                FROM dossiers
                WHERE numero_dossier = :numero
                """
            ),
            {"numero": numero_dossier},
        ).fetchone()

    if row is None:
        return f"Aucun dossier trouve avec le numero {numero_dossier}."

    value = row[0]
    if value in (None, "", []):
        value = "Aucune information renseignee"

    return f"Dossier {numero_dossier}\n- {field['label']} : {value}"


def verifier_cin_existe(cin: str) -> str:
    """
    Verifie si un CIN (chaine de 8 chiffres) existe dans la table clients.
    A appeler obligatoirement avant toute question portant sur les donnees
    personnelles ou globales d'un client.

    C'est le guardrail principal du module B : sans cette vérification
    préalable réussie, l'agent ne doit jamais exécuter de requête
    SQL renvoyant des données personnelles. Vérifie d'abord le format
    (exactement 8 chiffres) avant toute requête en base, puis recherche le
    client correspondant. Retourne un message explicite en cas de CIN
    invalide ou de CIN inconnu ("Acces refuse"), que requete_sql_client
    utilise ensuite comme condition de blocage.
    """
    cin = cin.strip()
    if len(cin) != 8 or not cin.isdigit():
        return "CIN invalide : le CIN doit etre une chaine de 8 chiffres."

    with _engine.connect() as conn:
        row = conn.execute(
            text("SELECT nom, prenom FROM clients WHERE cin = :cin"),
            {"cin": cin},
        ).fetchone()

    if row is None:
        return f"Aucun client trouve avec le CIN {cin}. Acces refuse."

    return f"CIN valide. Client trouve : {row.prenom} {row.nom}."


def requete_sql_client(cin: str, question: str) -> str:
    """
    Repond a une question sur les donnees d'un client (ex : liste de ses
    dossiers, statuts, etc.) en generant une requete SQL (Text-to-SQL).
    Le CIN doit etre valide : cette fonction verifie d'abord son existence
    dans la table clients avant d'executer la requete finale.

    Déroulement :
    1. Appelle verifier_cin_existe(cin) ; si le CIN est invalide ou
       inconnu, retourne immédiatement ce message d'erreur sans exécuter
       aucune requête sur les données du client (guardrail).
    2. Crée paresseusement (singleton module-level `_nl_sql_query_engine`)
       un moteur Text-to-SQL LlamaIndex limité aux tables clients et
       dossiers.
    3. Enrichit la question utilisateur d'instructions strictes pour le
       LLM générateur de SQL : rappel du schéma autorisé, obligation de
       filtrer sur `clients.cin = '<cin>'` et de ne sélectionner que les
       colonnes nécessaires à la question (principe de moindre
       divulgation).
    4. Exécute la requête générée et retourne la réponse en langage
       naturel produite par le moteur.
    """
    
    verification = verifier_cin_existe(cin)
    if "Acces refuse" in verification or "invalide" in verification:
        return verification

    global _nl_sql_query_engine
    if _nl_sql_query_engine is None:
        _nl_sql_query_engine = NLSQLTableQueryEngine(
            sql_database=sql_database,
            tables=["clients", "dossiers"],
        )

    question_complete = (
        "Schema autorise : clients(id, nom, prenom, cin, email, telephone), "
        "dossiers(id, numero_dossier, client_id, objet_financement, "
        "date_creation, date_maj, statut, remarque, documents_manquants). "
        "Genere une requete SELECT qui filtre strictement clients.cin = "
        f"'{cin}' et joint dossiers.client_id = clients.id si besoin. "
        "Selectionne uniquement les colonnes necessaires a la question, "
        "pas toutes les colonnes. Question utilisateur : "
        f"{question}"
    )
    response = _nl_sql_query_engine.query(question_complete)
    return str(response)


def get_sql_tools() -> list[FunctionTool]:
    """
    Enveloppe les quatre fonctions Python ci-dessus (consulter_dossier,
    consulter_info_dossier, verifier_cin_existe, requete_sql_client) dans
    des FunctionTool LlamaIndex, qui exposent leur signature au LLM pour
    que celui-ci puisse choisir et appeler le bon outil (function calling).

    Une description concise (plutot que le docstring complet, qui detaille
    l'implementation et les guardrails internes) est fournie explicitement
    a chaque outil : elle indique au LLM, en quelques phrases orientees
    decision, quand utiliser cet outil precis plutot qu'un autre outil SQL
    ou que l'outil RAG (outil_documentation), ce qui fiabilise le routage.

    Retourne la liste des outils SQL (avec guardrails) pour l'agent.
    """
    return [
        FunctionTool.from_defaults(
            fn=consulter_dossier,
            description=(
                "Retourne le resume complet d'un dossier de leasing precis "
                "(objet, statut, remarque, documents manquants) a partir de "
                "son numero (ex : DOS-2026-001). A utiliser quand "
                "l'utilisateur demande un resume/detail complet d'un "
                "dossier identifie par son numero, PAS pour une question "
                "generale sur les procedures (voir outil_documentation a "
                "la place)."
            ),
        ),
        FunctionTool.from_defaults(
            fn=consulter_info_dossier,
            description=(
                "Retourne un seul champ precis (statut, remarque, objet du "
                "financement, date de creation/mise a jour, documents "
                "manquants) d'un dossier identifie par son numero. A "
                "utiliser quand l'utilisateur demande une information "
                "ciblee sur un dossier, PAS un resume complet (utiliser "
                "consulter_dossier) ni une question generale (utiliser "
                "outil_documentation)."
            ),
        ),
        FunctionTool.from_defaults(
            fn=verifier_cin_existe,
            description=(
                "Verifie qu'un CIN (8 chiffres) existe dans la base "
                "clients. A appeler EN PREMIER, obligatoirement, avant "
                "requete_sql_client, des qu'un utilisateur fournit un CIN "
                "pour une question sur ses propres donnees personnelles ou "
                "globales (ex : 'quels sont mes dossiers ?')."
            ),
        ),
        FunctionTool.from_defaults(
            fn=requete_sql_client,
            description=(
                "Repond a une question sur les donnees personnelles ou "
                "globales d'un client identifie par son CIN (ex : liste de "
                "ses dossiers, leur statut). Necessite un CIN deja valide "
                "par verifier_cin_existe. Ne jamais utiliser pour une "
                "question generale sans rapport avec un client precis "
                "(utiliser outil_documentation a la place)."
            ),
        ),
    ]
