"""Diagnostics Wi-Fi et DHCP contre une Livebox simulée, via un vrai client MCP stdio.

Les réponses imitent le format d'une W7 (interfaces sans suffixe numérique, erreurs
renvoyées en HTTP 200 dans le corps JSON). Elles ne certifient pas un firmware réel.
"""
from contextlib import asynccontextmanager
import json
import secrets
import socket
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

PASSWORD = secrets.token_hex(16)
PRIVATE_FIELDS = ('SECRET-SSID', 'SECRET-KEY', 'SECRET-BODY', 'A4:3E:51', 'DA:11:22', '192.168.1.')
NOT_FOUND = {'errors': [{'error': 196618, 'description': 'Object or parameter not found', 'info': 'SECRET-BODY'}]}
DENIED = {'errors': [{'error': 13, 'description': 'Permission denied', 'info': 'SECRET-BODY'}]}


def vap(ssid_suffix, security, enabled=True, wps=False):
    return {'SSID': f'SECRET-SSID-{ssid_suffix}', 'BSSID': 'A4:3E:51:00:00:01', 'Enable': enabled,
            'VAPStatus': 'Up' if enabled else 'Down', 'SSIDAdvertisementEnabled': True,
            'Security': {'ModeEnabled': security, 'KeyPassPhrase': 'SECRET-KEY', 'PreSharedKey': 'SECRET-KEY'},
            'WPS': {'Enable': wps, 'SelfPIN': 'SECRET-KEY'}}


W7_WIFI = {
    ('NMC.Wifi', 'get', None): {'status': {'Enable': True, 'Status': True, 'WPSEnable': False}},
    ('NMC.Guest', 'get', None): {'status': {'Enable': False}},
    ('NeMo.Intf.lan', 'getMIBs', 'wlanradio'): {'status': {'wlanradio': {
        'rad2g0': {'OperatingFrequencyBand': '2.4GHz', 'Enable': 1, 'Status': 'Up', 'Channel': 6,
                   'AutoChannelEnable': True, 'CurrentOperatingChannelBandwidth': '20MHz',
                   'OperatingStandards': 'b,g,n,ax,be', 'MACAddress': 'A4:3E:51:00:00:02'},
        'rad6g0': {'OperatingFrequencyBand': '6GHz', 'Enable': True, 'Status': 'Down', 'Channel': '37',
                   'AutoChannelEnable': 'false', 'OperatingChannelBandwidth': '320MHz', 'OperatingStandards': 'ax,be'},
    }}},
    ('NeMo.Intf.lan', 'getMIBs', 'wlanvap'): {'status': {'wlanvap': {
        'vap2g0priv': vap('2g', 'WPA2-WPA3-Personal', wps=True),
        'vap6g0priv': vap('6g', 'WPA3-Personal'),
    }}},
    ('NeMo.Intf.guest', 'getMIBs', 'wlanvap'): {'status': {'wlanvap': {
        'vap5g0guest': vap('guest', 'WPA2-Personal', enabled=False),
    }}},
}

DHCP_POOL = {'status': {'default': {'Enable': True, 'Status': 'Enabled', 'MinAddress': '192.168.1.10',
                                    'MaxAddress': '192.168.1.150', 'LeaseTime': 86400, 'DNSServers': '192.168.1.1'}}}
DHCP = {
    ('DHCPv4.Server.Pool.default', 'get', None): DHCP_POOL,
    ('DHCPv4.Server.Pool.default', 'getLeases', None): {'status': {'default': {
        'a': {'MACAddress': 'a4:3e:51:00:00:10', 'IPAddress': '192.168.1.20', 'Reserved': True, 'Active': True,
              'FriendlyName': 'SECRET-SSID-host', 'LeaseTimeRemaining': 3600},
        'b': {'MACAddress': 'da:11:22:33:44:55', 'IPAddress': '192.168.1.21', 'Reserved': False, 'Active': True},
        'c': {'MACAddress': 'a4:3e:51:00:00:11', 'IPAddress': '192.168.1.22', 'Reserved': 'false', 'Active': 'false'},
    }}},
    ('DHCPv4.Server.Pool.default', 'getStaticLeases', None): {'status': [
        {'MACAddress': 'A4:3E:51:00:00:10', 'IPAddress': '192.168.1.20',
         'LeasePath': 'DHCPv4.Server.Pool.default.Rule.1.Lease.01:A4:3E:51:00:00:10'},
        {'MACAddress': 'A4:3E:51:00:00:10', 'IPAddress': '192.168.1.30',
         'LeasePath': 'DHCPv4.Server.Pool.default.Rule.1.Lease.01:DA:11:22:33:44:55'},
    ]},
}


class Router(BaseHTTPRequestHandler):
    """Livebox simulée. `replies` associe (service, méthode, mibs) à un corps JSON, un entier
    (code HTTP) ou des octets bruts. Une méthode inconnue répond comme la box : HTTP 200 et erreur 196618."""
    replies: dict = {}
    login_status = 200
    expire_session = False

    def log_message(self, *args):
        pass

    def reply(self, status, body=b''):
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        call = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        service, method = call['service'], call['method']
        if (service, method) == ('sah.Device.Information', 'createContext'):
            if self.login_status != 200:
                return self.reply(self.login_status, b'{}')
            ok = call['parameters']['password'] == PASSWORD
            return self.reply(200, json.dumps({'data': {'contextID': 'session'} if ok else {}}).encode())
        if self.expire_session or self.headers.get('X-Context') != 'session':
            return self.reply(403, b'{}')
        answer = self.replies.get((service, method, (call.get('parameters') or {}).get('mibs')), NOT_FOUND)
        if isinstance(answer, int):
            return self.reply(answer, b'{}')
        self.reply(200, answer if isinstance(answer, bytes) else json.dumps(answer).encode())


class DiagnosticCase(unittest.IsolatedAsyncioTestCase):
    @asynccontextmanager
    async def connect(self, replies=None, password=PASSWORD, url=None, **behaviour):
        handler = type('Box', (Router,), {'replies': replies or {}, **behaviour})
        router = HTTPServer(('127.0.0.1', 0), handler)
        threading.Thread(target=router.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(router.server_close)
        self.addCleanup(router.shutdown)
        params = StdioServerParameters(command=sys.executable, args=['-m', 'livebox_mcp'], env={
            'LIVEBOX_URL': url or f'http://127.0.0.1:{router.server_port}/', 'LIVEBOX_PASSWORD': password})
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            yield client

    def assertPrivate(self, result):
        dumped = str(result)
        self.assertNotIn(PASSWORD, dumped)
        for secret in PRIVATE_FIELDS:
            self.assertNotIn(secret, dumped)

    async def call(self, tool, **options):
        async with self.connect(**options) as client:
            result = await client.call_tool(tool)
        self.assertPrivate(result)
        return result


class Diagnostics(DiagnosticCase):
    async def test_tools_are_read_only_and_existing_ones_kept(self):
        async with self.connect() as client:
            tools = (await client.list_tools()).tools
        names = {tool.name for tool in tools}
        self.assertLessEqual({'livebox_identify', 'livebox_status', 'livebox_fiber', 'livebox_devices',
                              'livebox_wifi', 'livebox_dhcp'}, names)
        for tool in tools:
            self.assertTrue(tool.annotations.readOnlyHint, tool.name)
            self.assertFalse(tool.annotations.destructiveHint, tool.name)

    async def test_wifi_full_w7(self):
        result = await self.call('livebox_wifi', replies=W7_WIFI)
        self.assertFalse(result.isError, result.content)
        self.assertEqual(result.structuredContent, {
            'enabled': True, 'wps_enabled': False, 'guest_enabled': False,
            'radios': [
                {'radio': 'rad2g0', 'band': '2.4GHz', 'enabled': True, 'status': 'Up', 'channel': 6,
                 'auto_channel': True, 'bandwidth': '20MHz', 'standards': 'b,g,n,ax,be'},
                {'radio': 'rad6g0', 'band': '6GHz', 'enabled': True, 'status': 'Down', 'channel': 37,
                 'auto_channel': False, 'bandwidth': '320MHz', 'standards': 'ax,be'},
            ],
            'networks': [
                {'interface': 'vap2g0priv', 'band': '2.4GHz', 'guest': False, 'enabled': True, 'status': 'Up',
                 'security_mode': 'WPA2-WPA3-Personal', 'wpa3': True, 'wps_enabled': True, 'ssid_broadcast': True},
                {'interface': 'vap6g0priv', 'band': '6GHz', 'guest': False, 'enabled': True, 'status': 'Up',
                 'security_mode': 'WPA3-Personal', 'wpa3': True, 'wps_enabled': False, 'ssid_broadcast': True},
                {'interface': 'vap5g0guest', 'band': '5GHz', 'guest': True, 'enabled': False, 'status': 'Down',
                 'security_mode': 'WPA2-Personal', 'wpa3': False, 'wps_enabled': False, 'ssid_broadcast': True},
            ],
            'unavailable': {},
        })

    async def test_wifi_partial(self):
        replies = {key: value for key, value in W7_WIFI.items() if key[2] != 'wlanradio'}
        replies[('NeMo.Intf.lan', 'getMIBs', 'wlanradio')] = DENIED
        replies[('NMC.Guest', 'get', None)] = DENIED
        replies[('NMC.Wifi', 'get', None)] = b'<html>SECRET-BODY</html>'
        result = await self.call('livebox_wifi', replies=replies)
        self.assertFalse(result.isError, result.content)
        content = result.structuredContent
        self.assertEqual(content['unavailable'], {
            'state': 'réponse illisible ou incompatible avec ce firmware',
            'guest': 'lecture non autorisée pour ce compte',
            'radios': 'aucune donnée renvoyée',
        })
        self.assertEqual((content['enabled'], content['wps_enabled'], content['guest_enabled']), (None, None, None))
        self.assertEqual(content['radios'], [])
        self.assertEqual([n['interface'] for n in content['networks']], ['vap2g0priv', 'vap6g0priv', 'vap5g0guest'])

    async def test_operational_status_is_not_configuration(self):
        replies = dict(W7_WIFI)
        replies[('NeMo.Intf.lan', 'getMIBs', 'wlanradio')] = {'status': {'wlanradio': {
            'rad2g0': {'RadioStatus': 'Up'}, 'rad5g0': {'Enable': True, 'RadioStatus': 'Down'},
        }}}
        replies[('NeMo.Intf.lan', 'getMIBs', 'wlanvap')] = {'status': {'wlanvap': {
            'vap2g0priv': {'VAPStatus': 'Up'}, 'vap5g0priv0': {'Status': 'Down'},
        }}}
        result = await self.call('livebox_wifi', replies=replies)
        content = result.structuredContent
        self.assertEqual([(r['status'], r['enabled']) for r in content['radios']],
                         [('Up', None), ('Down', True)])
        self.assertEqual([(v['status'], v['enabled']) for v in content['networks'][:2]],
                         [('Up', None), ('Down', None)])

    async def test_wifi_unknown_flags(self):
        replies = dict(W7_WIFI)
        replies[('NeMo.Intf.lan', 'getMIBs', 'wlanvap')] = {'status': {'wlanvap': {'vap2g0priv': {}}}}
        for payload, expected in [({'Enable': 'false'}, False), ({}, None)]:
            replies[('NMC.Guest', 'get', None)] = {'status': payload}
            result = await self.call('livebox_wifi', replies=replies)
            content = result.structuredContent
            self.assertIs(content['guest_enabled'], expected)
            self.assertEqual('guest' in content['unavailable'], expected is None)
            for key in ('enabled', 'wps_enabled', 'wpa3', 'ssid_broadcast'):
                self.assertIsNone(content['networks'][0][key])

    async def test_invalid_pool_preserves_leases(self):
        replies = dict(DHCP)
        replies[('DHCPv4.Server.Pool.default', 'get', None)] = {'status': [1]}
        result = await self.call('livebox_dhcp', replies=replies)
        content = result.structuredContent
        self.assertIn('pool', content['unavailable'])
        self.assertEqual(content['leases']['active'], 2)
        self.assertEqual(content['reservations']['total'], 2)

    async def test_wifi_nothing_readable(self):
        result = await self.call('livebox_wifi', replies={})
        self.assertTrue(result.isError)
        self.assertIn('Aucun diagnostic Wi-Fi disponible', result.content[0].text)
        self.assertIn('non disponible sur ce firmware', result.content[0].text)

    async def test_dhcp_full(self):
        result = await self.call('livebox_dhcp', replies=DHCP)
        self.assertFalse(result.isError, result.content)
        self.assertEqual(result.structuredContent, {
            'enabled': True, 'status': 'Enabled', 'lease_time_s': 86400, 'pool_size': 141,
            'leases': {'total': 3, 'active': 2, 'reserved': 1, 'dynamic': 2},
            'pool_usage_percent': 1.4,
            'reservations': {'total': 2, 'randomized_mac': 1},
            'unavailable': {},
        })

    async def test_dhcp_partial(self):
        replies = dict(DHCP)
        replies[('DHCPv4.Server.Pool.default', 'get', None)] = {'status': {'Enable': 'true', 'Status': 'Enabled'}}
        replies[('DHCPv4.Server.Pool.default', 'getLeases', None)] = DENIED
        replies[('DHCPv4.Server.Pool.default', 'getStaticLeases', None)] = {'status': []}
        result = await self.call('livebox_dhcp', replies=replies)
        self.assertFalse(result.isError, result.content)
        self.assertEqual(result.structuredContent, {
            'enabled': True, 'status': 'Enabled', 'lease_time_s': None, 'pool_size': None,
            'leases': None, 'pool_usage_percent': None,
            'reservations': {'total': 0, 'randomized_mac': 0},
            'unavailable': {'leases': 'lecture non autorisée pour ce compte',
                            'pool_size': 'plage d’adresses absente ou illisible'},
        })

    async def test_dhcp_nothing_readable(self):
        result = await self.call('livebox_dhcp', replies={})
        self.assertTrue(result.isError)
        self.assertIn('Aucun diagnostic DHCP disponible', result.content[0].text)

    async def test_missing_password(self):
        for tool in ('livebox_wifi', 'livebox_dhcp'):
            result = await self.call(tool, password='')
            self.assertTrue(result.isError)
            self.assertIn('LIVEBOX_PASSWORD', result.content[0].text)

    async def test_rejected_password(self):
        for options in ({'password': 'wrong-' + PASSWORD}, {'login_status': 401}):
            result = await self.call('livebox_wifi', replies=W7_WIFI, **options)
            self.assertTrue(result.isError, options)
            self.assertIn('Connexion refusée', result.content[0].text)
            self.assertIn('patientez', result.content[0].text)
            self.assertNotIn('wrong-', str(result))

    async def test_session_refused_mid_diagnostic(self):
        result = await self.call('livebox_dhcp', replies=DHCP, expire_session=True)
        self.assertTrue(result.isError)
        self.assertIn('Session refusée', result.content[0].text)

    async def test_unreachable_box(self):
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        result = await self.call('livebox_wifi', url=f'http://127.0.0.1:{port}/')
        self.assertTrue(result.isError)
        self.assertIn('Livebox inaccessible', result.content[0].text)

    async def test_unexpected_http_status(self):
        result = await self.call('livebox_dhcp', replies={('DHCPv4.Server.Pool.default', 'get', None): 500})
        self.assertTrue(result.isError)
        self.assertIn('Réponse HTTP inattendue de la Livebox (500)', result.content[0].text)


if __name__ == '__main__':
    unittest.main()
