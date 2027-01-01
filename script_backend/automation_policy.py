"""Shared automation authorization checks at admission, claim and dispatch."""
from .db import setting, decode
from script_engine.storage import fingerprint
from script_engine.providers import reasoning_levels
from script_engine.errors import EngineError, ErrorCode

OPTION_KEYS=('suffix','timing','max_requests','batch_size','context_cues')


def saved_efforts(connection):
    row = connection.execute("SELECT value FROM settings WHERE name='reasoning_efforts'").fetchone()
    return decode(row[0]) if row else {}


def execution_options(prefs, connection, active):
    options = {key:prefs[key] for key in OPTION_KEYS} | {'review':False}
    if not active:
        return options
    provider_id, model = active['provider_id'], active['model']
    effort = saved_efforts(connection).get(provider_id, {}).get(model)
    if effort:
        config = decode(connection.execute('SELECT config FROM providers WHERE id=?',(provider_id,)).fetchone()[0])
        levels = reasoning_levels(config['kind'], model, discovered_levels(connection, config))
        if effort not in levels:
            raise EngineError(ErrorCode.CONFIGURATION, 'The selected reasoning effort is unavailable for this model.')
        options['reasoning_effort'] = effort
        if config['kind'] in ('ollama', 'openrouter'):
            options['verified_efforts'] = list(levels)
    return options


def discovery_key(config):
    return fingerprint([config['kind'],config['endpoint'],config.get('credential_ref'),config.get('upstream'),config['allow_insecure_http']])


def discovered_levels(connection, config):
    row = connection.execute('SELECT value FROM settings WHERE name=?',('provider-models:'+config['id'],)).fetchone()
    data = decode(row[0]) if row else {}
    return data.get('reasoning_levels', {}) if data.get('configuration') == discovery_key(config) else {}


def current_price(connection, provider_id, model):
    row=connection.execute('SELECT value FROM pricing WHERE provider_id=? AND model=?',(provider_id,model)).fetchone()
    return decode(row[0]) if row else None


def policy_valid(connection, authorization=None):
    prefs=setting(connection,'preferences')
    policy=setting(connection,'automatic')
    active=setting(connection,'active')
    if prefs['mode']!='automatic' or not policy or not active:
        return False
    if active!={'provider_id':policy['provider_id'],'model':policy['model']}:
        return False
    provider=connection.execute('SELECT config,enabled FROM providers WHERE id=?',(active['provider_id'],)).fetchone()
    if not provider or not provider['enabled']:
        return False
    config=decode(provider['config'])
    if config['kind'] not in ('ollama','openai-compatible') and (not config.get('credential_ref') or not connection.execute('SELECT 1 FROM credentials WHERE id=?',(config['credential_ref'],)).fetchone()):
        return False
    if policy.get('snapshot')!=fingerprint(config):
        return False
    try:
        options=execution_options(prefs,connection,active)
    except EngineError:
        return False
    if policy.get('budget')!=setting(connection,'budget') or policy.get('options')!=options:
        return False
    if 'pricing' not in policy or policy['pricing']!=current_price(connection,active['provider_id'],active['model']):
        return False
    if config['metered']:
        if not policy.get('allow_paid') or not policy['pricing']:
            return False
        if not policy.get('acknowledge_unlimited') and policy['budget']['job'] is None and policy['budget']['monthly'] is None:
            return False
    if authorization and (authorization['mode']!='automatic' or authorization.get('policy_enabled_at')!=policy['enabled_at']):
        return False
    return True


def is_dispatchable(connection,row):
    if row['command']:
        return False
    auth=decode(row['authorization'])
    snap=decode(row['snapshot'])
    if auth['mode']!='automatic':
        return True
    if not policy_valid(connection,auth):
        return False
    from .monitoring import file_monitored
    file_id=snap['pair'].get('catalog_file_id')
    return not file_id or bool(connection.execute('SELECT 1 FROM usage WHERE job_id=? AND record IS NOT NULL',(row['id'],)).fetchone()) or file_monitored(connection,file_id)
