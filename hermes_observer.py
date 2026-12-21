"""Optional Hermes observer plugin. Store only bounded counters and session state."""
from contextlib import closing
import hashlib
import os
from pathlib import Path
import sqlite3
import time


def register(ctx):
    def observe(state):
        def event(**fields):
            try:
                path = Path(os.environ['INFERENCE_OBSERVER'])
                path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                profile = Path(os.environ.get('HERMES_HOME', '.hermes')).name
                sid = hashlib.sha256(str(fields.get('session_id')).encode()).hexdigest()[:24]
                usage = (fields.get('usage') or {}) if state == 'Response' else {}
                now = int(time.time())
                with closing(sqlite3.connect(path, timeout=.15)) as db, db:
                    db.execute('CREATE TABLE IF NOT EXISTS events (ts, profile, sid, state, model, input, output, cost)')
                    db.execute('DELETE FROM events WHERE ts < ?', (now-86400,))
                    db.execute('INSERT INTO events VALUES (?,?,?,?,?,?,?,?)',
                               (now, profile, sid, state, str(fields.get('model') or '')[:128],
                                int(usage.get('prompt_tokens', usage.get('input_tokens', 0)) or 0),
                                int(usage.get('completion_tokens', usage.get('output_tokens', 0)) or 0),
                                usage.get('cost') if isinstance(usage.get('cost'), (int,float)) else None))
            except Exception:
                return None  # Observers never decide or interrupt an agent turn.
        return event
    for hook, state in [('pre_api_request','Working'), ('on_tool_start','Working'),
                        ('post_api_request','Response'), ('post_llm_call','Completed'), ('on_session_end','Idle')]:
        ctx.register_hook(hook, observe(state))


def activity(path):
    if not path.is_file():
        return [], []
    now = int(time.time())
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as db:
        totals = [dict(profile=p, model=m, input=i, output=o, cost=c)
                  for p,m,i,o,c in db.execute('SELECT profile,model,sum(input),sum(output),'
                    'case when count(cost)=count(*) then sum(cost) end FROM events '
                    'WHERE state="Response" AND ts>? GROUP BY profile,model', (now-86400,))]
        sessions = [dict(app='Hermes', project=p, state=s, model=m, since=t, started=t, updated=t, pids=[])
                    for p,s,m,t in db.execute('SELECT profile,state,model,ts FROM events WHERE rowid IN '
                        '(SELECT max(rowid) FROM events WHERE ts>? AND state!="Response" GROUP BY profile,sid)',
                        (now-600,)) if s != 'Idle']
    return totals, sessions
