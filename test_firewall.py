"""Diagnostics du pare-feu via MCP stdio et Livebox simulée sur loopback."""
from test_diagnostics import DENIED, DiagnosticCase


class Firewall(DiagnosticCase):
    async def test_levels_and_configured_ping(self):
        result = await self.call('livebox_firewall', replies={
            ('Firewall', 'getFirewallLevel', None): {'status': 'Medium'},
            ('Firewall', 'getFirewallIPv6Level', None): {'status': 'Custom'},
            ('Firewall', 'getRespondToPing', None): {'status': {
                'enableIPv4': 'false', 'enableIPv6': True, 'sourceInterface': 'SECRET-BODY'}},
        })
        self.assertEqual(result.structuredContent, {
            'ipv4_level': 'Medium', 'ipv6_level': 'Custom', 'ping': {'ipv4': False, 'ipv6': True},
            'unavailable': {},
        })

    async def test_untrusted_level_and_partial_ping(self):
        result = await self.call('livebox_firewall', replies={
            ('Firewall', 'getFirewallLevel', None): {'status': 'SECRET-BODY'},
            ('Firewall', 'getFirewallIPv6Level', None): DENIED,
            ('Firewall', 'getRespondToPing', None): {'status': {'enableIPv4': 'false'}},
        })
        data = result.structuredContent
        self.assertIsNone(data['ipv4_level'])
        self.assertIsNone(data['ipv6_level'])
        self.assertIn('non autorisée', data['unavailable']['ipv6_level'])
        self.assertEqual(data['ping'], {'ipv4': False, 'ipv6': None})

    async def test_exposure_without_targets_or_ports(self):
        result = await self.call('livebox_exposure', replies={
            ('UPnP-IGD', 'get', None): {'status': {'Enable': 'false'}},
            ('RemoteAccess', 'get', None): {'status': {'Enable': 'false', 'Port': 43219, 'User': 'SECRET-KEY'}},
            ('Firewall', 'getDMZ', None): {'status': {
                'SECRET-SSID': {'Enable': 'false'},
                'SECRET-KEY': {'Enable': True, 'DestinationIPAddress': '192.168.1.15'},
            }},
        })
        self.assertEqual(result.structuredContent, {
            'upnp_enabled': False, 'remote_admin_enabled': False, 'dmz_enabled': True, 'unavailable': {},
        })
        self.assertNotIn('43219', str(result))

    async def test_missing_dmz_state_is_not_disabled(self):
        result = await self.call('livebox_exposure', replies={
            ('UPnP-IGD', 'get', None): DENIED,
            ('RemoteAccess', 'get', None): {'status': {'Enable': False}},
            ('Firewall', 'getDMZ', None): {'status': {'SECRET-KEY': {}, 'other': {'Enable': 'false'}}},
        })
        data = result.structuredContent
        self.assertIsNone(data['upnp_enabled'])
        self.assertIsNone(data['dmz_enabled'])
        self.assertIs(data['remote_admin_enabled'], False)
        self.assertEqual(set(data['unavailable']), {'upnp', 'dmz'})

    async def test_rule_counts_only(self):
        result = await self.call('livebox_forwardings', replies={
            ('Firewall', 'getPortForwarding', None): {'status': {
                'webui_SECRET-SSID': {'Enable': True, 'DestinationIPAddress': '192.168.1.14', 'InternalPort': 43219},
                'SECRET-KEY': {'Enable': 'false', 'Description': 'SECRET-BODY', 'ExternalPort': '43219'},
                'other': {'DestinationMACAddress': 'A4:3E:51:00:00:12'},
            }},
            ('Firewall', 'getPinhole', None): {'status': {
                'SECRET-KEY': {'Enable': 'false', 'DestinationIPAddress': '2001:db8::1', 'DestinationPort': 43219},
                'other': {'Enable': 'SECRET-BODY'},
            }},
        })
        self.assertEqual(result.structuredContent, {
            'nat': {'total': 3, 'enabled': 1, 'disabled': 1, 'unknown': 1},
            'pinholes': {'total': 2, 'enabled': 0, 'disabled': 1, 'unknown': 1},
            'unavailable': {},
        })
        self.assertNotIn('43219', str(result))
        self.assertNotIn('2001:db8', str(result))

    async def test_empty_rules_and_denied_rules_are_distinct(self):
        result = await self.call('livebox_forwardings', replies={
            ('Firewall', 'getPortForwarding', None): DENIED,
            ('Firewall', 'getPinhole', None): {'status': {}},
        })
        data = result.structuredContent
        self.assertIsNone(data['nat'])
        self.assertIn('non autorisée', data['unavailable']['nat'])
        self.assertEqual(data['pinholes'], {'total': 0, 'enabled': 0, 'disabled': 0, 'unknown': 0})

    async def test_no_usable_data(self):
        async with self.connect(replies={
            ('Firewall', 'getPortForwarding', None): {'status': None},
            ('Firewall', 'getPinhole', None): DENIED,
            ('UPnP-IGD', 'get', None): {'status': {}},
            ('Firewall', 'getFirewallLevel', None): {'status': 'SECRET-BODY'},
        }) as client:
            for name in ('livebox_firewall', 'livebox_exposure', 'livebox_forwardings'):
                with self.subTest(tool=name):
                    result = await client.call_tool(name)
                    self.assertPrivate(result)
                    self.assertTrue(result.isError)
                    self.assertIn('Aucune donnée exploitable', result.content[0].text)
