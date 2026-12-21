import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import client_routes
import companion
import hermes_observer
import network_api
import remote


class NetworkTests(unittest.TestCase):
    def test_urls(self):
        for url in ('http://dev.local', 'https://user:pass@dev', 'file:///etc', 'https://dev/?key=test',
                    'https://dev/path#fragment', 'https://dev/../admin', 'https://dev/\n'):
            with self.subTest(url=url):
                if url.endswith('\n'):
                    self.assertEqual(network_api.address(url), 'https://dev')
                else:
                    with self.assertRaises(ValueError):
                        network_api.address(url)
        self.assertEqual(network_api.address('http://127.0.0.1:9120/'), 'http://127.0.0.1:9120')

    @patch('network_api.http.client.HTTPSConnection')
    def test_no_redirect_or_error_body(self, connection):
        response = connection.return_value.getresponse.return_value
        response.status = 302
        with self.assertRaisesRegex(ValueError, 'HTTP 302'):
            network_api.request('https://hermes.example', '/health', 'token')
        response.read.assert_not_called()
        connection.return_value.request.assert_called_once()
        connection.return_value.close.assert_called_once()

    def test_credentials_and_immutable_origin(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(remote,'REGISTRY',Path(tmp)/'servers.json'), \
                patch.object(remote,'secret') as tool:
            row = dict(id='dev',kind='companion',name='Agent Dev',url='https://dev.example')
            remote.save(row, 'test-secret')
            tool.assert_called_once_with('dev','store','test-secret')
            self.assertNotIn('test-secret',remote.REGISTRY.read_text())
            self.assertFalse(remote.servers()['dev']['manage'])
            with self.assertRaises(ValueError):
                remote.save(dict(row,url='https://other.example'))
            remote.remove('dev')
            self.assertEqual(remote.servers(),{})

    def test_hermes_metadata(self):
        payloads = {'/health':{'status':'ok'}, '/health/detailed':{'status':'degraded'},
                    '/v1/capabilities':{'features':{'session_list':True}},
                    '/api/jobs':{'jobs':[dict(id='morning',prompt='private',last_status='failed')]},
                    '/api/sessions?limit=20':{'data':[dict(source='cli',status='working',title='private',
                                            updated_at=int(time.time()),input_tokens=23),
                                            dict(source='old',status='awaiting_approval',updated_at=1)]}}
        info = remote.hermes(payloads.__getitem__)
        self.assertEqual(info['state'], 'Degraded')
        self.assertEqual(info['jobs'][0]['state'], 'failed')
        self.assertEqual(len(info['sessions']),1)
        self.assertNotIn('private',json.dumps(info))
        self.assertEqual(info['recent'][0]['input'],23)

    @patch('remote.request')
    def test_router_actions_and_generic_read_only(self, get):
        row = dict(id='gpu',kind='router',url='https://gpu',manage=False)
        get.return_value = {'data':[dict(id='models/Q', status={'value':'unloaded','args':['private']})]}
        self.assertNotIn('private',str(remote.contact(row,'snapshot',{})))
        with self.assertRaises(ValueError):
            remote.contact(row,'load',{'model':'models/Q'})
        row['manage'] = True
        with self.assertRaises(ValueError):
            remote.contact(row,'unload',{'model':'models/Q'})
        with self.assertRaises(ValueError):
            remote.contact(dict(row,kind='inference'),'load',{'model':'models/Q'})
        get.side_effect = [get.return_value, {'success':True}]
        remote.contact(row,'load',{'model':'models/Q'})
        self.assertEqual(get.call_args.args[1:4],('/models/load','',{'model':'models/Q'}))

    @patch('remote.request', return_value={'version':99})
    def test_version(self, get):
        with self.assertRaisesRegex(ValueError, 'Incompatible'):
            remote.contact(dict(url='https://dev',kind='companion'),'snapshot',{})

    def test_permissions(self):
        for op,method in [('services/api/actions','POST'),('services/api/logs','GET'),
                          ('clients/dev/preview','POST'),('clients/dev/apply','POST'),('clients/dev/test','POST')]:
            with self.assertRaises(PermissionError):
                companion.dispatch({}, {'read'},method,'/v1/'+op,{})
        with self.assertRaises(PermissionError):
            companion.dispatch({}, {'read','manage'},'GET','/v1/services/api/actions',{})
        with self.assertRaises(KeyError):
            companion.dispatch({'services':{}},{'read','manage'},'POST','/v1/services/other/actions',{})

    @patch('inference.control')
    @patch('inference.status',return_value=dict(owned=True,state='Listening'))
    def test_managed_switch(self, status, control):
        policy = {'services':{'engine':dict(backend='llama',models={'q':'/srv/q.gguf'})}}
        args = (policy,{'read','manage'},'POST','/v1/services/engine/actions')
        with self.assertRaises(KeyError):
            companion.dispatch(*args,dict(action='switch',model='/srv/other.gguf'))
        control.assert_not_called()
        companion.dispatch(*args,dict(action='switch',model='q'))
        control.assert_called_once_with('llama','restart',{'model':'/srv/q.gguf'})

    @patch('companion.subprocess.check_output', return_value='true')
    @patch('companion.subprocess.run')
    def test_s6_and_log_filter(self, run, output):
        with tempfile.TemporaryDirectory() as tmp:
            logfile = Path(tmp)/'gateway.log'
            logfile.write_text('gateway ready\nAuthorization: Bearer private\n')
            policy = {'services':{'gateway':dict(s6=tmp, logs=True, log_file=str(logfile))}}
            companion.service_action(policy, 'gateway', 'actions', dict(action='restart'))
            self.assertEqual(run.call_args.args[0], ['s6-svc', '-r', tmp])
            logs = companion.service_action(policy, 'gateway', 'logs', {})['logs']
            self.assertIn('gateway ready', logs)
            self.assertNotIn('private', logs)

    def test_observer(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,INFERENCE_OBSERVER=tmp+'/observer.db'):
            hooks = {}
            class Context:
                def register_hook(self,name,handler):
                    hooks[name] = handler
            hermes_observer.register(Context())
            fields = dict(model='q',session_id='secret-session',user_message='private prompt',
                          usage=dict(prompt_tokens=34,completion_tokens=12))
            hooks['pre_api_request'](**fields)
            hooks['post_api_request'](**fields)
            path = Path(tmp)/'observer.db'
            totals, sessions = hermes_observer.activity(path)
            self.assertEqual(totals[0]['input'],34)
            self.assertEqual(sessions[0]['state'],'Working')
            self.assertNotIn(b'private prompt',path.read_bytes())
            self.assertNotIn(b'secret-session',path.read_bytes())


class RouteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'opencode.json'
        self.path.write_text('{"model":"other/model","mcp":{"docs":{}}}')
        self.client = dict(kind='opencode',path=str(self.path))
        self.policy = dict(clients={'dev':self.client},providers={
            'gpu':dict(url='https://internal.example/v1',key_env='LLM_KEY')})
        self.body = dict(provider='gpu',model='Q',url='https://ignored.example')
        env = patch.dict(os.environ,LLM_KEY='secret-value')
        env.start()
        self.addCleanup(env.stop)
        fixture = patch.object(client_routes,'request', return_value={'data':[{'id':'Q','context_length':8192}]})
        self.get = fixture.start()
        self.addCleanup(fixture.stop)

    def call(self, op, **extra):
        return companion.dispatch(self.policy, {'read','configure'}, 'POST', '/v1/clients/dev/'+op, self.body | extra)

    def test_apply_restore_and_auth(self):
        old = self.path.read_text()
        preview = self.call('preview')
        self.assertEqual(self.path.read_text(),old)
        self.assertNotIn('secret-value',str(preview))
        self.assertEqual(self.get.call_args.args,('https://internal.example/v1','/models','secret-value'))
        self.call('apply',revision=preview['revision'])
        cfg = json.loads(self.path.read_text())
        self.assertEqual(cfg['model'],'panel-gpu/Q')
        self.assertIn('docs',cfg['mcp'])
        self.assertEqual(cfg['providers']['panel-gpu']['settings']['apiKey'],'{env:LLM_KEY}')
        self.assertNotIn('secret-value',self.path.read_text())
        revision = client_routes.clients(self.policy)[0]['rollback']
        self.call('rollback',revision=revision)
        self.assertEqual(self.path.read_text(),old)

    def test_no_rollback_over_newer_edit(self):
        self.call('apply', revision=self.call('preview')['revision'])
        revision = client_routes.clients(self.policy)[0]['rollback']
        self.path.write_text('{"model":"newer"}')
        self.assertFalse(client_routes.clients(self.policy)[0]['rollback'])
        with self.assertRaisesRegex(ValueError, 'changed'):
            self.call('rollback', revision=revision)
        self.assertEqual(self.path.read_text(), '{"model":"newer"}')

    def test_duplicate_client_ids_in_separate_environments(self):
        second = dict(self.policy, clients={'dev':dict(kind='opencode',path=str(self.path.parent/'second.json'))})
        self.call('apply', revision=self.call('preview')['revision'])
        self.assertEqual(client_routes.clients(second)[0]['model'], '')
        self.assertEqual(client_routes.clients(self.policy)[0]['model'], 'panel-gpu/Q')

    def test_external_change(self):
        preview = self.call('preview')
        self.path.write_text('{"model":"modified"}')
        with self.assertRaisesRegex(ValueError,'changed'):
            self.call('apply',revision=preview['revision'])
        self.assertEqual(self.path.read_text(),'{"model":"modified"}')

    def test_unreachable_client(self):
        self.get.side_effect=ValueError('Offline')
        with self.assertRaisesRegex(ValueError,'Offline'):
            self.call('preview')
        self.assertIn('other/model', self.path.read_text())

    def test_restricted_provider(self):
        self.client['providers']=[]
        with self.assertRaises(ValueError):
            self.call('test')
        self.get.assert_not_called()

    def test_explicit_completion_only(self):
        self.call('test')
        self.assertEqual(self.get.call_count,1)
        self.get.side_effect = [self.get.return_value,{'choices':[{'text':'hello'}]}]
        self.call('test',inference=True)
        self.assertEqual(self.get.call_args.args[1],'/chat/completions')

    def test_hermes_profile(self):
        import yaml
        self.policy['clients']['dev'] = dict(kind='hermes',home=str(self.path.parent))
        path = self.path.parent/'config.yaml'
        old = 'model:\n  provider: old\n  default: old-model\nproviders:\n  old: {}\nauxiliary:\n  vision: {}\n'
        path.write_text(old)
        self.call('apply',revision=self.call('preview')['revision'])
        cfg = yaml.safe_load(path.read_text())
        self.assertEqual(cfg['model']['provider'],'custom:panel-gpu')
        self.assertIn('old',cfg['providers'])
        self.assertIn('vision',cfg['auxiliary'])
        self.assertNotIn('secret-value',path.read_text())
        self.call('rollback',revision=client_routes.clients(self.policy)[0]['rollback'])
        self.assertEqual(path.read_text(),old)
