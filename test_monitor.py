import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

import monitor as m
import integrate_ml4w as bar


class MonitorTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, {key: tmp.name for key in
                         ['HOME', 'XDG_CONFIG_HOME', 'XDG_RUNTIME_DIR', 'CODEX_HOME', 'CLAUDE_CONFIG_DIR']})
        env.start()
        self.addCleanup(env.stop)

    def enable(self, key, value=True):
        plan = m.preview(key, value)
        m.apply(key, value, plan['revision'])

    def event(self, event, sid='a', **fields):
        m.record('codex', dict(hook_event_name=event, session_id=sid, cwd='/private/work',
                               prompt='do not store', **fields))

    def test_lifecycle(self):
        self.enable('codex')
        self.event('UserPromptSubmit')
        self.event('PermissionRequest', 'b')
        self.event('PreToolUse')
        rows = m.snapshot()['sessions']
        self.assertEqual([r['state'] for r in rows], ['Needs approval', 'Working'])
        self.assertEqual(rows[0]['project'], 'work')
        self.assertNotIn('do not store', str(rows))
        self.event('PostToolUse', 'b')
        self.event('SessionEnd')
        self.event('Stop', 'b')
        self.assertEqual([r['state'] for r in m.snapshot()['sessions']], ['Completed'])
        with patch('monitor.time.time', return_value=rows[0]['updated']+605):
            self.assertFalse(m.snapshot()['sessions'])

    def test_merge_repair_remove(self):
        p = self.root/'hooks.json'
        other = {'hooks': {'Stop': [{'hooks': [{'type':'command','command':'echo ok'}]}]}}
        p.write_text(json.dumps(other))
        self.enable('codex')
        self.enable('codex')
        self.assertEqual(len(json.loads(p.read_text())['hooks']['Stop']), 2)
        self.enable('codex', False)
        self.assertEqual(json.loads(p.read_text()), other)

    def test_concurrent_edit(self):
        plan = m.preview('claude', True)
        (self.root/'settings.json').write_text('{"other": true}')
        with self.assertRaises(ValueError):
            m.apply('claude', True, plan['revision'])

    def test_status_passthrough(self):
        path = self.root/'settings.json'
        original = {'statusLine': {'type':'command','command':'cat','padding':2}}
        path.write_text(json.dumps(original))
        self.enable('claudeUsage')
        cmd = json.loads(path.read_text())['statusLine']['command']
        raw = b'{"rate_limits":{"five_hour":{"used_percentage":25,"resets_at":4102444800}}}'
        self.assertEqual(subprocess.check_output(cmd, shell=True, input=raw), raw)
        self.assertEqual(m.snapshot()['usage'][0]['windows'][0]['remaining'], 75)
        self.enable('claudeUsage', False)
        self.assertEqual(json.loads(path.read_text()), original)

    def test_usage(self):
        self.assertEqual(m.snapshot()['usage'], [])
        data = {'primary': {'usedPercent': 80, 'windowDurationMins': 300, 'resetsAt': 4102444800}}
        with patch('monitor.codex_limits', return_value=data) as query:
            m.refresh()
            query.assert_not_called()
            self.enable('codexUsage')
            m.refresh()
            m.refresh()
            query.assert_called_once()
            self.assertEqual(m.snapshot()['usage'][0]['windows'][0]['remaining'], 20)
            query.side_effect = TimeoutError
            m.refresh(True)
            self.assertTrue(m.snapshot()['usage'][0]['stale'])

    def test_hook_subprocess(self):
        self.enable('codex')
        hooks = json.loads((self.root/'hooks.json').read_text())['hooks']
        command = hooks['PermissionRequest'][0]['hooks'][0]['command']
        raw = json.dumps(dict(session_id='123', hook_event_name='PermissionRequest',
                              tool_input={'command': 'private text'}, cwd='/home/private/demo'))
        self.assertEqual(subprocess.check_output(command, shell=True, input=raw, text=True), '')
        row = m.snapshot()['sessions'][0]
        self.assertEqual(row['state'], 'Needs approval')
        self.assertNotIn('private', str(row))
        self.assertEqual(subprocess.check_output(command, shell=True, input=b'bad json'), b'')

    def test_expired_limits_and_malformed_fields(self):
        self.enable('claudeUsage')
        limits = dict(five_hour=dict(used_percentage=50, resets_at=100),
                      seven_day=dict(used_percentage='missing'))
        with patch('builtins.print'):
            m.status(json.dumps(dict(rate_limits=limits)).encode())
        self.assertFalse(m.snapshot()['usage'][0]['windows'])

    def test_input_and_failure(self):
        self.enable('claude')
        def send(event, **fields):
            m.record('claude', dict(session_id='a', hook_event_name=event, **fields))
            return m.snapshot()['sessions'][0]['state']
        self.assertEqual(send('Notification', notification_type='agent_needs_input'), 'Needs input')
        self.assertEqual(send('Notification', notification_type='elicitation_response'), 'Working')
        self.assertEqual(send('StopFailure'), 'Error')
        self.assertEqual(send('Notification', notification_type='idle_prompt'), 'Error')

    def test_privacy_and_stale(self):
        self.enable('codex')
        with patch('monitor.owner', return_value=[os.getpid(), m.process(os.getpid())[1]]):
            self.event('UserPromptSubmit')
        self.enable('projects', False)
        row = m.snapshot()['sessions'][0]
        self.assertFalse(row['project'])
        with patch('monitor.time.time', return_value=row['updated']+3601):
            self.assertEqual(m.snapshot()['sessions'][0]['state'], 'Unknown')
        with patch('monitor.ancestors', return_value=[]):
            self.assertFalse(m.snapshot()['sessions'])
        self.enable('codex', False)
        self.event('PermissionRequest')
        self.assertFalse(m.snapshot()['sessions'])

    def test_adjusted_status_line(self):
        path = self.root/'settings.json'
        self.enable('claudeUsage')
        new = {'statusLine': {'type':'command','command':'echo replacement'}}
        path.write_text(json.dumps(new))
        with patch('monitor.shutil.which', return_value='/bin/claude'):
            self.assertIn('repair', m.snapshot()['health']['claudeUsage'])
        self.enable('claudeUsage', False)
        self.assertEqual(json.loads(path.read_text()), new)

    def test_app_server_protocol(self):
        exe = self.root/'codex'
        exe.write_text("""#!/usr/bin/python3
import sys, json
for method in ['initialize', 'initialized', 'account/rateLimits/read']:
    msg = json.loads(sys.stdin.readline())
    assert msg['method'] == method
    if 'id' in msg:
        print(json.dumps(dict(id=msg['id'], result=dict(rateLimits={'primary':{'usedPercent':12}}))), flush=True)
""")
        exe.chmod(0o700)
        with patch.dict(os.environ, PATH=str(self.root)):
            self.assertEqual(m.codex_limits()['primary']['usedPercent'], 12)

    def test_details(self):
        self.enable('claude')
        def send(event, **fields):
            m.record('claude', dict(session_id='a', hook_event_name=event, cwd='/w/demo', **fields))
            return m.snapshot()['sessions'][0]
        with patch('monitor.time.time', return_value=1000):
            send('UserPromptSubmit', prompt='secret')
        with patch('monitor.time.time', return_value=1010):
            row = send('PreToolUse', tool_name='Bash', tool_input={'command': 'secret'})
        self.assertEqual((row['state'], row['detail'], row['since']), ('Working', 'Running a command', 1000))
        with patch('monitor.time.time', return_value=1020):
            row = send('PermissionRequest', tool_name='mcp__github__create_issue')
        self.assertEqual((row['state'], row['detail'], row['since']), ('Needs approval', 'Use github', 1020))
        row = send('Notification', notification_type='permission_prompt', message='private')
        self.assertEqual((row['detail'], row['since']), ('Use github', 1020))
        send('PostToolUse', tool_name='mcp__github__create_issue')
        send('PostToolUse', tool_name='Read')
        with patch('monitor.time.time', return_value=1300):
            row = send('Stop')
        self.assertEqual((row['state'], row['tools'], row['started'], row['since']), ('Completed', 2, 1000, 1300))
        self.assertNotIn('secret', str(row))
        self.assertEqual(send('StopFailure', error='rate_limit')['detail'], 'Rate limited')
        self.assertEqual(m.failure('ContextOverflowError'), 'Context full')
        self.assertEqual(m.failure('something_new'), 'Something new')
        self.assertEqual(m.failure('not an id; rm -rf'), 'Turn failed')

    def test_antigravity(self):
        path = self.root/'.gemini/config/hooks.json'
        path.parent.mkdir(parents=True)
        other = {'safety': {'PreToolUse': [{'matcher': 'run_command', 'hooks': [{'command': 'x'}]}]}}
        path.write_text(json.dumps(other))
        self.enable('antigravity')
        data = json.loads(path.read_text())
        self.assertEqual(data['safety'], other['safety'])
        entry = data[m.AGY_NAME]
        command = entry['Stop'][0]['command']
        self.assertEqual(entry['PreToolUse'][0]['matcher'], '*')
        def send(event, **fields):
            raw = json.dumps(dict(conversationId='c1', rootConversationId='c1', hookEventName=event,
                                  cwd='/w/agy', lastUserInput='private', modelName='gemini-x', **fields))
            self.assertEqual(subprocess.check_output(command, shell=True, input=raw, text=True), '{}\n')
            rows = m.snapshot()['sessions']
            return rows[0] if rows else None
        self.assertEqual(send('SessionStart')['state'], 'Idle')
        row = send('PreInvocation', invocationNum=0)
        self.assertEqual((row['state'], row['project'], row['model']), ('Working', 'agy', 'gemini-x'))
        self.assertEqual(send('PreToolUse', toolCall=dict(name='ask_question', args={'q': 'private'}))['state'],
                         'Needs input')
        send('PostToolUse', toolCall=dict(name='ask_question'), result='private')
        row = send('PreToolUse', toolCall=dict(name='run_command', args={}))
        self.assertEqual((row['detail'], row['hint']), ('Running a command', ''))
        with patch('monitor.time.time', return_value=row['updated'] + 30):
            self.assertEqual(m.snapshot()['sessions'][0]['hint'], 'May need approval')
        send('PostToolUse', toolCall=dict(name='run_command'))
        self.assertEqual(send('Stop', terminationReason='NO_TOOL_CALL', fullyIdle=True)['state'], 'Completed')
        self.assertNotIn('private', str(m.snapshot()))
        # A subagent's conversation does not get its own row.
        m.record('antigravity', dict(conversationId='c2', rootConversationId='c1', hookEventName='SessionStart'))
        self.assertEqual(len(m.snapshot()['sessions']), 1)
        with patch('monitor.shutil.which', return_value='/bin/agy'):
            self.assertTrue(m.snapshot()['health']['antigravity'].startswith('Configured'))
        self.enable('antigravity', False)
        self.assertEqual(json.loads(path.read_text()), other)
        self.assertFalse(m.snapshot()['sessions'])

    def test_opencode_plugin_file(self):
        path = m.source('opencode')
        self.enable('opencode')
        self.assertEqual(path.read_text(), m.plugin())
        self.assertIn(str(m.SCRIPT), path.read_text())
        self.enable('opencode', False)
        self.assertFalse(path.exists())
        path.write_text('// someone else\n')
        with self.assertRaises(ValueError):
            m.preview('opencode', True)
        self.assertEqual(path.read_text(), '// someone else\n')

    def test_opencode_events(self):
        self.enable('opencode')
        def send(kind, **fields):
            m.record('opencode', dict(session_id='s', kind=kind, cwd='/w/oc', **fields))
            return m.snapshot()['sessions'][0]
        self.assertEqual(send('think')['state'], 'Working')
        self.assertEqual(send('approval', tool='external_directory')['detail'], 'Work outside the project')
        self.assertEqual(send('answered')['state'], 'Working')
        self.assertEqual(send('retry', attempt=2)['detail'], 'Retrying · attempt 2')
        self.assertEqual(send('done')['state'], 'Completed')
        self.assertEqual(send('done')['state'], 'Completed')
        self.assertEqual(send('interrupted')['detail'], 'Interrupted')
        m.record('opencode', dict(session_id='s', kind='rm -rf'))
        m.record('opencode', dict(session_id='s', kind='end'))
        self.assertFalse(m.snapshot()['sessions'])

    @unittest.skipUnless(subprocess.run(['sh', '-c', 'command -v node'], capture_output=True).returncode == 0,
                         'node is not installed')
    def test_opencode_plugin_runs(self):
        """Run the generated plugin under node with a fake OpenCode event stream."""
        self.enable('opencode')
        module = self.root/'plugin.mjs'
        module.write_text(m.source('opencode').read_text())
        events = [
            {'type': 'session.created', 'properties': {'info': {'id': 'child', 'parentID': 'main'}}},
            {'type': 'session.status', 'properties': {'sessionID': 'main', 'status': {'type': 'busy'}}},
            {'type': 'session.status', 'properties': {'sessionID': 'child', 'status': {'type': 'busy'}}},
            {'type': 'message.part.updated', 'properties': {'part': {
                'type': 'tool', 'callID': 'c1', 'sessionID': 'main', 'tool': 'bash',
                'state': {'status': 'running', 'input': {'command': 'private'}}}}},
            {'type': 'permission.asked', 'properties': {'id': 'p', 'sessionID': 'child',
                                                        'permission': 'edit', 'patterns': ['private']}},
        ]
        runner = self.root/'run.mjs'
        runner.write_text('''
import plugin from %s
const events = %s
const ctx = {location: {directory: "/w/oc-project"}, event: {async *subscribe() { for (const e of events) yield e }}}
plugin.setup(ctx)
setInterval(() => {}, 1000)
''' % (json.dumps(str(module)), json.dumps(events)))
        # Rows belong to the process that sent them (here node), so keep it running.
        with subprocess.Popen(['node', str(runner)]) as host:
            self.addCleanup(host.kill)
            for _ in range(100):
                rows = m.snapshot()['sessions']
                if rows and rows[0]['state'] == 'Needs approval':
                    break
                time.sleep(0.1)
            host.kill()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]['app'], rows[0]['project'], rows[0]['state'], rows[0]['detail']),
                         ('opencode', 'oc-project', 'Needs approval', 'Edit files'))
        self.assertNotIn('private', str(rows))

    def test_bar_upgrade(self):
        old = bar.BLOCK.replace('SCRIPT_PATH', json.dumps(str(bar.HERE/'inference.py')))
        old = '\n'.join(line for line in old.splitlines() if 'monitor:' not in line)
        new = bar.patch_bar(old)
        self.assertIn('monitor: aiCard.monitor', new)
        self.assertEqual(new, bar.patch_bar(new))
