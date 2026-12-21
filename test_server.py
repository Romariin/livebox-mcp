from contextlib import asynccontextmanager
import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class Router(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        call = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        method = call['service'], call['method']
        if method == ('sysbus.DeviceInfo', 'get'):
            reply = {'status': {'BaseMAC': 'private', 'ProductClass': 'W7', 'SoftwareVersion': 'test'}}
        elif method == ('sah.Device.Information', 'createContext'):
            reply = {'data': {'contextID': 'session'}} if call['parameters']['password'] == 'test' else {'data': {}}
        elif self.headers.get('X-Context') != 'session':
            self.send_error(403)
            return
        elif method == ('NMC', 'getWANStatus'):
            reply = {'status': {'WanState': 'down', 'LinkState': 'up', 'IPAddress': 'private'}}
        elif method == ('Devices', 'get'):
            reply = {'status': [{'Active': True, 'PhysAddress': 'private', 'Name': 'NAS', 'InterfaceName': 'eth0'},
                                {'Active': False, 'PhysAddress': 'private', 'Name': 'offline'}]}
        elif method == ('NeMo.Intf.veip0', 'getMIBs'):
            reply = {'status': {'gpon': {'veip0': {'SignalRxPower': -18500}}}}
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps(reply).encode())


class StdioCase(unittest.IsolatedAsyncioTestCase):
    @asynccontextmanager
    async def connect(self, password, handler=Router, *, elicitation_callback=None, **env):
        router = HTTPServer(('127.0.0.1', 0), handler)
        threading.Thread(target=router.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(router.server_close)
        self.addCleanup(router.shutdown)
        params = StdioServerParameters(command=sys.executable, args=['-m', 'livebox_mcp'], env={
            'LIVEBOX_URL': f'http://127.0.0.1:{router.server_port}/', 'LIVEBOX_PASSWORD': password, **env})
        async with stdio_client(params) as streams, ClientSession(
                *streams, elicitation_callback=elicitation_callback) as client:
            await client.initialize()
            yield client


class Integration(StdioCase):
    async def test_read_only_by_default(self):
        async with self.connect('test') as client:
            tools = (await client.list_tools()).tools
            self.assertTrue(all(tool.annotations.readOnlyHint for tool in tools))
            self.assertFalse(any(tool.name.startswith('livebox_admin_') for tool in tools))

    async def test_partial_responses_and_privacy(self):
        expected_results = {
            'livebox_status': {'up': False, 'link_type': '', 'gpon_state': ''},
            'livebox_fiber': {'rx_dbm': -18.5, 'tx_dbm': None, 'temperature_c': None, 'max_mbps': None},
            'livebox_devices': {'devices': [{'name': 'NAS', 'interface': 'eth0'}]},
        }
        async with self.connect('test') as client:
            for name, expected in expected_results.items():
                result = await client.call_tool(name)
                self.assertEqual(result.structuredContent, expected, result.content)

    async def test_login_does_not_follow_redirects(self):
        class Redirect(Router):
            redirects = 0

            def do_POST(self):
                if self.path == '/elsewhere':
                    Redirect.redirects += 1
                    return super().do_POST()
                self.send_response(307)
                self.send_header('Location', '/elsewhere')
                self.end_headers()

        async with self.connect('test', Redirect) as client:
            response = await client.call_tool('livebox_status')
            self.assertTrue(response.isError)
            self.assertEqual(Redirect.redirects, 0)

    async def test_without_password(self):
        async with self.connect('') as client:
            identity = await client.call_tool('livebox_identify')
            self.assertEqual(identity.structuredContent, {'model': 'W7', 'firmware': 'test'})
            self.assertIn('LIVEBOX_PASSWORD', (await client.call_tool('livebox_status')).content[0].text)

    async def test_rejected_password(self):
        async with self.connect('never-echo-this') as client:
            result = await client.call_tool('livebox_status')
        self.assertTrue(result.isError)
        self.assertIn('refusée', result.content[0].text)
        self.assertNotIn('never-echo-this', str(result))
