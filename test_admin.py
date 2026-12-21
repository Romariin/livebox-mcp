import io
import json
import os
import tempfile
from unittest.mock import patch
from urllib.parse import unquote

from mcp.types import ElicitResult

import livebox_admin as admin
from test_server import Router, StdioCase

MAC = '02:00:00:00:00:01'
IP = '192.168.1.23'
POOL = 'DHCPv4.Server.Pool.default'
DEVICE = 'Devices.Device.' + MAC


FORWARDING = {'id': 'string', 'origin': 'string', 'sourceInterface': 'string', 'externalPort': 'string',
              'internalPort': 'string', 'destinationIPAddress': 'string', 'sourcePrefix': 'string',
              'protocol': 'string', 'enable': 'bool', 'persistent': 'bool', 'description': 'string',
              'destinationMACAddress': 'string', 'leaseDuration': 'int32', 'upnpv1Compat': 'bool'}
RULE = {'Id': 'webui_NAS', 'Origin': 'webui', 'Description': 'NAS', 'SourceInterface': 'data', 'Protocol': '6',
        'ExternalPort': '8443', 'InternalPort': '443', 'DestinationIPAddress': IP, 'Enable': True}
ADD = {'name': 'Web', 'ip': IP, 'internal_port': 80, 'external_port': '8080', 'protocol': 'both'}


class Terminal(io.StringIO):
    def isatty(self):
        return True


class AdminRouter(Router):
    signatures = {
        'NMC.Guest': [('set', 'void', {'Enable': 'bool'})],
        'NMC': [('reboot', 'void', {'reason': 'string'})],
        'NMC.Wifi': [('setWPSEnable', 'void', {'enable': 'bool'})],
        'Firewall': [('setPortForwarding', 'string', FORWARDING), ('commit', 'bool', {}),
                     ('deletePortForwarding', 'bool', {
                         'id': 'string', 'origin': 'string', 'destinationIPAddress': 'string'})],
        POOL: [('addStaticLease', 'void', {'MACAddress': 'string', 'IPAddress': 'string'}),
               ('deleteStaticLease', 'void', {'MACAddress': 'string'})],
        DEVICE: [('setName', 'bool', {'name': 'string', 'source': 'string'})],
        'Scheduler': [('addSchedule', 'bool', {'type': 'string', 'info': 'schedule_t'}),
                      ('overrideSchedule', 'bool', {'type': 'string', 'ID': 'string', 'override': 'string'})],
    }

    def reply(self, body):
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def do_GET(self):
        path = unquote(self.path.split('?')[0]).removeprefix('/sysbus/').replace('/', '.')
        self.reply({'functions': [
            {'name': name, 'type': result, 'arguments': [{'name': k, 'type': v} for k, v in args.items()]}
            for name, result, args in self.signatures.get(path, [])]})

    def do_POST(self):
        if self.headers.get('X-Context') != 'session':
            return super().do_POST()
        call = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        pair = call['service'], call['method']
        if pair == ('Scheduler', 'getSchedules'):
            return self.reply({'status': self.schedule_status, 'data': self.schedules})
        if pair == ('NMC.Guest', 'get'):
            return self.reply({'status': self.guest})
        if pair == ('Devices', 'get'):
            return self.reply({'status': self.devices})
        if pair == ('Firewall', 'getPortForwarding'):
            return self.reply({'status': self.rules})
        if pair == (POOL, 'get'):
            return self.send_error(self.pool) if isinstance(self.pool, int) else self.reply(self.pool)
        if pair == (POOL, 'getStaticLeases'):
            return self.reply({'status': [{'MACAddress': MAC, 'IPAddress': IP}]})
        self.writes.append((*pair, call['parameters']))
        if self.forbidden:
            return self.send_error(403)
        answer = self.answers.get(pair[1], self.answer)
        return self.send_error(answer) if isinstance(answer, int) else self.reply(answer)


class Administration(StdioCase):
    def setUp(self):
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, XDG_STATE_HOME=self.directory))

        class Simulation(AdminRouter):
            writes = []
            schedules = {'scheduleInfo': []}
            guest = {'Enable': True}
            answer = {'status': True}
            answers = {'setPortForwarding': {'status': 'webui_Web', 'data': {'rule': {}}}}
            devices = [{'Active': True, 'PhysAddress': MAC, 'Name': 'NAS'}]
            rules = {}
            pool = {'status': {'default': {'MinAddress': '192.168.1.10', 'MaxAddress': '192.168.1.150'}}}
            schedule_status = True
            forbidden = False
            signatures = AdminRouter.signatures.copy()

        self.router = Simulation

    def session(self, **options):
        return self.connect('test', self.router, LIVEBOX_ADMIN='1', XDG_STATE_HOME=self.directory, **options)

    async def prepare(self, client, action, **params):
        response = await client.call_tool('livebox_admin_' + action, params)
        self.assertFalse(response.isError, response.content)
        return response.structuredContent['request_id']

    async def execute(self, client, token):
        return await client.call_tool('livebox_admin_execute', {'request_id': token})

    def approve(self, token):
        output = Terminal()
        self.assertEqual(admin.confirm([token], Terminal('oui\n'), output), 0, output.getvalue())
        self.assertIn('127.0.0.1', output.getvalue())

    async def test_interactive_confirmation_and_replay(self):
        prompts = []

        async def respond(ctx, params):
            prompts.append(params.message)
            return ElicitResult(action='accept', content={'confirmer': True})

        async with self.session(LIVEBOX_CONFIRMATION='interactive', elicitation_callback=respond) as client:
            token = await self.prepare(client, 'dhcp_reserve', mac=MAC, ip=IP)
            self.assertFalse(admin.state_dir().exists())
            self.assertFalse((await self.execute(client, token)).isError)
            self.assertTrue((await self.execute(client, token)).isError)
            self.assertEqual(len(prompts), 1)
            for value in (MAC, IP, '127.0.0.1'):
                self.assertIn(value, prompts[0])
            self.assertEqual(self.router.writes, [(POOL, 'addStaticLease', {'MACAddress': MAC, 'IPAddress': IP})])

    async def test_interactive_refusal_and_critical_confirmation(self):
        async def respond(ctx, params):
            self.assertIn('CONFIRMER', params.message)
            return answer

        async with self.session(LIVEBOX_CONFIRMATION='interactive', elicitation_callback=respond) as client:
            for answer in (ElicitResult(action='cancel'), ElicitResult(action='decline'),
                           ElicitResult(action='accept', content={'confirmer': False, 'confirmation': 'CONFIRMER'}),
                           ElicitResult(action='accept', content={'confirmer': True, 'confirmation': 'non'})):
                token = await self.prepare(client, 'reboot')
                self.assertTrue((await self.execute(client, token)).isError)
                self.assertTrue((await self.execute(client, token)).isError)
            self.assertEqual(self.router.writes, [])
            answer = ElicitResult(action='accept', content={'confirmer': True, 'confirmation': 'CONFIRMER'})
            token = await self.prepare(client, 'reboot')
            self.assertFalse((await self.execute(client, token)).isError)
            self.assertEqual(self.router.writes, [('NMC', 'reboot', {'reason': 'GUI_Reboot'})])

    async def test_interactive_fallback_requires_terminal(self):
        async with self.session(LIVEBOX_CONFIRMATION='interactive') as client:
            token = await self.prepare(client, 'dhcp_release', mac=MAC)
            self.assertTrue((await self.execute(client, token)).isError)
            self.assertEqual(self.router.writes, [])
            self.approve(token)
            self.assertFalse((await self.execute(client, token)).isError)

    async def test_chat_decision(self):
        async with self.session(LIVEBOX_CONFIRMATION='chat') as client:
            for decision in (False, True):
                token = await self.prepare(client, 'dhcp_release', mac=MAC)
                self.assertTrue((await self.execute(client, token)).isError)
                args = {'request_id': token, 'confirmed': decision}
                result = await client.call_tool('livebox_admin_execute', args)
                self.assertEqual(result.isError, not decision)
                self.assertTrue((await client.call_tool('livebox_admin_execute', args)).isError)
            self.assertEqual(self.router.writes, [(POOL, 'deleteStaticLease', {'MACAddress': MAC})])

    async def test_all_in_still_requires_valid_one_time_request(self):
        async with self.session(LIVEBOX_CONFIRMATION='all-in') as client:
            token = await self.prepare(client, 'guest_wifi', enabled=False)
            self.assertEqual(self.router.writes, [])
            self.assertFalse((await self.execute(client, token)).isError)
            self.assertTrue((await self.execute(client, token)).isError)
            self.assertEqual(len(self.router.writes), 1)
            self.router.signatures.clear()
            token = await self.prepare(client, 'reboot')
            self.assertTrue((await self.execute(client, token)).isError)
            self.assertEqual(len(self.router.writes), 1)

    async def test_inventory_preserves_unknown_and_disabled_guest(self):
        async with self.session() as client:
            for payload, expected in [({}, None), ({'Enable': 'false'}, False)]:
                self.router.guest = payload
                result = await client.call_tool('livebox_admin_inventory')
                self.assertIs(result.structuredContent['guest_wifi'], expected)
            self.assertEqual(self.router.writes, [])

    async def test_actions_and_inventory(self):
        async with self.session() as client:
            result = await client.call_tool('livebox_admin_inventory')
            self.assertEqual(result.structuredContent, {
                'guest_wifi': True, 'reservations': [{'mac': MAC, 'ip': IP}],
                'dhcp_pool': {'start': '192.168.1.10', 'end': '192.168.1.150'},
                'devices': [{'mac': MAC, 'name': 'NAS', 'active': True, 'internet_blocked': False,
                             'ip': None, 'interface': None, 'type': None}]})
            cases = [
                ('guest_wifi', {'enabled': False}, ('NMC.Guest', 'set', {'Enable': False})),
                ('guest_wifi', {'enabled': True}, ('NMC.Guest', 'set', {'Enable': True})),
                ('wps', {'enabled': False}, ('NMC.Wifi', 'setWPSEnable', {'enable': False})),
                ('dhcp_reserve', {'mac': MAC, 'ip': IP}, (POOL, 'addStaticLease', {'MACAddress': MAC, 'IPAddress': IP})),
                ('dhcp_release', {'mac': MAC}, (POOL, 'deleteStaticLease', {'MACAddress': MAC})),
                ('rename_device', {'mac': MAC, 'name': 'NAS'}, (DEVICE, 'setName', {'name': 'NAS'})),
                ('parental_control', {'mac': MAC, 'blocked': True}, ('Scheduler', 'addSchedule', {
                    'type': 'ToD', 'info': {'ID': MAC, 'base': 'Weekly', 'def': 'Enable', 'schedule': [],
                                             'enable': True, 'override': 'Disable'}})),
                ('parental_control', {'mac': MAC, 'blocked': False}, ('Scheduler', 'overrideSchedule', {
                    'type': 'ToD', 'ID': MAC, 'override': 'Enable'})),
                ('parental_control', {'mac': MAC, 'blocked': True}, ('Scheduler', 'overrideSchedule', {
                    'type': 'ToD', 'ID': MAC, 'override': 'Disable'})),
                ('reboot', {}, ('NMC', 'reboot', {'reason': 'GUI_Reboot'})),
            ]
            for name, params, expected in cases:
                with self.subTest(name=name):
                    if params.get('blocked') is False:
                        self.router.schedules = {'scheduleInfo': [{'ID': MAC}]}
                    token = await self.prepare(client, name, **params)
                    self.approve(token)
                    result = await self.execute(client, token)
                    self.assertFalse(result.isError, result.content)
                    self.assertTrue((await self.execute(client, token)).isError)
                    self.assertEqual(self.router.writes, [expected])
                    self.router.writes.clear()

    async def apply(self, client, action, **params):
        token = await self.prepare(client, action, **params)
        result = await self.execute(client, token)
        self.assertTrue((await self.execute(client, token)).isError)
        return result

    async def test_inventory_device_details(self):
        self.router.devices = [{'Active': True, 'PhysAddress': MAC, 'Name': 'NAS', 'DeviceType': 'NAS',
                                'InterfaceName': 'eth1', 'IPv4Address': [{'Address': IP}]}]
        async with self.session() as client:
            device = (await client.call_tool('livebox_admin_inventory')).structuredContent['devices'][0]
            self.assertEqual((device['ip'], device['interface'], device['type']), (IP, 'eth1', 'NAS'))

    async def test_inventory_survives_unreadable_dhcp_pool(self):
        async with self.session() as client:
            for pool, start in (({'status': {'MinAddress': '192.168.1.10', 'MaxAddress': 'x'}}, '192.168.1.10'),
                                ({'status': {'default': {'MinAddress': 1}}}, None), ({'status': {'default': None}}, None),
                                ({'status': None}, None), ({'errors': [{'error': 13}]}, None), (500, None)):
                with self.subTest(pool=pool):
                    self.router.pool = pool
                    result = await client.call_tool('livebox_admin_inventory')
                    self.assertFalse(result.isError, result.content)
                    self.assertEqual(result.structuredContent['dhcp_pool'], {'start': start, 'end': None})
                    self.assertEqual(result.structuredContent['reservations'], [{'mac': MAC, 'ip': IP}])

    async def test_forwardings_list(self):
        self.router.rules = {
            'webui_NAS': RULE,
            'upnp_game': {'Origin': 'upnp', 'Protocol': '6,17', 'ExternalPort': '3000', 'ExternalPortEndRange': 3010,
                          'InternalPort': '3000-3010', 'DestinationIPAddress': IP, 'Enable': 'false'},
            'odd': {'Protocol': '47'},
        }
        async with self.session() as client:
            result = await client.call_tool('livebox_admin_forwardings')
            self.assertEqual(result.structuredContent, {'rules': [
                {'id': 'webui_NAS', 'origin': 'webui', 'description': 'NAS', 'protocol': 'tcp',
                 'external_port': '8443', 'internal_port': '443', 'ip': IP, 'enabled': True},
                {'id': 'upnp_game', 'origin': 'upnp', 'description': None, 'protocol': 'both',
                 'external_port': '3000-3010', 'internal_port': '3000-3010', 'ip': IP, 'enabled': False},
                {'id': 'odd', 'origin': None, 'description': None, 'protocol': None,
                 'external_port': None, 'internal_port': None, 'ip': None, 'enabled': None}]})
            self.router.rules = False
            self.assertTrue((await client.call_tool('livebox_admin_forwardings')).isError)
            self.assertEqual(self.router.writes, [])

    async def test_forward_add_and_delete_commit_once(self):
        # Same port on another protocol or on an operator interface is not a conflict.
        self.router.rules = {'webui_NAS': RULE, 'internal_sip': {
            **RULE, 'Id': 'internal_sip', 'SourceInterface': 'voip', 'ExternalPort': '5060'}}
        async with self.session() as client:
            token = await self.prepare(client, 'forward_add', name='Jeu vidéo', ip=IP, protocol='udp',
                                       internal_port='8440-8450', external_port='8440-8450')
            self.approve(token)
            result = await self.execute(client, token)
            self.assertFalse(result.isError, result.content)
            self.assertTrue((await self.execute(client, token)).isError)
            self.assertEqual(self.router.writes, [('Firewall', 'setPortForwarding', {
                'id': 'Jeu vidéo', 'origin': 'webui', 'sourceInterface': 'data', 'internalPort': '8440-8450',
                'externalPort': '8440-8450', 'destinationIPAddress': IP, 'sourcePrefix': '', 'protocol': '17',
                'enable': True, 'persistent': True, 'description': 'Jeu vidéo', 'destinationMACAddress': ''}),
                ('Firewall', 'commit', {})])
            self.router.writes.clear()
        async with self.session(LIVEBOX_CONFIRMATION='all-in') as client:
            result = await self.apply(client, 'forward_add', **{**ADD, 'external_port': 5060})
            self.assertFalse(result.isError, result.content)
            self.assertEqual(self.router.writes[0][2]['protocol'], '6/17')
            self.router.writes.clear()
            result = await self.apply(client, 'forward_delete', id='webui_NAS', origin='webui', ip=IP)
            self.assertFalse(result.isError, result.content)
            self.assertEqual(self.router.writes, [
                ('Firewall', 'deletePortForwarding', {
                    'id': 'webui_NAS', 'origin': 'webui', 'destinationIPAddress': IP}),
                ('Firewall', 'commit', {})])

    async def test_forward_never_replaces_or_guesses(self):
        async with self.session(LIVEBOX_CONFIRMATION='all-in') as client:
            for rule in ({'Id': 'webui_WEB'}, {'Id': 'Web'}, {'ExternalPort': '8080'},
                         {'ExternalPort': '8080', 'Enable': False}, {'ExternalPort': '8000-8100'},
                         {'ExternalPort': '8000', 'ExternalPortEndRange': 8100}, {'ExternalPort': '22,8080'},
                         {'ExternalPort': '', 'InternalPort': '8080'}, {'ExternalPort': 'x'},
                         {'ExternalPort': '8080', 'Protocol': '17', 'Origin': 'upnp'},
                         {'ExternalPort': '8080', 'Protocol': ''}):
                with self.subTest(rule=rule):
                    self.router.rules = {'rule': {**RULE, **rule}}
                    self.assertTrue((await self.apply(client, 'forward_add', **ADD)).isError)
            for rules in (False, None, [], {'rule': 'x'}):
                with self.subTest(rules=rules):
                    self.router.rules = rules
                    self.assertTrue((await self.apply(client, 'forward_add', **ADD)).isError)
            self.router.rules = {'webui_NAS': RULE}
            for change in ({'id': 'webui_other'}, {'origin': 'upnp'}, {'ip': '192.168.1.24'}):
                params = {'id': 'webui_NAS', 'origin': 'webui', 'ip': IP, **change}
                self.assertTrue((await self.apply(client, 'forward_delete', **params)).isError)
            self.assertEqual(self.router.writes, [])

    async def test_forward_validation(self):
        delete = {'id': 'webui_NAS', 'origin': 'webui', 'ip': IP}
        cases = [('forward_add', {**ADD, **change}) for change in (
            {'ip': '203.0.113.1'}, {'ip': '127.0.0.1'}, {'ip': 'nas.local'}, {'protocol': '6'}, {'protocol': 'TCP'},
            {'internal_port': 0}, {'internal_port': 65536}, {'internal_port': True}, {'internal_port': 80.0},
            {'external_port': ''}, {'external_port': '-1'}, {'external_port': '80,443'}, {'external_port': '90-80'},
            {'external_port': '8000-8010'}, {'name': ''}, {'name': '../x'}, {'name': 'a\nb'}, {'name': 'a\u202eb'},
            {'name': 'é' * 30})]
        cases += [('forward_delete', {**delete, **change}) for change in (
            {'id': ''}, {'id': ' '}, {'id': 'a\x1b[2J'}, {'origin': ''}, {'origin': 'internal'}, {'ip': ''})]
        cases.append(('wps', {'enabled': 'false'}))
        async with self.session() as client:
            for name, params in cases:
                with self.subTest(name=name, params=params):
                    self.assertTrue((await client.call_tool('livebox_admin_' + name, params)).isError)
            self.assertFalse(admin.state_dir().exists())

    async def test_forward_checks_both_signatures_before_writing(self):
        actions = self.router.signatures['Firewall']
        async with self.session(LIVEBOX_CONFIRMATION='all-in') as client:
            for functions in ([a for a in actions if a[0] != 'commit'],
                              [a for a in actions if a[0] != 'setPortForwarding'],
                              [('setPortForwarding', 'void', FORWARDING), ('commit', 'bool', {})]):
                self.router.signatures['Firewall'] = functions
                self.assertTrue((await self.apply(client, 'forward_add', **ADD)).isError)
            self.assertEqual(self.router.writes, [])

    async def test_forward_partial_result_is_not_success(self):
        self.router.rules = {'webui_NAS': RULE}
        delete = {'id': 'webui_NAS', 'origin': 'webui', 'ip': IP}
        async with self.session(LIVEBOX_CONFIRMATION='all-in') as client:
            for answer in ({'status': False}, {'status': None}, {'status': True, 'errors': [{'error': 13}]}, 403, 500):
                for name, params, method in (('forward_add', ADD, 'setPortForwarding'),
                                             ('forward_delete', delete, 'deletePortForwarding')):
                    with self.subTest(answer=answer, name=name):
                        self.router.answers = {**self.router.answers, 'commit': answer}
                        result = await self.apply(client, name, **params)
                        self.assertTrue(result.isError)
                        self.assertIn('Résultat partiel', result.content[0].text)
                        self.assertEqual([call[1] for call in self.router.writes], [method, 'commit'])
                        self.router.writes.clear()

    async def test_forward_refused_rule_is_not_committed(self):
        async with self.session(LIVEBOX_CONFIRMATION='all-in') as client:
            for answer in ({'status': ''}, {'status': None}, {'status': False},
                           {'status': 'webui_Web', 'errors': [{'error': 13}]}, 403):
                with self.subTest(answer=answer):
                    self.router.answers = {'setPortForwarding': answer}
                    result = await self.apply(client, 'forward_add', **ADD)
                    self.assertTrue(result.isError)
                    self.assertNotIn('Résultat partiel', result.content[0].text)
                    self.assertEqual([call[1] for call in self.router.writes], ['setPortForwarding'])
                    self.router.writes.clear()

    async def test_refusals_and_binding(self):
        async with self.session() as client:
            token = await self.prepare(client, 'reboot')
            self.assertNotEqual(admin.confirm([token], io.StringIO('oui'), Terminal()), 0)
            self.assertTrue((await self.execute(client, token)).isError)
            self.assertNotEqual(admin.confirm([token], Terminal('non'), Terminal()), 0)
            self.assertNotEqual(admin.confirm([token], Terminal('oui'), Terminal()), 0)
            self.assertTrue((await self.execute(client, token)).isError)
            token = await self.prepare(client, 'guest_wifi', enabled=True)
            path = admin.state_dir() / (token + '.json')
            record = json.loads(path.read_text())
            record['params']['enabled'] = False
            path.write_text(json.dumps(record))
            self.approve(token)
            self.assertTrue((await self.execute(client, token)).isError)
            for name, params in [('dhcp_reserve', {'mac': MAC, 'ip': '203.0.113.1'}),
                                 ('rename_device', {'mac': MAC, 'name': 'NAS\x1b[2J'}),
                                 ('guest_wifi', {'enabled': 1}),
                                 ('parental_control', {'mac': MAC, 'blocked': 'false'}),
                                 ('dhcp_release', {'mac': '../NMC'})]:
                self.assertTrue((await client.call_tool('livebox_admin_' + name, params)).isError)
            self.assertEqual(self.router.writes, [])

    async def test_incompatible_firmware_and_refusal(self):
        async with self.session() as client:
            self.router.signatures['NMC'] = [('reboot', 'void', {'reason': 'bool'})]
            self.router.schedules = {}
            for name, params in [('reboot', {}), ('parental_control', {'mac': MAC, 'blocked': True})]:
                token = await self.prepare(client, name, **params)
                self.approve(token)
                self.assertTrue((await self.execute(client, token)).isError)
            self.assertEqual(self.router.writes, [])
            self.router.answer = {'status': False}
            token = await self.prepare(client, 'rename_device', mac=MAC, name='NAS')
            self.approve(token)
            self.assertTrue((await self.execute(client, token)).isError)
            self.assertTrue((await self.execute(client, token)).isError)
            self.assertEqual(self.router.writes, [(DEVICE, 'setName', {'name': 'NAS'})])

    async def test_no_write_on_ambiguous_schedule_or_missing_unblock(self):
        async with self.session() as client:
            for status, entries, blocked in [(True, [], False), (False, [], True),
                                             (True, [{'ID': 'unknown'}], True),
                                             (True, [{'ID': MAC}, {'ID': MAC}], True)]:
                self.router.schedule_status = status
                self.router.schedules = {'scheduleInfo': entries}
                token = await self.prepare(client, 'parental_control', mac=MAC, blocked=blocked)
                self.approve(token)
                self.assertTrue((await self.execute(client, token)).isError)
            self.assertEqual(self.router.writes, [])

    async def test_write_refusals_never_report_success_or_retry(self):
        async with self.session() as client:
            for answer in [{'status': False, 'data': {'Enable': True}}, {'status': 0},
                           {'data': False}, {'error': 13}, {'errors': [{'error': 13}]}]:
                self.router.answer = answer
                token = await self.prepare(client, 'guest_wifi', enabled=True)
                self.approve(token)
                self.assertTrue((await self.execute(client, token)).isError)
                self.assertEqual(self.router.writes, [('NMC.Guest', 'set', {'Enable': True})])
                self.router.writes.clear()
            self.router.forbidden = True
            token = await self.prepare(client, 'dhcp_release', mac=MAC)
            self.approve(token)
            self.assertTrue((await self.execute(client, token)).isError)
            self.assertEqual(self.router.writes, [(POOL, 'deleteStaticLease', {'MACAddress': MAC})])

    def test_confirmation_expiring_at_prompt(self):
        pending = admin.Pending(admin.state_dir(), 'http://127.0.0.1/', lambda: 1000)
        request = pending.prepare('guest_wifi', {'enabled': False})
        times = iter((request.created, request.expires))
        self.assertNotEqual(admin.confirm([request.id], Terminal('oui'), Terminal(), times.__next__), 0)
        self.assertFalse((admin.state_dir() / (request.id + '.ok')).exists())

    def test_cancelled_and_conflicting_approvals(self):
        pending = admin.Pending(admin.state_dir(), 'http://127.0.0.1/')
        for cancellation in ('removed', 'conflict', 'invalid'):
            request = pending.prepare('rename', {'mac': MAC, 'name': 'NAS'})
            self.approve(request.id)
            path = admin.state_dir() / (request.id + '.json')
            if cancellation == 'removed':
                path.unlink()
            elif cancellation == 'conflict':
                path.with_suffix('.ok').write_text(json.dumps({'digest': request.digest, 'refused': True}))
            else:
                path.with_suffix('.ok').write_text('{')
            with self.assertRaises(ValueError):
                pending.take(request.id)
            with self.assertRaisesRegex(ValueError, 'inconnue'):
                pending.take(request.id)

    def test_expiry_and_restart(self):
        now = 1000
        pending = admin.Pending(admin.state_dir(), 'http://127.0.0.1/', lambda: now)
        token = pending.prepare('reboot', {}).id
        self.assertEqual(admin.confirm([token], Terminal('oui'), Terminal(), lambda: now), 0)
        with self.assertRaisesRegex(ValueError, 'inconnue'):
            admin.Pending(admin.state_dir(), 'http://127.0.0.1/', lambda: now).take(token)
        now += admin.TTL_SECONDS
        with self.assertRaisesRegex(ValueError, 'expirée'):
            pending.take(token)
