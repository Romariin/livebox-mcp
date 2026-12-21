"""Diagnostics réseau via le client MCP stdio et la Livebox simulée."""
from test_diagnostics import DENIED, DiagnosticCase

STATS = ('NeMo.Intf.veip0', 'getNetDevStats', None)
IPV6 = ('NMC.IPv6', 'get', None)
WAN = ('NMC', 'getWANStatus', None)
DEVICES = ('Devices', 'get', None)


class NetworkDiagnostics(DiagnosticCase):
    async def test_traffic_counters_and_missing_fields(self):
        result = await self.call('livebox_traffic', replies={STATS: {'status': {
            'RxBytes': '12345678901234', 'TxBytes': 0, 'RxPackets': 25, 'TxPackets': '0',
            'RxErrors': 0, 'TxErrors': 'SECRET-BODY', 'RxDiscards': 3, 'TxDropped': 4,
            'RxDropped': False, 'IPAddress': '192.168.1.1', 'Multicast': 7, 'Collisions': 0,
        }}})
        self.assertFalse(result.isError, result.content)
        self.assertEqual(result.structuredContent, {
            'rx_bytes': 12345678901234, 'tx_bytes': 0, 'rx_packets': 25, 'tx_packets': 0,
            'rx_errors': 0, 'tx_errors': None, 'rx_discards': 3, 'tx_discards': None,
            'rx_dropped': None, 'tx_dropped': 4, 'multicast': 7, 'collisions': 0,
        })

    async def test_ipv6_without_addresses(self):
        result = await self.call('livebox_ipv6', replies={
            IPV6: {'status': {'Enable': '1', 'Status': 'Connected', 'PrefixDelegationEnable': True,
                              'IPv6Address': '2001:db8::2/64', 'IPv4UserRequested': False, 'DNS': '2001:db8::1'}},
            WAN: {'status': {'LinkState': 'up', 'WanState': 'up', 'IPv6Address': '2001:db8::2',
                             'IPv6DelegatedPrefix': '2001:db8:1234::/56', 'IPAddress': '192.168.1.1'}},
        })
        self.assertFalse(result.isError, result.content)
        self.assertNotIn('2001:db8', str(result))
        self.assertEqual(result.structuredContent, {
            'ipv6': {'enabled': True, 'connected': True, 'prefix_delegation_enabled': True,
                     'has_address': True, 'ipv4_user_requested': False},
            'wan': {'wan_up': True, 'has_address': True, 'has_delegated_prefix': True},
            'unavailable': {},
        })

    async def test_ipv6_partial_and_disabled(self):
        result = await self.call('livebox_ipv6', replies={
            IPV6: {'status': {'Enable': 0, 'Status': 'SECRET-BODY'}}, WAN: DENIED,
        })
        self.assertFalse(result.isError, result.content)
        self.assertEqual(result.structuredContent['ipv6'], {
            'enabled': False, 'connected': None, 'prefix_delegation_enabled': None,
            'has_address': None, 'ipv4_user_requested': None,
        })
        self.assertIsNone(result.structuredContent['wan'])
        self.assertIn('wan', result.structuredContent['unavailable'])

    async def test_ipv6_empty_not_missing(self):
        result = await self.call('livebox_ipv6', replies={
            WAN: {'status': {'WanState': 'down', 'IPv6Address': '', 'IPv6DelegatedPrefix': 'SECRET-BODY'}},
        })
        self.assertFalse(result.isError, result.content)
        self.assertEqual(result.structuredContent['wan'], {
            'wan_up': False, 'has_address': False, 'has_delegated_prefix': None,
        })
        self.assertIn('ipv6', result.structuredContent['unavailable'])

    async def test_device_aggregates_only(self):
        result = await self.call('livebox_device_summary', replies={DEVICES: {'status': [
            {'PhysAddress': 'DA:11:22:33:44:55', 'Active': True, 'Name': 'SECRET-SSID',
             'InterfaceName': 'vap5g0priv', 'IPv4Address': [{'Address': '192.168.1.22'}]},
            {'PhysAddress': 'A4:3E:51:00:00:10', 'Active': '0', 'Layer2Interface': 'eth0'},
            {'PhysAddress': 'A4:3E:51:00:00:11', 'InterfaceName': 'SECRET-KEY'},
            {'PhysAddress': 'A4:3E:51:00:00:12', 'Active': 1, 'InterfaceName': 'WiFi'},
            {'Active': True, 'Name': 'SECRET-BODY'},
        ]}})
        self.assertFalse(result.isError, result.content)
        self.assertEqual(result.structuredContent, {
            'total': 4, 'active': 2, 'inactive': 1, 'unknown': 1,
            'interfaces': {'wifi': 2, 'ethernet': 1, 'other': 1}, 'locally_administered_macs': 1,
        })

    async def test_empty_inventory(self):
        result = await self.call('livebox_device_summary', replies={DEVICES: {'status': []}})
        self.assertFalse(result.isError, result.content)
        self.assertEqual(result.structuredContent['total'], 0)
        self.assertEqual(result.structuredContent['interfaces'], {})

    async def test_no_usable_readings(self):
        async with self.connect(replies={STATS: {'status': {'RxBytes': -1, 'TxBytes': 'SECRET-BODY'}},
                                         WAN: {'status': {'LinkState': 'up', 'WanState': 'up'}},
                                         IPV6: DENIED, DEVICES: {'status': None}}) as client:
            for tool in ('livebox_traffic', 'livebox_ipv6', 'livebox_device_summary'):
                with self.subTest(tool=tool):
                    result = await client.call_tool(tool)
                    self.assertPrivate(result)
                    self.assertTrue(result.isError)
                    self.assertIn('Aucun', result.content[0].text)
