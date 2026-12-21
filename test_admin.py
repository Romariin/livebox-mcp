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


class Terminal(io.StringIO):
    def isatty(self):
        return True


class AdminRouter(Router):
    signatures = {
        'NMC.Guest': [('set', 'void', {'Enable': 'bool'})],
        'NMC': [('reboot', 'void', {'reason': 'string'})],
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
            return self.reply({'status': [{'Active': True, 'PhysAddress': MAC, 'Name': 'NAS'}]})
        if pair == (POOL, 'getStaticLeases'):
            return self.reply({'status': [{'MACAddress': MAC, 'IPAddress': IP}]})
        self.writes.append((*pair, call['parameters']))
        if self.forbidden:
            return self.send_error(403)
        self.reply(self.answer)


class Administration(StdioCase):
    def setUp(self):
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, XDG_STATE_HOME=self.directory))

        class Simulation(AdminRouter):
            writes = []
            schedules = {'scheduleInfo': []}
            guest = {'Enable': True}
            answer = {'status': True}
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
                'devices': [{'mac': MAC, 'name': 'NAS', 'active': True, 'internet_blocked': False}]})
            cases = [
                ('guest_wifi', {'enabled': False}, ('NMC.Guest', 'set', {'Enable': False})),
                ('guest_wifi', {'enabled': True}, ('NMC.Guest', 'set', {'Enable': True})),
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
