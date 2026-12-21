"""Opt-in agent hooks and usage snapshots. Hook stdin never goes to disk."""
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

AGENTS = ('codex', 'claude', 'opencode', 'antigravity')
NAMES = dict(codex='Codex', claude='Claude Code', opencode='OpenCode', antigravity='Antigravity CLI')
EXECUTABLES = dict(codex='codex', claude='claude', opencode='opencode', antigravity='agy')
DEFAULTS = dict(codex=False, claude=False, opencode=False, antigravity=False, codexUsage=False,
                claudeUsage=False, windows=True, projects=True, home=True, badge=True, warning=20)
EVENTS = ('SessionStart', 'UserPromptSubmit', 'PreToolUse', 'PermissionRequest',
          'PostToolUse', 'Stop', 'SessionEnd')
EXTRA = {'codex': ('Interrupt',), 'claude': ('Notification', 'StopFailure', 'PermissionDenied')}
# Antigravity CLI events (antigravity.google/docs/hooks). It has no approval or session end event.
AGY_EVENTS = ('SessionStart', 'PreInvocation', 'PreToolUse', 'PostToolUse', 'PostInvocation', 'Stop')
AGY_NAME = 'inference-panel-monitor'
PLUGIN_MARK = '// inference-panel-monitor: managed by the AI control panel'
STATES = ('Needs approval', 'Needs input', 'Error', 'Working', 'Completed', 'Idle', 'Unknown')
ACTIVE = ('Working', 'Needs approval', 'Needs input')
# What a session reports, in the panel's own terms. Each source translates its events into these.
KINDS = ('start', 'prompt', 'think', 'tool', 'tool_done', 'approval', 'input', 'answered', 'denied',
         'retry', 'background', 'done', 'limit', 'failed', 'interrupted', 'end')
# Tool names map to plain activity: (while running, when asking for approval).
TOOLS = (
    ({'bash', 'shell', 'exec_command', 'local_shell', 'unified_exec', 'run_command',
      'run_terminal_command', 'bashoutput'}, 'Running a command', 'Run a command'),
    ({'edit', 'write', 'multiedit', 'notebookedit', 'apply_patch', 'patch', 'write_file', 'edit_file',
      'replace_file_content', 'multi_replace_file_content', 'write_to_file'}, 'Editing files', 'Edit files'),
    ({'read', 'grep', 'glob', 'ls', 'list', 'read_file', 'view_file', 'list_dir', 'list_directory',
      'grep_search', 'find_by_name', 'codebase_search', 'codesearch', 'lsp'}, 'Reading files', 'Read files'),
    ({'webfetch', 'websearch', 'web_search', 'search_web', 'read_url_content', 'fetch'},
     'Searching the web', 'Use the web'),
    ({'task', 'agent', 'invoke_subagent', 'spawn_agent'}, 'Running a subagent', 'Start a subagent'),
    ({'todowrite', 'todoread', 'update_plan', 'manage_task'}, 'Updating the plan', 'Update the plan'),
    ({'external_directory'}, 'Working outside the project', 'Work outside the project'),
)
ASK_TOOLS = ('AskUserQuestion', 'request_user_input', 'ask_question', 'question')
FAILURES = {'rate_limit': 'Rate limited', 'authentication_failed': 'Sign-in failed',
            'ProviderAuthError': 'Sign-in failed', 'APIError': 'Provider error',
            'ContextOverflowError': 'Context full', 'OutputLengthError': 'Output limit reached',
            'ContentFilterError': 'Blocked by a content filter', 'billing_error': 'Billing problem'}
SCRIPT = Path(__file__).resolve()


def config():
    return Path(os.getenv('XDG_CONFIG_HOME') or Path.home()/'.config')/'inference-panel/monitor.json'


def runtime():
    return Path(os.getenv('XDG_RUNTIME_DIR') or Path.home()/'.cache')/'inference-panel/activity'


def source(app):
    if app == 'codex':
        return Path(os.getenv('CODEX_HOME') or Path.home()/'.codex')/'hooks.json'
    if app == 'opencode':
        root = os.getenv('OPENCODE_CONFIG_DIR') or Path(os.getenv('XDG_CONFIG_HOME') or Path.home()/'.config')/'opencode'
        return Path(root)/'plugins/inference-panel-monitor.js'
    if app == 'antigravity':
        return Path.home()/'.gemini/config/hooks.json'
    return Path(os.getenv('CLAUDE_CONFIG_DIR') or Path.home()/'.claude')/'settings.json'


def read(path):
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f'Expected a JSON object in {path}')
    return data


def write(path, data):
    if path.is_symlink():
        raise ValueError(f'Refusing to replace symlink {path}')
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode='w', delete=False) as out:
        json.dump(data, out, indent=2, allow_nan=False)
        out.write('\n')
    Path(out.name).replace(path)


def command(mode, app):
    return shlex.join([sys.executable, '-I', str(SCRIPT), mode, app])


def edit_hooks(data, app, enabled):
    hooks = data.setdefault('hooks', {})
    if not isinstance(hooks, dict):
        raise ValueError('Unsupported hooks configuration')
    entry = {'hooks': [{'type': 'command', 'command': command('event', app)}]}
    for event in EVENTS + EXTRA[app]:
        groups = hooks.get(event, [])
        if not isinstance(groups, list):
            raise ValueError(f'Unsupported {event} configuration')
        groups = [g for g in groups if g != entry]
        if enabled:
            groups.append(entry)
        if groups:
            hooks[event] = groups
        else:
            hooks.pop(event, None)
    if not hooks:
        data.pop('hooks', None)


def edit_agy(data, enabled):
    """One named entry in Antigravity's hooks.json; other entries stay as they are."""
    handler = {'type': 'command', 'command': command('event', 'antigravity'), 'timeout': 5}
    if enabled:
        data[AGY_NAME] = {'enabled': True, **{
            event: [{'matcher': '*', 'hooks': [handler]}] if event.endswith('ToolUse') else [handler]
            for event in AGY_EVENTS}}
    else:
        data.pop(AGY_NAME, None)


def edit(app, data, enabled):
    if app == 'antigravity':
        edit_agy(data, enabled)
    else:
        edit_hooks(data, app, enabled)


def plugin():
    """An OpenCode v2 server plugin that forwards status events to the monitor.

    It sends only the session ID, an event kind, a tool or error name and the
    project folder: never prompts, tool arguments or output."""
    return PLUGIN_MARK + '\n' + r'''import { spawn } from "node:child_process"

const COMMAND = __COMMAND__
const FOLLOW = new Set(["approval", "input", "answered"])

export default {
  id: "inference-panel-monitor",
  setup(ctx) {
    const controller = new AbortController()
    const parents = new Map()
    const last = new Map()
    const calls = new Map()
    let queue = Promise.resolve()  // One event at a time, in order.
    const root = (id) => {
      for (let i = 0; i < 8 && parents.has(id); i++) id = parents.get(id)
      return id
    }
    const send = (sid, kind, extra = {}) => {
      if (typeof sid !== "string" || !sid) return
      const top = root(sid)
      // A subagent's own progress stays with it; only what needs the user reaches the parent.
      if (top !== sid && !FOLLOW.has(kind)) return
      const key = kind + ":" + (extra.tool || "")
      if (kind !== "tool_done" && last.get(top) === key) return
      last.set(top, key)
      if (kind === "end") last.delete(top)
      const body = JSON.stringify({ session_id: top, kind, cwd: ctx.location?.directory || "", ...extra })
      queue = queue.then(() => new Promise((done) => {
        try {
          const child = spawn(COMMAND[0], COMMAND.slice(1), { stdio: ["pipe", "ignore", "ignore"] })
          child.on("error", done)
          child.on("exit", done)
          child.stdin.on("error", () => {})
          child.stdin.end(body)
        } catch {
          done()
        }
      }))
    }
    const handle = (event) => {
      const p = event.properties ?? event.data ?? event
      const info = p.info ?? p.session ?? {}
      const sid = p.sessionID ?? info.id
      switch (event.type) {
        case "session.created":
        case "session.updated":
          if (info.id && info.parentID) parents.set(info.id, info.parentID)
          break
        case "session.deleted":
          send(sid, "end")
          break
        case "session.status": {
          const status = p.status || {}
          if (status.type === "busy") send(sid, "think")
          else if (status.type === "idle") send(sid, "done")
          else if (status.type === "retry") send(sid, "retry", { attempt: status.attempt })
          break
        }
        case "session.idle":
          send(sid, "done")
          break
        case "session.error": {
          const name = p.error?.name || ""
          send(sid, name === "MessageAbortedError" ? "interrupted" : "failed", { error: name })
          break
        }
        case "permission.asked":
        case "permission.updated":
          send(sid, "approval", { tool: p.permission ?? p.type ?? "" })
          break
        case "permission.replied":
        case "question.replied":
        case "question.rejected":
          send(sid, "answered")
          break
        case "question.asked":
          send(sid, "input")
          break
        case "message.part.updated": {
          const part = p.part || {}
          if (part.type !== "tool" || !part.callID) break
          const status = part.state?.status
          if (status === "running" && !calls.has(part.callID)) {
            calls.set(part.callID, true)
            send(part.sessionID ?? sid, "tool", { tool: part.tool })
          } else if ((status === "completed" || status === "error") && calls.get(part.callID)) {
            calls.set(part.callID, false)
            send(part.sessionID ?? sid, "tool_done")
          }
          if (calls.size > 500) calls.clear()
          break
        }
      }
    }
    void (async () => {
      try {
        for await (const event of ctx.event.subscribe({ signal: controller.signal })) handle(event)
      } catch {}
    })()
    return () => controller.abort()
  },
}
'''.replace('__COMMAND__', json.dumps([sys.executable, '-I', str(SCRIPT), 'event', 'opencode']))


def read_text(path):
    try:
        return path.read_text()
    except FileNotFoundError:
        return None


def write_text(path, text):
    if path.is_symlink():
        raise ValueError(f'Refusing to replace symlink {path}')
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode='w', delete=False, suffix='.tmp') as out:
        out.write(text)
    Path(out.name).replace(path)


def edit_status(data, enabled, saved):
    current = data.get('statusLine')
    wrapper = command('status', 'claude')
    if current is not None and (not isinstance(current, dict) or current.get('type') != 'command'
                                or not isinstance(current.get('command'), str)):
        raise ValueError('Cannot wrap this Claude status line safely')
    if current and current['command'] == wrapper:
        if 'original' not in saved:
            raise ValueError('Original status line missing. Check Claude settings.')
        if not enabled:
            if saved['original'] is None:
                data.pop('statusLine')
            else:
                data['statusLine'] = saved['original']
    elif enabled:
        saved['original'] = current
        data['statusLine'] = {**(current or {}), 'type': 'command', 'command': wrapper}


def prepare(key, value):
    if key not in DEFAULTS or type(value) is not type(DEFAULTS[key]):
        raise ValueError('Invalid monitoring setting')
    if key == 'warning' and not 5 <= value <= 100:
        raise ValueError('Warning must be between 5 and 100')
    saved = read(config())
    path, data = None, {}
    if key in AGENTS or key == 'claudeUsage':
        path = source(key.removesuffix('Usage'))
        if path.is_symlink():
            raise ValueError(f'Cannot edit symlink {path}')
        data = {'text': read_text(path)} if key == 'opencode' else read(path)
    revision = hashlib.sha256(json.dumps([saved, data, key, value, str(path)]).encode()).hexdigest()
    note = 'Enable' if value else 'Disable'
    if key == 'opencode':
        current = data['text']
        if current is not None and not current.startswith(PLUGIN_MARK):
            raise ValueError(f'{path} exists and is not managed by the panel')
        data = {'text': plugin() if value else None}
        note += (f' an OpenCode plugin at {path}.\nIt forwards session status, approval and question '
                 f'events, without their contents, to:\n{command("event", key)}')
        if value:
            note += '\nRestart OpenCode, including any background server.'
    elif key == 'antigravity':
        edit_agy(data, value)
        note += f' the "{AGY_NAME}" hook in {path}.\n{command("event", key)}'
        if value:
            note += ('\nStart a new Antigravity CLI session and check /hooks. Antigravity reports no '
                     'approval prompts, so a tool that runs long shows as possibly waiting.')
    elif key in EXTRA:
        edit_hooks(data, key, value)
        note += f' session hooks in {path}.\n{command("event", key)}'
        if value:
            note += '\nRestart sessions.' + (' Review and trust the commands in /hooks.' if key == 'codex' else '')
    elif key == 'claudeUsage':
        edit_status(data, value, saved)
        note += f' Claude usage collection in {path}.\n'
        note += ('Forward status input to your existing command if present.\n' + command('status', 'claude')
                 if value else 'Restore the previous status line if still managed.')
    elif key == 'codexUsage':
        note += ' Codex account limit checks through codex app-server using the existing sign-in, every five minutes.'
    saved[key] = value
    return dict(note=note, revision=revision), saved, path, data


def preview(key, value):
    return prepare(key, value)[0]


def apply(key, value, revision):
    plan, saved, path, data = prepare(key, value)
    if revision != plan['revision']:
        raise ValueError('Settings changed. Review again.')
    # Save the original status command before installing the forwarding wrapper.
    if key == 'claudeUsage' and value:
        write(config(), saved)
    if key == 'opencode':
        if data['text'] is None:
            path.unlink(missing_ok=True)
        else:
            write_text(path, data['text'])
    elif path:
        write(path, data)
    if key == 'claudeUsage' and not value:
        saved.pop('original', None)
    write(config(), saved)
    if value and (key in AGENTS or key == 'claudeUsage'):
        runtime().mkdir(mode=0o700, parents=True, exist_ok=True)
        (runtime()/'changed').touch()
    if not value and key in AGENTS:
        for item in runtime().glob(key + '-*.json'):
            item.unlink(missing_ok=True)
    if not value and key.endswith('Usage'):
        (runtime()/(key + '.json')).unlink(missing_ok=True)
    if key == 'projects' and not value:
        for item in runtime().glob('*-*.json'):
            row = read(item)
            row['project'] = ''
            write(item, row)


def process(pid):
    fields = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
    return int(fields[1]), fields[19]


def owner():
    pid = os.getppid()
    while pid > 1:
        parent, start = process(pid)
        name = Path(f'/proc/{pid}/comm').read_text().strip()
        if name not in ('sh', 'bash', 'dash', 'zsh', 'fish'):
            return [pid, start]
        pid = parent
    return []


def ancestors(identity):
    if not identity:
        return []
    pid, start = identity
    result = []
    try:
        while pid > 1 and len(result) < 16:
            parent, stamp = process(pid)
            if not result and stamp != start:
                break
            result.append(pid)
            pid = parent
    except OSError:
        pass
    return result


def from_hooks(app, p):
    """Codex and Claude Code hook events."""
    event, tool = p.get('hook_event_name'), p.get('tool_name')
    if event not in EVENTS + EXTRA[app] or p.get('agent_id'):
        return None
    if event == 'Notification':
        kind = {'permission_prompt': 'approval', 'elicitation_dialog': 'input',
                'elicitation_url_dialog': 'input', 'agent_needs_input': 'input',
                'elicitation_response': 'answered', 'elicitation_complete': 'answered',
                'agent_completed': 'done'}.get(p.get('notification_type'))
        if not kind:
            return None  # Idle reminders alone do not establish that input was requested.
    elif event == 'PreToolUse':
        kind = 'input' if tool in ASK_TOOLS else 'tool'
    else:
        kind = {'SessionStart': 'start', 'UserPromptSubmit': 'prompt', 'PermissionRequest': 'approval',
                'PostToolUse': 'tool_done', 'Stop': 'done', 'StopFailure': 'failed',
                'PermissionDenied': 'denied', 'Interrupt': 'interrupted', 'SessionEnd': 'end'}[event]
    return dict(sid=p.get('session_id'), kind=kind, tool=tool, cwd=p.get('cwd'), model=p.get('model'),
                error=p.get('error'))


def from_agy(p):
    """Antigravity CLI hooks: camelCase payloads keyed by conversation."""
    sid, top = p.get('conversationId'), p.get('rootConversationId')
    if top and top != sid:
        return None  # A subagent's conversation.
    event = p.get('hookEventName')
    tool = (p.get('toolCall') or {}).get('name') if isinstance(p.get('toolCall'), dict) else None
    if event == 'SessionStart':
        kind = 'start'
    elif event == 'PreInvocation':
        kind = 'prompt' if p.get('invocationNum') == 0 else 'think'
    elif event == 'PreToolUse':
        kind = 'input' if tool in ASK_TOOLS else 'tool'
    elif event == 'PostToolUse':
        kind = 'tool_done'
    elif event == 'PostInvocation':
        kind = 'think'
    elif event == 'Stop':
        reason = p.get('terminationReason')
        kind = ('interrupted' if reason == 'USER_CANCELED' else 'failed' if reason == 'ERROR'
                else 'limit' if str(reason).startswith('MAX_') else
                'background' if p.get('fullyIdle') is False else 'done')
    else:
        return None
    paths = p.get('workspacePaths') or ['']
    return dict(sid=sid, kind=kind, tool=tool, cwd=p.get('cwd') or paths[0], model=p.get('modelName'))


def from_opencode(p):
    """The panel's OpenCode plugin already sends the panel's own event kinds."""
    if p.get('kind') not in KINDS:
        return None
    return dict(sid=p.get('session_id'), kind=p['kind'], tool=p.get('tool'), cwd=p.get('cwd'),
                error=p.get('error'), attempt=p.get('attempt'))


def activity(tool):
    """A tool name as plain activity: (while it runs, when it asks for approval)."""
    name = re.sub(r'[^\w.:-]', '', tool if isinstance(tool, str) else '')[:60]
    low = name.lower()
    for names, running, approve in TOOLS:
        if low in names:
            return running, approve
    if low.startswith('mcp__') and low.count('__') >= 2:
        server = name.split('__')[1]
        return f'Using {server}', f'Use {server}'
    if low == 'call_mcp_tool':
        return 'Using an MCP tool', 'Use an MCP tool'
    return (f'Using {name}', f'Use {name}') if name else ('Working', 'Approval requested')


def failure(error):
    if isinstance(error, dict):
        error = error.get('name') or error.get('type')
    if not isinstance(error, str) or not re.fullmatch(r'[A-Za-z_]{3,40}', error):
        return 'Turn failed'
    if error in FAILURES:
        return FAILURES[error]
    words = re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', error).replace('_', ' ').strip().lower()
    return words[:1].upper() + words[1:]


def advance(old, t, now):
    """The session row after one event. Only names and counts are kept, never contents."""
    kind, state = t['kind'], old.get('state', 'Idle')
    active = state in ACTIVE
    row = dict(state=state, detail=old.get('detail', ''), started=old.get('started', now),
               tools=old.get('tools', 0), pending=False)
    if kind == 'start':
        row.update(state='Idle', detail='', tools=0)
    elif kind == 'prompt':
        row.update(state='Working', detail='Thinking', started=now, tools=0)
    elif kind in ('think', 'tool', 'tool_done', 'answered', 'denied', 'retry', 'background'):
        if not active and kind != 'background':
            row.update(started=now, tools=0)  # A turn whose prompt event was not seen.
        detail = {'tool': activity(t.get('tool'))[0], 'denied': 'Permission denied',
                  'background': 'Background tasks running'}.get(kind, 'Thinking')
        if kind == 'retry':
            attempt = t.get('attempt')
            detail = f'Retrying · attempt {attempt}' if type(attempt) is int and attempt > 0 else 'Retrying'
        row.update(state='Working', detail=detail, pending=kind == 'tool')
        if kind == 'tool_done':
            row['tools'] += 1
    elif kind == 'approval':
        # A notification without a tool name keeps what the hook already said the approval is for.
        keep = not t.get('tool') and state == 'Needs approval' and row['detail']
        row.update(state='Needs approval', detail=row['detail'] if keep else activity(t.get('tool'))[1])
    elif kind == 'input':
        row.update(state='Needs input', detail='Asked a question')
    elif kind in ('done', 'limit'):
        if active or not old:
            row.update(state='Completed', detail='Stopped at a limit' if kind == 'limit' else '')
    elif kind == 'failed':
        row.update(state='Error', detail=failure(t.get('error')))
    elif kind == 'interrupted':
        row.update(state='Idle', detail='Interrupted')
    row['since'] = old.get('since', now) if row['state'] == state and old else now
    return row


def record(app, payload):
    settings = DEFAULTS | read(config())
    if app not in AGENTS or not settings[app] or not isinstance(payload, dict):
        return
    t = (from_agy(payload) if app == 'antigravity' else from_opencode(payload) if app == 'opencode'
         else from_hooks(app, payload))
    if not t or not isinstance(t['sid'], str) or not t['sid']:
        return
    path = runtime()/(app + '-' + hashlib.sha256(t['sid'].encode()).hexdigest() + '.json')
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Parallel tool calls send hooks at once: update each session one event at a time.
    with (runtime()/'events.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if t['kind'] == 'end':
            path.unlink(missing_ok=True)
        else:
            old, now = read(path), int(time.time())
            model = t.get('model') if isinstance(t.get('model'), str) and t.get('model') else old.get('model', '')
            cwd = t.get('cwd') if isinstance(t.get('cwd'), str) else ''
            project = (Path(cwd).name if cwd else old.get('project', '')) if settings['projects'] else ''
            write(path, dict(app=app, project=project[:100], model=model[:80], updated=now, owner=owner(),
                             **advance(old, t, now)))
    (runtime()/'changed').touch()


def sessions(settings, now):
    rows = []
    for path in runtime().glob('*-*.json'):
        try:
            row = read(path)
            if not row or not settings[row['app']]:
                continue
            age = now - row['updated']
            identity = row.pop('owner')
            row['pids'] = ancestors(identity)
            if age > 86400 or (row['state'] == 'Completed' and age > 600) or (identity and not row['pids']):
                path.unlink(missing_ok=True)
                continue
            if age > 3600 and row['state'] != 'Idle':
                row.update(state='Unknown', detail='No events for over an hour')
            row.setdefault('detail', '')
            row.setdefault('since', row['updated'])
            row.setdefault('tools', 0)
            # Antigravity reports no approval prompts: a tool that has not
            # finished after a while may be waiting for one.
            row['hint'] = ('May need approval' if row['app'] == 'antigravity' and
                           row['state'] == 'Working' and row.pop('pending', False) and age >= 20 else '')
            row.pop('pending', None)
            if not settings['projects']:
                row['project'] = ''
            rows.append(row)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return sorted(rows, key=lambda r: (STATES.index(r['state']), -r['updated']))


def windows(limits, app):
    result = []
    names = ('primary', 'secondary') if app == 'codex' else ('five_hour', 'seven_day')
    for key in names:
        window = limits.get(key)
        if not isinstance(window, dict):
            continue
        used = window.get('usedPercent', window.get('used_percentage'))
        reset = window.get('resetsAt', window.get('resets_at'))
        if type(used) not in (float, int) or not math.isfinite(used) or used < 0:
            continue
        minutes = window.get('windowDurationMins', {'five_hour': 300, 'seven_day': 10080}.get(key))
        label = {300: '5-hour', 10080: 'Weekly'}.get(minutes, f'{minutes} min' if minutes else key.title())
        result.append(dict(label=label, remaining=round(max(0, 100-used), 1),
                           reset=reset if type(reset) in (int, float) and math.isfinite(reset) else 0))
    return result


def codex_limits():
    """Only request account limits. Never start a thread or issue a model request."""
    from threading import Timer
    with subprocess.Popen(['codex', 'app-server'], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, text=True, cwd=Path.home()) as proc:
        timer = Timer(12, proc.kill)
        timer.start()
        try:
            def send(method, params, request_id=None):
                msg = dict(method=method, params=params)
                if request_id is not None:
                    msg['id'] = request_id
                proc.stdin.write(json.dumps(msg) + '\n')
                proc.stdin.flush()

            def receive(request_id):
                for line in proc.stdout:
                    msg = json.loads(line)
                    if msg.get('id') == request_id and 'method' not in msg:
                        return msg['result']
                raise TimeoutError

            send('initialize', dict(clientInfo=dict(name='inference_panel', version='1.0')), 1)
            receive(1)
            send('initialized', {})
            send('account/rateLimits/read', {}, 2)
            return receive(2)['rateLimits']
        finally:
            timer.cancel()
            proc.kill()


def refresh(force=False):
    if not read(config()).get('codexUsage'):
        return
    path = runtime()/'codexUsage.json'
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (runtime()/'usage.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        cached, now = read(path), int(time.time())
        if not force and now < cached.get('next', 0):
            return
        try:
            rows = windows(codex_limits(), 'codex')
            if not rows:
                raise ValueError
            cached = dict(windows=rows, updated=now, next=now+300)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError):
            delay = min(1800, max(300, cached.get('delay', 0)*2))
            cached.update(error='Limits unavailable. Check Codex sign-in and connection.',
                          next=now+delay, delay=delay)
        if read(config()).get('codexUsage'):
            write(path, cached)


def status(raw):
    rows = []
    saved = read(config())
    try:
        data = json.loads(raw)
        rows = windows(data.get('rate_limits') or {}, 'claude')
        if saved.get('claudeUsage') and rows:
            write(runtime()/'claudeUsage.json', dict(windows=rows, updated=int(time.time())))
            (runtime()/'changed').touch()
    except (ValueError, TypeError, OSError, AttributeError):
        pass
    original = saved.get('original')
    if original:
        return subprocess.run(['bash', '-c', original['command']], input=raw).returncode
    if rows:
        print(' · '.join(f"{r['label']} {r['remaining']:g}% left" for r in rows))
    return 0


def health(key, settings):
    app = key.removesuffix('Usage')
    if not shutil.which(EXECUTABLES[app]):
        return 'Executable missing'
    if not settings[key]:
        return 'Off'
    if key == 'codexUsage':
        return 'Account checks enabled'
    try:
        if key == 'opencode':
            text = read_text(source(app))
            if text != plugin():
                return 'Plugin missing · repair' if text is None else 'Plugin changed · repair'
            return 'Configured · restart OpenCode to load it'
        data = read(source(app))
        copy = json.loads(json.dumps(data))
        if key == 'claudeUsage':
            edit_status(copy, True, settings.copy())
        else:
            edit(app, copy, True)
        if data != copy:
            return 'Configuration changed · repair'
        if key == 'codex':
            return 'Configured · review /hooks in Codex'
        if key == 'antigravity':
            return 'Configured · check /hooks in Antigravity'
        if data.get('disableAllHooks') and key == 'claude':
            return 'Hooks disabled in Claude'
        return 'Configured'
    except (OSError, ValueError, TypeError):
        return 'Check configuration file'


def snapshot():
    settings = {k: v for k, v in (DEFAULTS | read(config())).items() if k in DEFAULTS}
    now = int(time.time())
    usage = []
    for app in EXTRA:
        key = app+'Usage'
        if not settings[key]:
            continue
        data = read(runtime()/(key+'.json'))
        rows = [w for w in data.get('windows', []) if not w['reset'] or w['reset'] > now]
        updated = data.get('updated', 0)
        error = data.get('error', '')
        if not rows and not error:
            error = 'Waiting for Claude Code status line' if app == 'claude' else 'Waiting for account data'
        usage.append(dict(app=app, windows=rows, updated=updated, error=error,
                          stale=bool(error) or now-updated > 600))
    return dict(settings=settings, sessions=sessions(settings, now), usage=usage,
                health={k: health(k, settings) for k in AGENTS + ('codexUsage', 'claudeUsage')})


def main(args):
    mode = args[0]
    if mode in ('event', 'status'):
        raw = sys.stdin.buffer.read()
        try:
            if mode == 'event':
                record(args[1], json.loads(raw))
                return 0
            return status(raw)
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return 0  # An observer must not block or decide a tool request.
        finally:
            if mode == 'event' and args[1:2] == ['antigravity']:
                print('{}')  # Antigravity expects a JSON decision; an empty one changes nothing.
    try:
        if mode == 'preview':
            result = preview(**json.loads(args[1]))
        else:
            if mode == 'apply':
                apply(**json.loads(args[1]))
            elif mode == 'display':
                changes = json.loads(args[1])
                if changes['key'] not in ('windows', 'projects', 'badge', 'home', 'warning'):
                    raise ValueError('Expected a display preference')
                apply(**changes, revision=preview(**changes)['revision'])
            elif mode == 'refresh':
                refresh('--force' in args)
            elif mode != 'snapshot':
                raise ValueError('Unknown monitoring command')
            result = snapshot()
        print(json.dumps(result))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(json.dumps(dict(error=str(exc))))
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
