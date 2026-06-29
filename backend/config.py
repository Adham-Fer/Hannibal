import os
from dotenv import load_dotenv

# Charger les variables d'environnement
load_dotenv()

class Config:
    """Configuration de base"""
    SECRET_KEY = os.getenv('SECRET_KEY', 'dev-key-change-in-production')
    ENVIRONMENT = os.getenv('ENVIRONMENT', 'development')
    
class DatabaseConfig:
    """Configuration PostgreSQL"""
    DB_HOST = os.getenv('DB_HOST', 'localhost')
    DB_PORT = int(os.getenv('DB_PORT', '5432'))  # Convertir en entier
    DB_NAME = os.getenv('DB_NAME', 'leasing')
    DB_USER = os.getenv('DB_USER', 'postgres')
    DB_PASSWORD = os.getenv('DB_PASSWORD')
    
    @classmethod
    def validate_database_config(cls):
        """
        Vérifie que les informations indispensables à la connexion PostgreSQL
        sont présentes (ici, le mot de passe DB_PASSWORD).

        Lève une ValueError si DB_PASSWORD est manquant dans le fichier .env,
        sinon retourne True. Appelée avant toute tentative de connexion pour
        échouer tôt avec un message clair plutôt qu'une erreur SQLAlchemy
        obscure.
        """
        if not cls.DB_PASSWORD:
            raise ValueError("DB_PASSWORD n'est pas défini dans .env")
        return True

    @classmethod
    def get_connection_string(cls):
        """
        Construit la chaîne de connexion SQLAlchemy/PostgreSQL au format
        "postgresql://user:password@host:port/dbname" à partir des
        attributs de la classe (DB_USER, DB_PASSWORD, DB_HOST, DB_PORT,
        DB_NAME).

        Appelle d'abord validate_database_config() pour s'assurer que la
        configuration est complète avant de générer la chaîne.
        """
        cls.validate_database_config()  # Valider avant de retourner la connexion
        return f"postgresql://{cls.DB_USER}:{cls.DB_PASSWORD}@{cls.DB_HOST}:{cls.DB_PORT}/{cls.DB_NAME}"

class LLMConfig:
    """Configuration du LLM (Groq) et du modèle d'embeddings (HuggingFace)"""
    GROQ_API_KEY = os.getenv('GROQ_API_KEY')
    GROQ_MODEL = os.getenv('GROQ_MODEL', 'qwen/qwen3-32b')
    EMBEDDING_MODEL = os.getenv('EMBEDDING_MODEL', 'BAAI/bge-m3')

    @classmethod
    def validate_groq_api_key(cls):
        """
        Vérifie que la clé API Groq (GROQ_API_KEY) est bien définie dans
        l'environnement / le fichier .env.

        Lève une ValueError si elle est absente, sinon retourne True.
        Appelée par configure_llama_index() (backend/llm_setup.py) avant
        toute initialisation du client Groq, pour éviter un appel API qui
        échouerait silencieusement faute de clé.
        """
        if not cls.GROQ_API_KEY:
            raise ValueError("GROQ_API_KEY n'est pas défini dans .env")
        return True


class RAGConfig:
    """Configuration du moteur RAG (Module A)"""
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    DOCUMENTS_DIR = os.path.join(BASE_DIR, 'documents')
    STORAGE_DIR = os.path.join(BASE_DIR, 'storage')


# Validation à l'importation - seulement en production
if os.getenv('ENVIRONMENT') == 'production':
    try:
        DatabaseConfig.validate_database_config()
        LLMConfig.validate_groq_api_key()
    except ValueError as e:
        print(f"Erreur de configuration: {e}")
        raise
else:
    # En développement, afficher seulement des avertissements
    try:
        DatabaseConfig.validate_database_config()
    except ValueError as e:
        print(f"Avertissement DB: {e}")

    if not LLMConfig.GROQ_API_KEY:
        print("Avertissement: GROQ_API_KEY n'est pas défini dans .env")
