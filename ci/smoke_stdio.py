"""Lance une commande serveur MCP en stdio contre la Livebox simulée de test_server.py.

Usage : python ci/smoke_stdio.py [--bind ADRESSE] [--url-host HÔTE] -- COMMANDE [ARGS...]
La commande reçoit LIVEBOX_URL et LIVEBOX_PASSWORD dans son environnement.
"""
import argparse
import asyncio
import sys
import threading
from http.server import HTTPServer
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

sys.path.append(str(Path(__file__).resolve().parent.parent))
from test_server import Router  # noqa: E402

TOOLS = {
    'livebox_identify', 'livebox_status', 'livebox_fiber', 'livebox_devices', 'livebox_wifi', 'livebox_dhcp',
    'livebox_system', 'livebox_backup', 'livebox_services', 'livebox_traffic', 'livebox_ipv6',
    'livebox_device_summary', 'livebox_firewall', 'livebox_exposure', 'livebox_forwardings',
}
EXPECTED = {
    'livebox_identify': {'model': 'W7', 'firmware': 'test'},
    'livebox_devices': {'devices': [{'name': 'NAS', 'interface': 'eth0'}]},
}


def check(condition, message):
    if not condition:
        raise SystemExit(f'Échec : {message}')


async def smoke(command, url):
    params = StdioServerParameters(command=command[0], args=command[1:],
                                   env={'LIVEBOX_URL': url, 'LIVEBOX_PASSWORD': 'test'})
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        tools = {tool.name for tool in (await client.list_tools()).tools}
        check(tools == TOOLS, f'outils exposés {sorted(tools)}')
        for name, expected in EXPECTED.items():
            result = await client.call_tool(name)
            check(result.structuredContent == expected, f'{name} → {result.content}')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--bind', default='127.0.0.1')
    parser.add_argument('--url-host', help='hôte de la simulation vu par le serveur (défaut : --bind)')
    parser.add_argument('--timeout', type=float, default=600)
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ['--'] else args.command
    check(command, 'commande manquante')
    router = HTTPServer((args.bind, 0), Router)
    threading.Thread(target=router.serve_forever, args=(0.02,), daemon=True).start()
    url = f'http://{args.url_host or args.bind}:{router.server_port}/'
    try:
        asyncio.run(asyncio.wait_for(smoke(command, url), args.timeout))
    finally:
        router.shutdown()
        router.server_close()
    print(f'OK : {" ".join(command)}')


if __name__ == '__main__':
    main()
