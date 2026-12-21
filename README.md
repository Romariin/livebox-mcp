# Livebox MCP

<!-- mcp-name: io.github.Romariin/livebox-mcp -->

*[English version](README.en.md)*

Serveur MCP local non officiel pour diagnostiquer une Livebox Orange. Lecture seule par défaut, administration facultative. Cible : Livebox 7 et W7. La disponibilité des données dépend du firmware. Aucun port à ouvrir.

## Installation en une commande

Les clients compatibles MCPB 0.4 avec moteur `uv` peuvent aussi ouvrir [livebox-mcp.mcpb](https://github.com/Romariin/livebox-mcp/releases/download/v1.0.0/livebox-mcp.mcpb). Cette configuration désactive l’administration.

Pas de Python à installer ni à gérer : uv ou Docker s’en charge. Le client MCP lance le serveur en stdio sur une machine du réseau de la Livebox. Choisir une des deux méthodes.

### Avec uv (recommandé)

Prérequis : Git et [uv](https://docs.astral.sh/uv/getting-started/installation/), accessibles depuis le client MCP. Ajouter dans sa configuration :

```json
{
  "mcpServers": {
    "livebox": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/Romariin/livebox-mcp", "livebox-mcp"]
    }
  }
}
```

Au premier lancement, uvx télécharge le code depuis GitHub, un Python compatible si besoin, puis les dépendances. Si le client ne trouve pas `uvx` (fréquent pour les applications de bureau sur macOS), indiquer son chemin absolu donné par `which uvx`.

Vérifier sans client MCP :

```sh
uv run --no-project --python 3.12 --with git+https://github.com/Romariin/livebox-mcp python -c 'from livebox_mcp import livebox_identify; print(livebox_identify())'
```

uvx n’utilise pas `uv.lock` : `liveboxapi` est figé, mais `mcp` est résolu dans la plage `>=1.20,<2`. Pour figer le code, remplacer l’URL par `git+https://github.com/Romariin/livebox-mcp@<commit>`. Pour récupérer la dernière version de `main`, lancer une fois `uvx --refresh --from git+https://github.com/Romariin/livebox-mcp livebox-mcp`, puis l’interrompre.

### Hub Debian ou LXC Proxmox via SSH

Pas besoin de Docker sur le hub. Dans un LXC Debian avec Python ≥ 3.11 (`python3`), `uv` et OpenSSH, depuis une copie de confiance du dépôt, exécuter en root `deploy/install-hub.sh /chemin/livebox.pub` avec une **clé publique Ed25519 dédiée**. Le script crée `mcp-livebox` et installe le serveur dans `/opt/mcp/livebox`. Il ne modifie ni SSH ni le réseau. Seule la commande `mcp` est acceptée avec cette clé. Vérifier que le serveur SSH autorise les comptes `mcp-*` et lit `~/.ssh/authorized_keys`.

Créer `/etc/mcp/livebox/password` via le gestionnaire de secrets du serveur (une ligne, propriétaire `root:mcp-livebox`, mode `0640`). Côté client, vérifier l’empreinte de l’hôte puis utiliser `ssh` avec les arguments `-T -o BatchMode=yes -o IdentitiesOnly=yes -i /chemin/livebox mcp-livebox@HOTE mcp`. Le serveur s’arrête avec la session. Aucun port MCP à ouvrir.

### Avec Docker Compose

Depuis le dépôt, définir `LIVEBOX_PASSWORD_FILE` sur le chemin absolu d’un fichier hors du dépôt, lisible par l’UID 10001 du conteneur. Le fichier est monté en lecture seule et son contenu n’est pas placé dans l’environnement. Ce mode reste en lecture seule.

```sh
docker compose build livebox
docker compose run --rm -T livebox
```

Pour un client MCP, utiliser `docker` avec `compose -f /chemin/compose.yaml run --rm -T livebox` et transmettre `LIVEBOX_PASSWORD_FILE`. Ne pas utiliser `up -d` : le client dialogue via l’entrée et la sortie standard. Pour éviter la compilation, charger l’archive `docker-linux-ARCH.tar.gz` de la [release](https://github.com/Romariin/livebox-mcp/releases/tag/v1.0.1) avec `docker load -i docker-linux-ARCH.tar.gz` (`ARCH` : `amd64` ou `arm64`) à la place de `build`.

### Avec Docker

Prérequis : Docker. Construire l’image localement depuis `main` (Docker télécharge les images de base, aucun paquet Livebox MCP à publier) :

```sh
docker build -t livebox-mcp https://github.com/Romariin/livebox-mcp.git#main
```

Puis dans la configuration MCP du client :

```json
{
  "mcpServers": {
    "livebox": {
      "command": "docker",
      "args": ["run", "-i", "--rm", "-e", "LIVEBOX_URL", "-e", "LIVEBOX_PASSWORD", "livebox-mcp"]
    }
  }
}
```

`-e NOM` sans valeur transmet la variable depuis l’environnement du client : le mot de passe n’apparaît jamais dans les arguments. L’image installe les versions figées par `uv.lock` et tourne sans privilèges root. Vérifier sans client MCP :

```sh
docker run --rm -e LIVEBOX_URL --entrypoint python livebox-mcp -c 'from livebox_mcp import livebox_identify; print(livebox_identify())'
```

Sous Linux, si la box n’est pas joignable depuis le conteneur, ajouter `--network host` après `run`.

### Premier essai

La vérification demande le modèle et la version du firmware sans authentification. Adresse par défaut : `http://192.168.1.1/`. Si nécessaire, définir `LIVEBOX_URL` dans l’environnement du processus, uniquement vers votre box. Relancer ensuite le client et demander « Quel est le modèle de ma Livebox ? » (`livebox_identify`).

## Compatibilité

Les 15 diagnostics ont été vérifiés sur une Livebox W7 française (firmware `SGW7-fr-G03.R11.C01_08`). Les écritures restent expérimentales : tests sur simulateur uniquement. La présence d’une méthode sur la box ne garantit pas que son exécution réussira.

| Box | Diagnostics | Administration en écriture |
| --- | --- | --- |
| Livebox W7 | Vérifiés sur une box réelle | Simulation uniquement |
| Livebox 7 | Simulation uniquement | Simulation uniquement |
| Autres modèles | Non vérifiés | Non vérifiée |

Couverture prévue par les workflows CI (client MCP stdio contre la simulation) et essais locaux :

| Méthode | Linux | macOS | Windows |
| --- | --- | --- | --- |
| uvx depuis GitHub | CI | CI | CI |
| Wheel installée | CI, Python 3.11 et 3.13 | CI, Python 3.13 | CI, Python 3.13 |
| Docker | CI, x86-64 | Essai manuel, arm64 (OrbStack) | Non vérifié |

Python 3.11 ou plus récent est requis. Le client stdio du SDK MCP Python a validé les six diagnostics et l’inventaire en lecture seule sur W7 avec le Trousseau macOS. Les applications de bureau ne sont pas testées automatiquement. Sur le Mac testé, Docker sous OrbStack a réussi sur simulateur mais la connexion directe à la box a expiré, même en réseau hôte. Dans ce cas, utiliser uvx en local.

## Diagnostic authentifié

**Trousseau macOS (hors Docker).** Dans Trousseaux d’accès, créer un mot de passe générique nommé `livebox-mcp:192.168.1.1`, compte `admin`. Ajouter `"env": {"LIVEBOX_KEYCHAIN": "1"}` au même niveau que `command` dans la configuration du client. L’accès est limité à `http://192.168.1.1/`. Autoriser la lecture par `security` à la première demande. Le serveur garde le mot de passe en mémoire jusqu’à son arrêt : le relancer après un changement. `LIVEBOX_PASSWORD` est prioritaire.

Fournir `LIVEBOX_PASSWORD` au processus MCP via le gestionnaire de secrets du client, ou à défaut via le bloc `env` de sa configuration MCP. Ce fichier contient alors le secret : ne pas le versionner ni le partager. Utiliser le mot de passe administrateur de la box, pas celui du compte Orange. Ne jamais le poster dans une conversation, un ticket ou le dépôt.

- `livebox_status` : état de la liaison Internet et de la fibre.
- `livebox_fiber` : puissance optique et température si disponibles sur `veip0`.
- `livebox_devices` : noms et interfaces des appareils actifs, sans adresses IP ou MAC.
- `livebox_wifi` : état global, WPS, réseau invité, radios (bande, canal, largeur, normes) et réseaux (bande, sécurité, WPA3, WPS, diffusion), sans SSID, clé ni adresse MAC.
- `livebox_dhcp` : état du serveur DHCP principal, durée de bail, taille du pool, baux actifs, réservés ou dynamiques, taux d’occupation et réservations sur adresses MAC aléatoires. Uniquement des compteurs, sans adresse IP, MAC ni nom.

- `livebox_system` : modèle, firmware et durée de fonctionnement en secondes.
- `livebox_backup` : état et date de la sauvegarde opérateur, sans la déclencher.
- `livebox_services` : état IPTV et téléphonie, sans numéros ni journal d’appels.
- `livebox_traffic` : compteurs cumulés du WAN (octets, paquets et erreurs), pas une mesure de débit.
- `livebox_ipv6` : configuration IPv6 et présence d’une adresse et d’un préfixe délégué, sans les afficher.
- `livebox_device_summary` : appareils connus par activité et interface, sans noms ni adresses.
- `livebox_firewall` : niveaux IPv4 et IPv6, réponse au ping configurée, sans envoyer de ping.
- `livebox_exposure` : activation d’UPnP, de la DMZ et de l’administration à distance.
- `livebox_forwardings` : nombres de redirections NAT et d’ouvertures IPv6 par état, sans ports ni destinations.

Les 15 outils de diagnostic restent en lecture seule, même si l’administration facultative est activée. Les réglages du pare-feu ne prouvent pas qu’un service est joignable depuis Internet. Aucun test actif n’est lancé.

Sur certains firmwares W7, `status` indique l’état observé (`Up` ou `Down`) mais `enabled` reste `null` si le réglage n’est pas communiqué. Une radio configurée peut être momentanément hors service : ne pas déduire le réglage de son état.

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

## Administration facultative (expérimentale)

Réserver ce mode à un client MCP de confiance **sans accès au terminal ni aux fichiers du compte qui lance le serveur**. Un agent qui contrôle ce compte pourrait fabriquer une confirmation. Ajouter `LIVEBOX_ADMIN=1` à l’environnement du serveur avec `LIVEBOX_PASSWORD`, puis relancer le client. Retirer `LIVEBOX_ADMIN` et relancer pour revenir en lecture seule.

Avec `LIVEBOX_ADMIN=1`, choisir `LIVEBOX_CONFIRMATION` au démarrage du serveur (pour SSH, dans la ligne `env -i` du lanceur sur le serveur). Le client ne peut pas changer ce réglage par appel. Sans administration, aucun de ces modes n’autorise l’écriture.

| Mode | Décision avant écriture |
|---|---|
| `terminal` (par défaut) | Confirmation séparée par la personne, procédure ci-dessous. |
| `interactive` | `livebox_admin_execute` ouvre un formulaire MCP chez les clients compatibles. Pour redémarrer ou bloquer Internet, cocher et taper `CONFIRMER`. Sans prise en charge des formulaires, passage au terminal dès la préparation. Un refus ou une annulation ne déclenche jamais de repli. |
| `chat` | Le client présente la cible et l’action dans la conversation, demande une seconde validation pour un redémarrage ou un blocage et transmet `confirmed: true` ou `false` avec l’identifiant. **Le serveur fait confiance au client : l’agent peut répondre lui-même.** |
| `all-in` | **Aucune confirmation côté serveur**, même pour un redémarrage. Tout client ayant accès au serveur peut exécuter les actions ci-dessous. |

Utiliser `interactive` uniquement si le client présente réellement le formulaire à un humain. Préférer `terminal` pour une décision indépendante du client. Tous les modes conservent la préparation, le délai de cinq minutes, l’usage unique et les vérifications du firmware. La préparation indique le mode effectif dans `confirmation` et la suite dans `next_step`.

`livebox_admin_inventory` expose aussi au client IA les adresses MAC et IPv4 locales, l’interface et le type des appareils (`null` si inconnus), la plage DHCP (`dhcp_pool`, avec `start` et `end`), les réservations, les blocages et l’état du réseau invité. `livebox_admin_forwardings` liste les redirections de ports IPv4 avec leurs ports et leurs cibles. Un champ inconnu vaut `null`. Ces deux outils sont en lecture seule. Les outils suivants ne font que préparer une demande :

- `livebox_admin_guest_wifi` : activer ou désactiver le réseau invité sans changer sa clé.
- `livebox_admin_wps` : activer ou désactiver le WPS.
- `livebox_admin_forward_add` : ouvrir un port depuis Internet vers une IPv4 privée, en `tcp`, `udp` ou `both`. Ports de 1 à 65535, ou plages de même taille (`8000-8010`). Refus si le nom ou le port externe est déjà utilisé, même par une règle désactivée.
- `livebox_admin_forward_delete` : supprimer une redirection d’origine `webui` ou `upnp`. Reprendre `id`, `origin` et `ip` de `livebox_admin_forwardings`. Refus si la règle a changé entre-temps.
- `livebox_admin_dhcp_reserve` et `livebox_admin_dhcp_release` : réserver une IPv4 privée pour une MAC ou supprimer cette réservation. Vérifier le sous-réseau et la disponibilité de l’adresse.
- `livebox_admin_rename_device` : changer le nom affiché d’un appareil.
- `livebox_admin_parental_control` : forcer le blocage ou l’autorisation d’Internet pour une MAC, sans éditeur d’horaires. L’autorisation peut primer sur un planning existant.
- `livebox_admin_reboot` : redémarrer la box, avec interruption temporaire des services.

**Mode terminal uniquement :** demander de préparer la désactivation du Wi-Fi invité. Dans votre propre terminal sur la machine du serveur, sous le même compte, exécuter `.venv/bin/livebox-mcp confirm <identifiant>` depuis le projet, en remplaçant `<identifiant>` par les 16 caractères hexadécimaux reçus. Vérifier la box et l’action affichées. Taper `oui` pour autoriser ou `non` pour refuser. Ne jamais déléguer cette étape à l’agent. Le terminal n’a pas besoin du mot de passe.

Le client peut alors appeler `livebox_admin_execute` avec ce seul identifiant. Chaque demande expire **cinq minutes après sa préparation** et disparaît au redémarrage du serveur. L’autorisation vaut pour une seule tentative, même en cas d’erreur. Les fichiers locaux de demande et de décision sont sous `$XDG_STATE_HOME/livebox-mcp/admin` (par défaut `~/.local/state/livebox-mcp/admin`) ; utiliser le même répertoire privé dans les deux environnements, sur un système acceptant les liens physiques. Des fichiers périmés peuvent rester jusqu’à la prochaine préparation.

Les opérations suivent `liveboxapi` et les [signatures publiées pour la W7](https://github.com/p-dor/LiveboxMonitor/tree/main/docs/API%20Documentation/Livebox%207%20W7). Avant l’écriture, le serveur vérifie sur la box la méthode, son type de retour et les paramètres envoyés. Si cette vérification est impossible, il refuse l’action. Aucun appel libre à l’API. En cas de coupure, vérifier l’état dans l’interface de la box avant de recommencer.

Une redirection se modifie en deux temps : la règle, puis son application au pare-feu. Si la seconde étape échoue, l’outil renvoie une erreur commençant par `Résultat partiel` et ne recommence rien. La règle est alors modifiée dans la configuration, sans garantie sur le filtrage réel : vérifier les redirections dans l’interface de la box.

## Développement

```sh
git clone https://github.com/Romariin/livebox-mcp.git
cd livebox-mcp
uv sync --locked
```

Pour lancer cette copie depuis le client MCP, utiliser comme `command` le chemin absolu `/chemin/absolu/livebox-mcp/.venv/bin/livebox-mcp` (sur macOS/Linux, `pwd` dans le dossier du projet).

## Tests

`uv run --locked python -m unittest -v` lance un client MCP en stdio contre une simulation HTTP locale, sans contacter la box. Ces tests ne certifient pas un modèle ou firmware réel.

La CI vérifie aussi les artefacts, sans rien publier :

- [package.yml](.github/workflows/package.yml) construit la wheel et le sdist, contrôle leur contenu (`ci/check_dist.py`), installe la wheel dans un environnement vierge puis rejoue les tests hors du dépôt, et lance le serveur via `uvx` depuis GitHub.
- [docker.yml](.github/workflows/docker.yml) construit l’image et la teste en stdio.

`ci/smoke_stdio.py` lance n’importe quelle commande serveur contre la simulation, par exemple :

```sh
uv run --locked python ci/smoke_stdio.py -- uvx --isolated --from . livebox-mcp
```
