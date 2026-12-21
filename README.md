# Livebox MCP

Serveur MCP local non officiel pour diagnostiquer une Livebox Orange. Lecture seule par défaut, administration facultative. Cible : Livebox 7 et W7. La disponibilité des données dépend du firmware. Aucun port à ouvrir.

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

## Administration facultative

Réserver ce mode à un client MCP de confiance **sans accès au terminal ni aux fichiers du compte qui lance le serveur**. Un agent qui contrôle ce compte pourrait fabriquer une confirmation. Ajouter `LIVEBOX_ADMIN=1` à l’environnement du serveur avec `LIVEBOX_PASSWORD`, puis relancer le client. Retirer `LIVEBOX_ADMIN` et relancer pour revenir en lecture seule.

`livebox_admin_inventory` expose aussi les adresses MAC, les réservations (IPv4 locales), les blocages et l’état du réseau invité au client IA. Les outils suivants ne font que préparer une demande :

- `livebox_admin_guest_wifi` : activer ou désactiver le réseau invité sans changer sa clé.
- `livebox_admin_dhcp_reserve` et `livebox_admin_dhcp_release` : réserver une IPv4 privée pour une MAC ou supprimer cette réservation. Vérifier le sous-réseau et la disponibilité de l’adresse.
- `livebox_admin_rename_device` : changer le nom affiché d’un appareil.
- `livebox_admin_parental_control` : forcer le blocage ou l’autorisation d’Internet pour une MAC, sans éditeur d’horaires. L’autorisation peut primer sur un planning existant.
- `livebox_admin_reboot` : redémarrer la box, avec interruption temporaire des services.

**Exemple :** demander de préparer la désactivation du Wi-Fi invité. Dans votre propre terminal sur la machine du serveur, sous le même compte, exécuter `.venv/bin/livebox-mcp confirm <identifiant>` depuis le projet, en remplaçant `<identifiant>` par les 16 caractères hexadécimaux reçus. Vérifier la box et l’action affichées. Taper `oui` pour autoriser ou `non` pour refuser. Ne jamais déléguer cette étape à l’agent. Le terminal n’a pas besoin du mot de passe.

Le client peut alors appeler `livebox_admin_execute` avec ce seul identifiant. Chaque demande expire **cinq minutes après sa préparation** et disparaît au redémarrage du serveur. L’autorisation vaut pour une seule tentative, même en cas d’erreur. Les fichiers locaux de demande et de décision sont sous `$XDG_STATE_HOME/livebox-mcp/admin` (par défaut `~/.local/state/livebox-mcp/admin`) ; utiliser le même répertoire privé dans les deux environnements, sur un système acceptant les liens physiques. Des fichiers périmés peuvent rester jusqu’à la prochaine préparation.

Les opérations suivent `liveboxapi` et les [signatures publiées pour la W7](https://github.com/p-dor/LiveboxMonitor/tree/main/docs/API%20Documentation/Livebox%207%20W7). Avant l’écriture, le serveur vérifie sur la box la méthode, son type de retour et les paramètres envoyés. Si cette vérification est impossible, il refuse l’action. Aucun appel libre à l’API. En cas de coupure, vérifier l’état dans l’interface de la box avant de recommencer.

## Tests

`uv run --locked python -m unittest -v` lance un client MCP en stdio contre une simulation HTTP locale, sans contacter la box. Ces tests ne certifient pas un modèle ou firmware réel.
