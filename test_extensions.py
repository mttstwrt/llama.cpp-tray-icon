import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import extensions as ext


def skill(folder, name, description='Does a thing.', body=''):
    folder.mkdir(parents=True)
    (folder/'SKILL.md').write_text(f'---\nname: {name}\ndescription: >\n  {description}\n  More.\n---\n{body}')


class InventoryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        env = patch.dict(os.environ, {'HOME': tmp.name, 'XDG_CONFIG_HOME': str(self.home/'.config')})
        env.start()
        self.addCleanup(env.stop)
        for key in ('CLAUDE_CONFIG_DIR', 'CODEX_HOME', 'OPENCODE_CONFIG_DIR'):
            os.environ.pop(key, None)
        which = patch('extensions.shutil.which', side_effect=lambda name: None if name == 'claude-desktop' else '/bin/' + name)
        which.start()
        self.addCleanup(which.stop)

    def write(self, relative, text):
        path = self.home/relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def test_mcp_matrix_without_secrets(self):
        self.write('.claude.json', json.dumps({'mcpServers': {
            'github': {'command': 'npx', 'args': ['-y', '@modelcontextprotocol/server-github'],
                       'env': {'GITHUB_TOKEN': 'ghp_SECRET'}},
            'tokenarg': {'command': 'tool', 'args': ['ABCDEFGHIJKLMNOPQRSTUVWX123']}}}))
        self.write('.codex/config.toml', '[mcp_servers.github]\ncommand = "npx"\n'
                   'args = ["-y", "@modelcontextprotocol/server-github", "--key", "SECRET2"]\n'
                   '[mcp_servers.docs]\nurl = "https://docs.example.com/mcp?token=SECRET3"\nenabled = false\n')
        self.write('.config/opencode/opencode.json', json.dumps({'mcp': {'servers': {
            'github': {'type': 'local', 'command': ['npx', '-y', '@modelcontextprotocol/server-github']}}}}))
        self.write('.gemini/config/mcp_config.json', '')
        plugin = self.home/'plugins/ctx7'
        self.write('plugins/ctx7/.mcp.json', json.dumps({'mcpServers': {'context7': {'type': 'http', 'url': 'https://mcp.context7.com/mcp'}}}))
        self.write('.claude/settings.json', json.dumps({'enabledPlugins': {'context7@official': True, 'off@official': False}}))
        self.write('.claude/plugins/installed_plugins.json', json.dumps({'plugins': {
            'context7@official': [{'installPath': str(plugin)}], 'off@official': [{'installPath': '/nowhere'}]}}))
        data = ext.inventory()
        text = json.dumps(data)
        for secret in ('SECRET', 'ghp_', 'ABCDEFGHIJ', 'token=', 'digest'):
            self.assertNotIn(secret, text)
        rows = {r['name']: r for r in data['mcp']}
        github = rows['github']
        self.assertEqual(set(github['apps']), {'claude-code', 'codex', 'opencode'})
        self.assertEqual(github['apps']['claude-code']['target'], 'npx @modelcontextprotocol/server-github')
        # Claude Code and OpenCode run the same command; Codex adds arguments.
        self.assertEqual(github['variants'], 2)
        self.assertEqual([github['apps'][k]['variant'] for k in ('claude-code', 'codex', 'opencode')], [1, 2, 1])
        self.assertEqual(rows['tokenarg']['apps']['claude-code']['target'], 'tool')
        docs = rows['docs']['apps']['codex']
        self.assertEqual((docs['transport'], docs['target'], docs['enabled']), ('http', 'docs.example.com', False))
        self.assertEqual(rows['context7']['apps']['claude-code']['origin'], 'Plugin context7')
        self.assertEqual([a['id'] for a in data['apps']], ['claude-code', 'codex', 'opencode', 'antigravity'])

    def test_skills_follow_each_apps_folders(self):
        skill(self.home/'.agents/skills/review', 'review')
        os.makedirs(self.home/'.claude/skills')
        (self.home/'.claude/skills/review').symlink_to(self.home/'.agents/skills/review')
        skill(self.home/'.gemini/config/skills/review', 'review', body='older copy')
        skill(self.home/'.config/opencode/skills/notes', 'notes', 'Takes notes.')
        skill(self.home/'.agents/skills/.system', 'hidden')
        data = ext.inventory()
        rows = {r['name']: r for r in data['skills']}
        self.assertNotIn('hidden', rows)
        review = rows['review']
        self.assertEqual(review['description'], 'Does a thing. More.')
        self.assertEqual(set(review['apps']), {'claude-code', 'codex', 'opencode', 'antigravity'})
        self.assertTrue(review['apps']['claude-code']['linked'])
        # OpenCode reads ~/.claude/skills before ~/.agents/skills.
        self.assertEqual(review['apps']['opencode']['root'], '~/.claude/skills')
        self.assertEqual(review['variants'], 2)
        self.assertEqual(review['apps']['antigravity']['variant'], 2)
        self.assertEqual(set(rows['notes']['apps']), {'opencode'})

    def test_unreadable_configuration(self):
        self.write('.codex/config.toml', 'not = [toml')
        self.write('.config/opencode/opencode.jsonc', '{ // comment\n}')
        apps = {a['id']: a for a in ext.inventory()['apps']}
        self.assertIn('invalid TOML', apps['codex']['error'])
        self.assertIn('jsonc', apps['opencode']['error'])
        self.assertEqual(apps['claude-code']['error'], '')
