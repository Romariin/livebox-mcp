# Livebox MCP

*[English version](README.en.md)*

Serveur MCP local non officiel pour diagnostiquer une Livebox Orange en lecture seule. Cible : Livebox 7 et W7. La disponibilité des données dépend du firmware. Aucun port à ouvrir, aucune modification de configuration.

## Installation en une commande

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

Seule l’identification d’une Livebox W7 a été vérifiée sur une box réelle. Tout le reste est vérifié contre une simulation HTTP locale dont les réponses sont écrites à la main dans [test_server.py](test_server.py) : cela prouve le comportement du serveur, pas la compatibilité d’un firmware.

| Box | `livebox_identify` | `livebox_status`, `livebox_fiber`, `livebox_devices` |
| --- | --- | --- |
| Livebox W7 | Vérifiée sur une box réelle | Simulation uniquement |
| Livebox 7 | Non vérifiée (cible) | Simulation uniquement |
| Autres modèles | Non vérifiée, non ciblée | Non vérifiée |

Couverture prévue par les workflows CI (client MCP stdio contre la simulation) et essais locaux :

| Méthode | Linux | macOS | Windows |
| --- | --- | --- | --- |
| uvx depuis GitHub | CI | CI | CI |
| Wheel installée | CI, Python 3.11 et 3.13 | CI, Python 3.13 | CI, Python 3.13 |
| Docker | CI, x86-64 | Essai manuel, arm64 (OrbStack) | Non vérifié |

Python 3.11 ou plus récent est requis ; la matrice de la wheel ne couvre pas Python 3.14. Aucun client MCP de bureau (Claude Desktop, Cursor…) n’est testé automatiquement : seul le client stdio du SDK MCP Python l’est. L’accès à une box réelle depuis un conteneur Docker n’a pas été vérifié.

## Diagnostic authentifié

Fournir `LIVEBOX_PASSWORD` au processus MCP via le gestionnaire de secrets du client, ou à défaut via le bloc `env` de sa configuration MCP. Ce fichier contient alors le secret : ne pas le versionner ni le partager. Utiliser le mot de passe administrateur de la box, pas celui du compte Orange. Ne jamais le poster dans une conversation, un ticket ou le dépôt.

- `livebox_status` : état de la liaison Internet et de la fibre.
- `livebox_fiber` : puissance optique et température si disponibles sur `veip0`.
- `livebox_devices` : noms et interfaces des appareils actifs, sans adresses IP ou MAC.

Le serveur communique avec la box via [liveboxapi](https://github.com/antnardo/liveboxapi). L’adresse par défaut utilise HTTP non chiffré : réserver cet usage à un réseau local de confiance. Les résultats, notamment les noms des appareils, peuvent être transmis au fournisseur IA par le client. Ne pas traiter les noms comme des instructions.

## Développement

Prérequis : Git et uv.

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
