"""Discover installed CLI model choices without starting an agent turn."""
import json
import os
import selectors
import shutil
import subprocess
import time

from runtime import Refused


def roles(settings):
    settings = dict(settings)
    legacy = settings.pop('agent', None)
    for role in ('drafter','reviewer'):
        if settings.get(role) is None and isinstance(legacy,str):
            settings[role] = {'agent':legacy,'model':None}
        else:
            settings.setdefault(role,None)
    return settings


def choice(value):
    if not isinstance(value,dict) or not isinstance(value.get('agent'),str) or not value.get('agent','').strip() or not isinstance(value.get('model'),str) or not value['model'].strip():
        raise Refused('AGENT_MODEL','Choose an agent and model separately for the drafter and reviewer.')
    return {'agent':value['agent'],'model':value['model'].strip()}


def command(settings, selected, values):
    """Render the configured CLI with the user's exact model and effort."""
    provider = selected['app']
    template = settings.get('agent_commands', {}).get(provider)
    if (not isinstance(template, dict) or not isinstance(template.get('argv'), list)
            or not template['argv'] or any(not isinstance(arg, str) for arg in template['argv'])):
        raise Refused('AGENT_CONFIG', 'Set this role app command template in settings.json agent_commands.')
    values = dict(values, model=selected['model'], reasoning_effort=selected['reasoning_effort'], app=provider)
    try:
        argv = [arg.format_map(values) for arg in template['argv']]
    except (KeyError, ValueError) as error:
        raise Refused('AGENT_CONFIG', 'Use model, reasoning_effort, app, output, root and role placeholders.') from error
    if not any('{model}' in arg for arg in template['argv']):
        raise Refused('AGENT_CONFIG', 'The command must pass the explicitly selected {model}.')
    if not any('{reasoning_effort}' in arg for arg in template['argv']):
        if provider == 'claude':
            argv += ['--effort', selected['reasoning_effort']]
        elif provider == 'codex':
            at = len(argv) - 1 if argv[-1] == '-' else len(argv)
            argv[at:at] = ['-c', 'model_reasoning_effort=' + json.dumps(selected['reasoning_effort'])]
        else:
            raise Refused('AGENT_CONFIG', 'Include {reasoning_effort} in this app command template.')
    if template.get('result', 'stdout') not in ('stdout', 'file'):
        raise Refused('AGENT_CONFIG', 'Choose stdout or file for agent command results.')
    return argv, template.get('result', 'stdout')


def available(agent, *, run=subprocess.run, popen=subprocess.Popen, settings=None):
    settings = {} if settings is None else settings
    listed = (settings.get('agent_commands',{}).get(agent) or {}).get('models')
    if listed is not None:
        if not isinstance(listed,list) or any(not isinstance(model,str) or not model.strip() for model in listed):
            raise Refused('MODEL_DISCOVERY','List nonempty model names for this agent command.')
        return [{'agent':agent,'model':model,'label':model} for model in listed]
    executable = shutil.which(agent)
    if not executable:
        raise Refused('AGENT_MISSING','Install the selected agent CLI: '+str(agent))
    if agent == 'claude':
        result = run([executable,'--help'],capture_output=True,text=True,timeout=20)
        if result.returncode:
            raise Refused('MODEL_DISCOVERY','Claude could not report its model aliases.')
        models = [{'agent':'claude','model':model,'label':model.title()} for model in ('opus','sonnet') if model in result.stdout.lower()]
        if not models:
            raise Refused('MODEL_DISCOVERY','The installed Claude CLI did not list Opus or Sonnet.')
        return models
    if agent != 'codex':
        raise Refused('MODEL_DISCOVERY','List this command’s models in settings.json agent_commands.')
    process = popen([executable,'app-server'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0)
    selector = selectors.DefaultSelector()
    selector.register(process.stdout,selectors.EVENT_READ)
    buffer = b''
    deadline = time.monotonic()+20
    def request(method, params, number):
        nonlocal buffer
        process.stdin.write((json.dumps({'id':number,'method':method,'params':params})+'\n').encode());process.stdin.flush()
        while time.monotonic()<deadline:
            if b'\n' not in buffer:
                if not selector.select(max(0,deadline-time.monotonic())): break
                chunk = os.read(process.stdout.fileno(),65536)
                if not chunk: break
                buffer += chunk
                if b'\n' not in buffer: continue
            line,buffer = buffer.split(b'\n',1)
            reply = json.loads(line)
            if reply.get('id') == number:
                if 'error' in reply:
                    raise Refused('MODEL_DISCOVERY','Codex refused model discovery; inspect its configuration.')
                return reply['result']
        raise Refused('MODEL_DISCOVERY','Codex did not report its models within 20 seconds.')
    try:
        request('initialize',{'clientInfo':{'name':'career_models','version':'0.1.0'}},0)
        process.stdin.write(b'{"method":"initialized"}\n');process.stdin.flush()
        models, cursor = [], None
        for page in range(32):
            result = request('model/list',{'limit':100,'includeHidden':False,**({'cursor':cursor} if cursor else {})},page+1)
            models.extend({'agent':'codex','model':row['model'],'label':row.get('displayName') or row['model']} for row in result['data'] if not row.get('hidden'))
            cursor = result.get('nextCursor')
            if not cursor:
                return models
        raise Refused('MODEL_DISCOVERY','Codex model pagination did not finish.')
    except (OSError,ValueError,KeyError) as error:
        raise Refused('MODEL_DISCOVERY','Codex returned an unreadable model catalog.') from error
    finally:
        selector.close()
        process.terminate()
        try: process.wait(timeout=5)
        except subprocess.TimeoutExpired: process.kill();process.wait(timeout=5)


def catalog(settings=None):
    settings = {} if settings is None else settings
    options, errors = [], []
    for agent in dict.fromkeys([*settings.get('agent_commands',{}), 'claude','codex']):
        try: options.extend(available(agent,settings=settings))
        except (Refused,OSError,subprocess.TimeoutExpired) as error: errors.append({'agent':agent,'error':str(error)})
    return {'models':options,'errors':errors,'recommendations':settings.get('model_recommendations',{})}
