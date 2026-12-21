"""Vérifie le contenu de la wheel et du sdist produits par `uv build`.

Usage : python ci/check_dist.py [DOSSIER]   (défaut : dist)
"""
import sys
import tarfile
import zipfile
from pathlib import Path

WHEEL = {
    'livebox_mcp.py', 'livebox_admin.py', 'livebox_credentials.py', 'livebox_transport.py',
    'livebox_system.py', 'livebox_network.py', 'livebox_firewall.py',
}
SDIST = {
    *WHEEL, 'test_server.py', 'test_admin.py', 'test_diagnostics.py', 'test_credentials.py', 'pyproject.toml', 'uv.lock',
    'test_system.py', 'test_network.py', 'test_firewall.py',
    'README.md', 'README.en.md', 'LICENSE', 'PKG-INFO', '.gitignore',
}
ENTRY_POINT = 'livebox-mcp = livebox_mcp:main'


def single(folder, pattern):
    found = sorted(folder.glob(pattern))
    if len(found) != 1:
        raise SystemExit(f'Échec : {pattern} attendu une fois dans {folder}, trouvé {[p.name for p in found]}')
    return found[0]


def main():
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else 'dist')
    errors = []
    with zipfile.ZipFile(single(folder, '*.whl')) as wheel:
        names = set(wheel.namelist())
        modules = {n for n in names if '.dist-info/' not in n}
        if modules != WHEEL:
            errors.append(f'wheel : modules {sorted(modules)}, attendu {sorted(WHEEL)}')
        entry_points = next((n for n in names if n.endswith('.dist-info/entry_points.txt')), None)
        if not entry_points or ENTRY_POINT not in wheel.read(entry_points).decode():
            errors.append(f'wheel : point d’entrée « {ENTRY_POINT} » absent')
        if not any(n.endswith('.dist-info/licenses/LICENSE') for n in names):
            errors.append('wheel : LICENSE absente')
    with tarfile.open(single(folder, '*.tar.gz')) as sdist:
        root = Path(sdist.name).name.removesuffix('.tar.gz')
        names = {member.name.removeprefix(root + '/') for member in sdist if not member.isdir()}
        if names != SDIST:
            errors.append(f'sdist : fichiers manquants {sorted(SDIST - names)}, inattendus {sorted(names - SDIST)}')
    if errors:
        raise SystemExit('Échec :\n' + '\n'.join(errors))
    print(f'OK : artefacts conformes dans {folder}')


if __name__ == '__main__':
    main()
