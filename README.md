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
- `livebox_wifi` : état global, WPS, réseau invité, radios (bande, canal, largeur, normes) et réseaux (bande, sécurité, WPA3, WPS, diffusion), sans SSID, clé ni adresse MAC.
- `livebox_dhcp` : état du serveur DHCP principal, durée de bail, taille du pool, baux actifs, réservés ou dynamiques, taux d’occupation et réservations sur adresses MAC aléatoires. Uniquement des compteurs, sans adresse IP, MAC ni nom.

Tous les outils sont en lecture seule : la session s’ouvre en mode `readonly`, aucune méthode d’écriture n’est appelée.

**Réponses partielles.** Le firmware ne sert pas toujours toutes les données. `livebox_wifi` et `livebox_dhcp` renvoient ce qu’elles ont pu lire, et listent le reste dans `unavailable` avec un motif : `non disponible sur ce firmware`, `lecture non autorisée pour ce compte`, `réponse illisible ou incompatible avec ce firmware` ou `aucune donnée renvoyée`. Une valeur absente vaut `null`. Si rien n’est lisible, l’outil renvoie une erreur.

**Erreurs.** Les messages sont fixes et ne reprennent jamais le mot de passe ni le contenu brut des réponses de la box.

- `Définissez LIVEBOX_PASSWORD…` : variable absente côté serveur MCP.
- `Connexion refusée…` : mot de passe rejeté. Après plusieurs échecs, la box peut bloquer les connexions quelques minutes : ne pas réessayer en boucle.
- `Session refusée par la box…` : la session a été rejetée en cours de lecture, même après reconnexion.
- `Livebox inaccessible…` ou `Réponse HTTP inattendue…` : réseau, `LIVEBOX_URL` ou box indisponible.

### Validation locale sur Livebox W7

À faire par le propriétaire de la box, depuis une machine de son réseau. Les tests automatisés n’utilisent qu’une simulation et ne remplacent pas cette étape.

1. `uv sync --locked` puis `uv run --locked python -m unittest -v` : tout doit passer.
2. `uv run --locked python -c 'from livebox_mcp import livebox_identify; print(livebox_identify())'` : noter le modèle (`W7` attendu) et le firmware.
3. Saisir le mot de passe sans l’afficher ni l’enregistrer dans l’historique : `read -rs LIVEBOX_PASSWORD && export LIVEBOX_PASSWORD`.
4. Lancer les diagnostics :

   ```sh
   uv run --locked python -c 'import json, livebox_mcp as m
   for tool in (m.livebox_status, m.livebox_wifi, m.livebox_dhcp):
       print(tool.__name__, json.dumps(tool(), ensure_ascii=False, indent=2))'
   ```

5. Comparer avec l’interface web de la box : canaux et bandes des radios (2,4, 5 et 6 GHz), mode de sécurité et WPS de chaque réseau, état du réseau invité, plage DHCP (`pool_size`) et nombre d’appareils connectés (`leases.active`). Sur W7, les interfaces s’appellent `vap2g0priv`, `vap5g0priv`, `vap6g0priv`, sans suffixe numérique.
6. Vérifier que la sortie ne contient ni SSID, ni clé Wi-Fi, ni adresse IP ou MAC.
7. `unset LIVEBOX_PASSWORD`. Vérifier les refus d’authentification uniquement sur le simulateur pour éviter un verrouillage du compte.
8. Reporter le firmware, les sections présentes dans `unavailable` et les écarts constatés, sans SSID, adresse, nom d’appareil ni mot de passe.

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
