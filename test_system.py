"""Diagnostics système et services via MCP stdio contre une Livebox simulée."""
from test_diagnostics import DENIED, DiagnosticCase


SYSTEM = ('DeviceInfo', 'get', None)
BACKUP = ('NMC.NetworkConfig', 'get', None)
IPTV = ('NMC.OrangeTV', 'getIPTVStatus', None)
VOICE = ('VoiceService.VoiceApplication', 'listTrunks', None)


class RecordedReplies(dict):
    def __init__(self, replies):
        super().__init__(replies)
        self.calls = []

    def get(self, key, default=None):
        self.calls.append(key)
        return super().get(key, default)


class SystemDiagnostics(DiagnosticCase):
    async def test_system_single_read_without_identifiers(self):
        replies = RecordedReplies({SYSTEM: {'status': {
            'ProductClass': 'Livebox W7', 'SoftwareVersion': 'SGW7-fr-G03.R09.C02_02', 'UpTime': '0',
            'SerialNumber': 'SECRET-KEY', 'BaseMAC': 'A4:3E:51:00:00:01', 'ModelName': 'SECRET-BODY',
        }}})
        result = await self.call('livebox_system', replies=replies)
        self.assertEqual(replies.calls, [SYSTEM])
        self.assertEqual(result.structuredContent, {
            'model': 'Livebox W7', 'firmware': 'SGW7-fr-G03.R09.C02_02', 'uptime_s': 0, 'unavailable': {},
        })

    async def test_system_invalid_fields(self):
        result = await self.call('livebox_system', replies={SYSTEM: {'status': {
            'ProductClass': 'SECRET-KEY', 'ModelName': 'Livebox 6', 'SoftwareVersion': '192.168.1.3', 'UpTime': True,
        }}})
        self.assertEqual(result.structuredContent['model'], 'Livebox 6')
        self.assertEqual(set(result.structuredContent['unavailable']), {'firmware', 'uptime_s'})

    async def test_backup_only_reads_metadata(self):
        replies = RecordedReplies({BACKUP: {'status': {
            'Enable': 'true', 'Status': 'Success', 'ConfigDate': '2025-08-03T14:15:16Z',
            'Config': 'SECRET-BODY', 'ConfigID': 'SECRET-KEY',
        }}})
        result = await self.call('livebox_backup', replies=replies)
        self.assertEqual(replies.calls, [BACKUP])
        self.assertEqual(result.structuredContent, {
            'enabled': True, 'status': 'Success', 'last_backup': '2025-08-03T14:15:16Z', 'unavailable': {},
        })

    async def test_backup_disabled_and_invalid_date(self):
        result = await self.call('livebox_backup', replies={BACKUP: {'status': {
            'Enable': 'false', 'Status': 'SECRET-KEY', 'ConfigDate': '2025-02-31T14:15:16Z',
        }}})
        self.assertIs(result.structuredContent['enabled'], False)
        self.assertEqual(set(result.structuredContent['unavailable']), {'last_backup', 'status'})

    async def test_services_no_call_log_or_number(self):
        replies = RecordedReplies({
            IPTV: {'status': {'IPTVStatus': 'Available', 'Device': 'SECRET-SSID'}},
            VOICE: {'status': [{'trunk_lines': [{'enable': 'Enabled', 'status': 'Up', 'number': '0123456789'}]}]},
        })
        result = await self.call('livebox_services', replies=replies)
        self.assertCountEqual(replies.calls, [IPTV, VOICE])
        self.assertNotIn('0123456789', str(result))
        self.assertEqual(result.structuredContent, {'iptv': 'Available', 'voip': 'Up', 'unavailable': {}})

    async def test_services_disabled_line_and_unavailable_iptv(self):
        result = await self.call('livebox_services', replies={IPTV: DENIED, VOICE: {'status': []}})
        self.assertEqual(result.structuredContent['voip'], 'Disabled')
        self.assertIn('iptv', result.structuredContent['unavailable'])

    async def test_missing_voice_is_not_disabled(self):
        result = await self.call('livebox_services', replies={
            IPTV: {'status': {'IPTVStatus': 'Unavailable'}}, VOICE: {'status': None},
        })
        self.assertIsNone(result.structuredContent['voip'])
        self.assertIn('voip', result.structuredContent['unavailable'])

    async def test_nothing_usable(self):
        replies = {
            SYSTEM: DENIED, BACKUP: {'status': {'ConfigDate': 'SECRET-KEY'}},
            IPTV: {'status': {'IPTVStatus': 'SECRET-BODY'}},
            VOICE: {'status': [{'trunk_lines': [{'enable': 'Enabled', 'status': 'SECRET-SSID'}]}]},
        }
        async with self.connect(replies) as client:
            for tool in ('livebox_system', 'livebox_backup', 'livebox_services'):
                with self.subTest(tool=tool):
                    result = await client.call_tool(tool)
                    self.assertPrivate(result)
                    self.assertTrue(result.isError)
                    self.assertIn('Aucune information disponible', result.content[0].text)
