"""
Boucle de chat en ligne de commande (démo locale, sans frontend).

Démontre :
- le routage intelligent entre RAG (documentation) et Agent SQL (clients/dossiers)
- les guardrails (numéro de dossier / vérification CIN)
- la mémoire conversationnelle entre les messages (résolution de coréférences)

Lancement : python -m backend.cli
"""

import asyncio

from backend.agent.agent import build_agent, new_memory


async def chat_loop():
    """
    Boucle interactive de démonstration du chatbot dans le terminal.

    Construit un agent et une mémoire conversationnelle, puis lit en
    continu les messages tapés par l'utilisateur (`input`), les transmet à
    l'agent (qui route automatiquement entre RAG, outils SQL et
    guardrails) et affiche la réponse. La boucle s'arrête quand
    l'utilisateur tape "exit", "quit" ou "q".
    """
    print("=== Assistant Leasing (tapez 'exit' pour quitter) ===\n")

    agent = build_agent()
    memory = new_memory()

    while True:
        user_input = input("Vous : ")
        if user_input.strip().lower() in ("exit", "quit", "q"):
            print("Au revoir !")
            break

        response = await agent.run(user_msg=user_input, memory=memory)
        print(f"Assistant : {response}\n")


if __name__ == "__main__":
    asyncio.run(chat_loop())
