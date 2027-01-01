"""Standard text rates, USD per million tokens, verified 2027-01-01.

SCRIPT sends short, independent requests. Rates are per request, never
based on the combined length of an episode. Saved owner rates take precedence.
"""
from decimal import Decimal
from .db import decode


SOURCES = {
    'openai': 'https://developers.openai.com/api/docs/pricing',
    'deepseek': 'https://api-docs.deepseek.com/quick_start/pricing/',
    'gemini': 'https://aistudio.google.com/docs/pricing',
}

# Input, output (including reasoning), cached input, cache writes.
# DeepSeek uses peak rates for conservative reservations. The OpenAI
# write rate is for the default 30-minute lifetime, not an added surcharge.
RATES = {
    'openai': {
        'gpt-6.3-astra': ('8', '40', '0.40', '10'),
        'gpt-6.2-sol': ('2.00', '10.00', '0.10', '2.50'),
        'gpt-6.1-terra': ('1', '5', '0.05', '1.25'),
        'gpt-6-luna': ('0.10', '0.50', '0.01', '0.125'),
        'gpt-5.5': ('5', '30', '0.50', None),
        'gpt-5.4': ('2.50', '15', '0.25', None),
        'gpt-5.4-mini': ('0.75', '4.50', '0.075', None),
        'gpt-5.4-nano': ('0.20', '1.25', '0.02', None),
        'gpt-5.2': ('1.75', '14', '0.175', None),
        'gpt-5': ('1.25', '10', '0.125', None),
        'gpt-5-mini': ('0.25', '2', '0.025', None),
        'gpt-5-nano': ('0.05', '0.40', '0.005', None),
        'gpt-4o': ('2.50', '10', '1.25', None),
        'gpt-4o-mini': ('0.15', '0.60', '0.075', None),
        'o3': ('2', '8', '0.50', None),
        'o3-mini': ('1.10', '4.40', '0.55', None),
        'o4-mini': ('1.10', '4.40', '0.275', None),
    },
    'deepseek': {
        'deepseek-flash': ('0.30', '1.20', '0.006', None),
        'deepseek-v4-flash': ('0.30', '1.20', '0.006', None),
        'deepseek-v4-pro': ('1.32', '3.96', '0.044', None),
    },
    'gemini': {
        'gemini-3.8-flash': ('1.50', '7.50', '0.15', None),
        'gemini-3.6-flash': ('1.50', '7.50', '0.15', None),
        'gemini-3.5-flash-lite': ('0.30', '2.50', '0.03', None),
        'gemini-3.1-pro-preview': ('2', '12', '0.20', None),
        'gemini-3.1-flash-lite': ('0.25', '1.50', '0.025', None),
        'gemini-3-flash-preview': ('0.50', '3', '0.05', None),
    },
}


def default_price(kind, model):
    name = model.removeprefix('models/') if kind == 'gemini' else model
    rates = RATES.get(kind, {}).get(name)
    if rates is None:
        return None
    input_rate, output_rate, cached_rate, write_rate = rates
    return {
        'currency': 'USD', 'effective_date': '2027-01-01',
        'source': SOURCES[kind], 'input_per_million': input_rate,
        'output_per_million': output_rate, 'cached_per_million': cached_rate,
        'cache_write_per_million': write_rate,
    }


def current_price(connection, provider_id, model):
    row = connection.execute(
        'SELECT value FROM pricing WHERE provider_id=? AND model=?', (provider_id, model)
    ).fetchone()
    if row:
        saved = decode(row[0])
        if Decimal(saved['input_per_million']) <= 0 or Decimal(saved['output_per_million']) <= 0:
            return None
        return saved
    provider = connection.execute('SELECT config FROM providers WHERE id=?', (provider_id,)).fetchone()
    if not provider:
        return None
    default = default_price(decode(provider[0])['kind'], model)
    return {'provider_id': provider_id, 'model': model, **default} if default else None
