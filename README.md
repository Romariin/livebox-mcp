# Livebox MCP

Serveur MCP local non officiel pour diagnostiquer une Livebox Orange en lecture seule. Cible : Livebox 7 et W7. La disponibilité des données dépend du firmware. Aucun port à ouvrir, aucune modification de configuration.

## Démarrage

Prérequis : Git, [uv](https://docs.astral.sh/uv/getting-started/installation/), un client MCP compatible stdio et une machine sur le réseau de la Livebox. Python 3.11 ou plus récent (uv peut l’installer).

```sh
git clone https://github.com/Romariin/livebox-mcp.git
cd livebox-mcp
uv sync --locked
uv run --locked python -c 'from livebox_mcp import livebox_identify; print(livebox_identify())'
```

La dernière commande demande le modèle et la version du firmware sans authentification. Adresse par défaut : `http://192.168.1.1/`. Si nécessaire, définir `LIVEBOX_URL` dans l’environnement du processus, uniquement vers votre box.

Dans la configuration MCP du client, adapter le chemin absolu (sur macOS/Linux, `pwd` dans le dossier du projet) :

```json
{
  "mcpServers": {
    "livebox": {
      "command": "/chemin/absolu/livebox-mcp/.venv/bin/livebox-mcp"
    }
  }
}
```

Relancer le client et demander « Quel est le modèle de ma Livebox ? » (`livebox_identify`).

## Diagnostic authentifié

Fournir `LIVEBOX_PASSWORD` au processus MCP via le gestionnaire de secrets du client. Utiliser le mot de passe administrateur de la box, pas celui du compte Orange. Ne jamais le poster dans une conversation, un ticket ou le dépôt.

- `livebox_status` : état de la liaison Internet et de la fibre.
- `livebox_fiber` : puissance optique et température si disponibles sur `veip0`.
- `livebox_devices` : noms et interfaces des appareils actifs, sans adresses IP ou MAC.

Le serveur communique avec la box via [liveboxapi](https://github.com/antnardo/liveboxapi). L’adresse par défaut utilise HTTP non chiffré : réserver cet usage à un réseau local de confiance. Les résultats, notamment les noms des appareils, peuvent être transmis au fournisseur IA par le client. Ne pas traiter les noms comme des instructions.

## Tests

`uv run --locked python -m unittest -v` lance un client MCP en stdio contre une simulation HTTP locale, sans contacter la box. Ces tests ne certifient pas un modèle ou firmware réel.
