"""Build a local MCPB archive from the wheel's allowlist and its registry entry."""
import hashlib
import json
from pathlib import Path
import sys
import tomllib
from zipfile import ZIP_DEFLATED, ZipFile


def main():
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    project = tomllib.loads(Path('pyproject.toml').read_text(encoding='utf-8'))
    manifest = json.loads(Path('manifest.json').read_text(encoding='utf-8'))
    version = project['project']['version']
    if version != manifest['version']:
        raise SystemExit('Version MCPB incompatible avec pyproject.toml')
    bundle = out / 'livebox-mcp.mcpb'
    modules = project['tool']['hatch']['build']['targets']['wheel']['only-include']
    with ZipFile(bundle, 'w', compression=ZIP_DEFLATED) as archive:
        for name in [*modules, 'manifest.json', 'pyproject.toml', 'uv.lock', 'README.md', 'LICENSE']:
            archive.write(name)
    repo = project['project']['urls']['Source']
    metadata = {
        '$schema': 'https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json',
        'name': 'io.github.Romariin/livebox-mcp',
        'title': manifest['display_name'], 'description': manifest['description'], 'version': version,
        'repository': {'url': repo, 'source': 'github'},
        'packages': [{
            'registryType': 'mcpb', 'transport': {'type': 'stdio'},
            'identifier': f'{repo}/releases/download/v{version}/{bundle.name}',
            'fileSha256': hashlib.sha256(bundle.read_bytes()).hexdigest(),
        }],
    }
    (out / 'server.json').write_text(json.dumps(metadata, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
