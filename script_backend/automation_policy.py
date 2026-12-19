"""Shared automation authorization checks at admission, claim and dispatch."""
from .db import setting, decode
from script_engine.storage import fingerprint

OPTION_KEYS=('suffix','timing','max_requests','batch_size','context_cues')


def execution_options(prefs):
    return {key:prefs[key] for key in OPTION_KEYS} | {'review':False}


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
    if policy.get('budget')!=setting(connection,'budget') or policy.get('options')!=execution_options(prefs):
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
    if snap.get('direct') and snap['provider']['metered'] and not manual_policy_valid(connection,snap):
        return False
    if auth['mode']!='automatic':
        return True
    if not policy_valid(connection,auth):
        return False
    from .monitoring import file_monitored
    file_id=snap['pair'].get('catalog_file_id')
    return not file_id or bool(connection.execute('SELECT 1 FROM usage WHERE job_id=? AND record IS NOT NULL',(row['id'],)).fetchone()) or file_monitored(connection,file_id)


def manual_policy_valid(connection,snapshot=None):
    policy=setting(connection,'manual_processing_authorization')
    active=setting(connection,'active')
    if not policy or not active or active!={'provider_id':policy['provider_id'],'model':policy['model']}:
        return False
    if snapshot is not None and (policy['snapshot']!=fingerprint(snapshot['provider']) or policy['budget']!=snapshot['budget'] or policy['pricing']!=snapshot['pricing'] or policy['options']!=snapshot['options']):
        return False
    provider=connection.execute('SELECT config,enabled FROM providers WHERE id=?',(active['provider_id'],)).fetchone()
    return bool(provider and provider['enabled'] and policy['snapshot']==fingerprint(decode(provider['config']))
                and policy['budget']==setting(connection,'budget') and policy['options']==execution_options(setting(connection,'preferences'))
                and policy['pricing']==current_price(connection,active['provider_id'],active['model']))
