"""TREND-UPGRADE-2 LLM client: an OpenAI-compatible chat-completions client behind a provider registry, with the request 2 §10 guards.

- Providers (PROVIDERS) are data: base URL, the only hosts that may be called, the key's environment variable, extra body
  fields, and what the provider's terms let the output do. NVIDIA NIM (the evaluated GLM model) is the default; Cloudflare
  Workers AI and Groq are registered so a later switch is configuration plus a re-evaluation, not new code. None of them
  needs an account to exist for the service to run: without a key the LLM is simply off.
- Terms scope per provider: EVALUATION_ONLY (the free tier forbids production use: NVIDIA API Trial Terms of Service
  v2025-09-19 §1.2, §1.4 "internal testing and evaluation purposes, not in production", §4.2 Generated Content not made
  available to others), UNREVIEWED (nobody checked yet: treated the same), PUBLIC_USE_PERMITTED. Public use (automatic
  approval in a production deployment, LLM output on public screens) needs PUBLIC_USE_PERMITTED, or the owner's
  LLM_PUBLIC_USE_CONFIRMED=<provider> after buying a subscription or reviewing the terms (public_use_allowed()).
- Only the configured provider's hosts and the two configured models are ever called: never a partner endpoint, never a
  paid fallback. The key is never logged, stored or returned.
- Budgets: LLM_MAX_RPM (default 10) per minute and LLM_DAILY_REQUEST_LIMIT (default 200) per KST day, counted from
  tr_llm_calls (so a restart does not reset them). Over budget the caller keeps the work queued.
- HTTP 429: Retry-After (or 60 s doubling to 30 min) before the next request. Five failed requests in a row open the circuit
  for 30 minutes. The fallback model is tried only when the primary fails (transport, 5xx, 429 or an unparsable reply),
  never in addition to a good primary answer.
- NVIDIA: reasoning is turned off (nvext.max_thinking_tokens=0, which the hosted endpoint accepts for both models, 2026-12-07
  probe). Every provider gets response_format json_schema. Every request is one tr_llm_calls row with tokens and latency.
"""
import json
import os
import re
import socket
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from .trend_store import new_id

KST = timezone(timedelta(hours=9))
USER_AGENT = 'MZFoodTraker/1.0 (food-name classification; server batch)'
TERMS_SCOPES = ('EVALUATION_ONLY', 'UNREVIEWED', 'PUBLIC_USE_PERMITTED')


class Provider:
    """One OpenAI-compatible provider. Adding one is an entry in PROVIDERS plus a terms review recorded in `terms`."""

    def __init__(self, name, base_url, hosts, key_env, terms, terms_ref, primary=None, body=None, account_env=None, model_body=None,
                 daily_limit=200):
        assert terms in TERMS_SCOPES
        self.name, self.base_url, self.hosts, self.key_env = name, base_url, tuple(hosts), key_env
        self.terms, self.terms_ref, self.primary = terms, terms_ref, primary
        self.body, self.account_env, self.daily_limit = dict(body or {}), account_env, daily_limit
        self.model_body = {k: dict(v) for k, v in (model_body or {}).items()}

    def extras(self, model):
        out = json.loads(json.dumps(self.body))
        out.update(json.loads(json.dumps(self.model_body.get(model, {}))))
        return out


PROVIDERS = {
    'nvidia': Provider('nvidia', 'https://integrate.api.nvidia.com/v1', ('integrate.api.nvidia.com',), 'NVIDIA_API_KEY', 'EVALUATION_ONLY',
                       'NVIDIA API Trial Terms of Service v2025-09-19 §1.2·§1.4(내부 시험·평가만, 운영 불가)·§4.2(생성물 제3자 제공 불가)',
                       primary='z-ai/glm-5.3-flash', body={'nvext': {'max_thinking_tokens': 0}}),
    # registered for a later switch; not evaluated, terms not reviewed for public use, no account needed until then.
    # Workers Free: 10,000 neurons a day, then HTTP 429 code 3036 (never billed on the free plan; 2026-12-07 docs). At the
    # judge's measured request size (~3,850 prompt + ~800 completion tokens per 5 candidates) glm-4.7-flash is ~50 neurons a
    # request by the published rates (5,500/36,400 per M tokens), so 120 requests a day keeps ~40% headroom (an estimate,
    # to be replaced by a measurement before any switch).
    'cloudflare': Provider('cloudflare', 'https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1', ('api.cloudflare.com',),
                           'CLOUDFLARE_API_TOKEN', 'UNREVIEWED', 'Cloudflare Workers AI(무료 플랜) — 공개 사용 약관 검토 전',
                           account_env='CLOUDFLARE_ACCOUNT_ID', daily_limit=120,
                           model_body={'@cf/zai-org/glm-4.7-flash': {'chat_template_kwargs': {'enable_thinking': False}},
                                       '@cf/google/gemma-4-26b-a4b-it': {'chat_template_kwargs': {'enable_thinking': False}}}),
    'groq': Provider('groq', 'https://api.groq.com/openai/v1', ('api.groq.com',), 'GROQ_API_KEY', 'UNREVIEWED',
                     'Groq(무료 등급) — 공개 사용 약관 검토 전'),
}


def deployment(environ=None):
    """'isolated-test' only when the environment says so (the trend worker sets it from --store, so a worker on the
    production store is always 'production'); anything else, including nothing, is 'production'."""
    env = os.environ if environ is None else environ
    return 'isolated-test' if str(env.get('TREND_ENVIRONMENT') or '').strip().lower() in ('isolated-test', 'test') else 'production'


def public_use_allowed(environ=None):
    """(allowed, terms) for anything that lets LLM output change what visitors see. An isolated test deployment has no
    visitors; a production deployment needs a provider whose terms permit it (or the owner's recorded confirmation)."""
    terms = LlmConfig(environ).terms()
    return deployment(environ) == 'isolated-test' or terms['public_use'], terms


def llm_output_public(environ=None):
    """TREND_LLM_OUTPUT_PUBLIC=true lets LLM verdicts change the public lists, and only where public use is allowed."""
    env = os.environ if environ is None else environ
    return _truthy(env.get('TREND_LLM_OUTPUT_PUBLIC')) and public_use_allowed(env)[0]


class LlmUnavailable(Exception):
    def __init__(self, kind, detail=''):
        super().__init__(kind)
        self.kind, self.detail = kind, detail


def _truthy(v):
    return str(v or '').strip().lower() == 'true'


class LlmConfig:
    def __init__(self, environ=None):
        env = os.environ if environ is None else environ
        self.enabled = _truthy(env.get('LLM_ENABLED'))
        self.provider = (env.get('LLM_PROVIDER') or 'nvidia').strip().lower()
        self.spec = PROVIDERS.get(self.provider)
        account = (env.get(self.spec.account_env) or '').strip() if self.spec and self.spec.account_env else ''
        self._account = account
        default_url = self.spec.base_url.replace('{account}', account) if self.spec else ''
        self.base_url = (env.get('LLM_BASE_URL') or default_url).strip().rstrip('/')
        self.primary = (env.get('LLM_PRIMARY_MODEL') or (self.spec.primary if self.spec else None) or '').strip()
        self.fallback = (env.get('LLM_FALLBACK_MODEL') or '').strip() or None
        self.temperature = float(env.get('LLM_TEMPERATURE') or 0)
        self.max_tokens = int(env.get('LLM_MAX_TOKENS') or 1500)
        self.max_rpm = int(env.get('LLM_MAX_RPM') or 10)
        self.daily_limit = int(env.get('LLM_DAILY_REQUEST_LIMIT') or (self.spec.daily_limit if self.spec else 200))
        self.timeout = float(env.get('LLM_TIMEOUT_SECONDS') or 90)
        self._key = (env.get(self.spec.key_env) or '').strip() if self.spec else ''
        self._confirmed = (env.get('LLM_PUBLIC_USE_CONFIRMED') or '').strip().lower() == self.provider

    @property
    def configured(self):
        return bool(self._key)

    def problems(self):
        out = []
        if self.spec is None:
            return ['PROVIDER_NOT_SUPPORTED']
        parts = urlsplit(self.base_url)
        if parts.scheme != 'https' or parts.hostname not in self.spec.hosts:
            out.append('BASE_URL_NOT_ALLOWED')
        if self.spec.account_env and not re.fullmatch(r'[0-9a-f]{32}', self._account):
            out.append('ACCOUNT_MISSING')
        if not self._key:
            out.append('KEY_MISSING')
        if not self.primary:
            out.append('MODEL_MISSING')
        if not 0 <= self.temperature <= 0.3:
            out.append('TEMPERATURE_OUT_OF_RANGE')
        if not 1 <= self.max_rpm <= 40 or not 1 <= self.daily_limit <= 5000:
            out.append('BUDGET_OUT_OF_RANGE')
        return out

    def terms(self):
        scope = self.spec.terms if self.spec else 'UNREVIEWED'
        return {'provider': self.provider, 'scope': scope, 'reference': self.spec.terms_ref if self.spec else '',
                'owner_confirmed_public_use': self._confirmed, 'public_use': scope == 'PUBLIC_USE_PERMITTED' or self._confirmed}

    def public(self):
        """For the admin screen and reports: never the key or the account id, only whether they are set."""
        base = self.base_url.replace(self._account, '<account>') if self._account else self.base_url
        return {'enabled': self.enabled, 'provider': self.provider, 'base_url': base, 'primary_model': self.primary,
                'fallback_model': self.fallback, 'temperature': self.temperature, 'max_tokens': self.max_tokens, 'max_rpm': self.max_rpm,
                'daily_request_limit': self.daily_limit, 'key_configured': self.configured, 'problems': self.problems(), 'terms': self.terms()}


def http_transport(url, body, headers, timeout):
    """(status, text, headers). Network problems raise LlmUnavailable."""
    req = urllib.request.Request(url, data=json.dumps(body).encode('utf-8'), method='POST', headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(4_000_000).decode('utf-8', 'replace'), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(20000).decode('utf-8', 'replace'), dict(e.headers or {})
    except (socket.timeout, TimeoutError):
        raise LlmUnavailable('TIMEOUT') from None
    except (urllib.error.URLError, OSError) as e:
        raise LlmUnavailable('NETWORK', type(e).__name__) from None


class LlmClient:
    def __init__(self, store, config=None, transport=None, sleep=time.sleep, clock=None):
        self.store, self.config = store, config or LlmConfig()
        self.transport = transport or http_transport
        self.sleep = sleep
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.cooldown_until = None

    # budgets, circuit -------------------------------------------------------------------------------------------

    def usage(self, now=None):
        now = now or self.clock()
        day_start = datetime.combine(now.astimezone(KST).date(), datetime.min.time(), KST)
        with self.store.tx() as t:
            rows = t.rows("SELECT model, status, started_at, prompt_tokens, completion_tokens, reasoning_tokens, latency_ms, purpose "
                          "FROM tr_llm_calls WHERE started_at>=:b_s", {'b_s': day_start - timedelta(days=6)}, 'tr_llm_calls')
            recent = t.rows('SELECT status, started_at FROM tr_llm_calls ORDER BY started_at DESC' + t.limit(5), table='tr_llm_calls')
        today = [r for r in rows if r['started_at'] >= day_start]
        by_model = {}
        for r in rows:
            m = by_model.setdefault(r['model'], {'requests_7d': 0, 'failed_7d': 0, 'prompt_tokens_7d': 0, 'completion_tokens_7d': 0,
                                                 'latency_ms_sum': 0, 'requests_today': 0})
            m['requests_7d'] += 1
            m['failed_7d'] += r['status'] != 'SUCCEEDED'
            m['prompt_tokens_7d'] += r['prompt_tokens'] or 0
            m['completion_tokens_7d'] += r['completion_tokens'] or 0
            m['latency_ms_sum'] += r['latency_ms'] or 0
            m['requests_today'] += r['started_at'] >= day_start
        for m in by_model.values():
            m['error_rate_7d'] = round(m['failed_7d'] / m['requests_7d'], 3) if m['requests_7d'] else None
            m['mean_latency_ms'] = round(m.pop('latency_ms_sum') / m['requests_7d']) if m['requests_7d'] else None
        last_minute = sum(1 for r in rows if r['started_at'] >= now - timedelta(seconds=60))
        circuit_open = len(recent) == 5 and all(r['status'] != 'SUCCEEDED' for r in recent) and \
            recent[0]['started_at'] >= now - timedelta(minutes=30)
        return {'requests_today': len(today), 'daily_limit': self.config.daily_limit, 'last_minute': last_minute,
                'max_rpm': self.config.max_rpm, 'circuit_open': circuit_open, 'by_model': by_model,
                'cooldown_until': self.cooldown_until.isoformat() if self.cooldown_until else None}

    def _admit(self):
        if not self.config.enabled:
            raise LlmUnavailable('DISABLED')
        problems = self.config.problems()
        if problems:
            raise LlmUnavailable('CONFIG', ','.join(problems))
        now = self.clock()
        if self.cooldown_until and now < self.cooldown_until:
            raise LlmUnavailable('RATE_LIMITED', 'cooldown')
        u = self.usage(now)
        if u['requests_today'] >= self.config.daily_limit:
            raise LlmUnavailable('BUDGET', 'daily')
        if u['circuit_open']:
            raise LlmUnavailable('CIRCUIT_OPEN')
        if u['last_minute'] >= self.config.max_rpm:
            self.sleep(61.0 / self.config.max_rpm * 2)
            if self.usage()['last_minute'] >= self.config.max_rpm:
                raise LlmUnavailable('RATE_LIMITED', 'rpm')

    # one request ------------------------------------------------------------------------------------------------

    def _record(self, row):
        with self.store.tx() as t:
            t.insert('tr_llm_calls', row)

    def _once(self, model, messages, schema, purpose, candidates, prompt_version, fallback_of=None):
        body = {'model': model, 'messages': messages, 'temperature': self.config.temperature, 'max_tokens': self.config.max_tokens,
                'response_format': {'type': 'json_schema', 'json_schema': {'name': 'food_judgements', 'schema': schema, 'strict': True}}}
        body.update(self.config.spec.extras(model))   # provider and model extras (reasoning off)
        headers = {'Authorization': 'Bearer ' + self.config._key, 'Content-Type': 'application/json', 'Accept': 'application/json',
                   'User-Agent': USER_AGENT}
        call_id, started = new_id('LLMC'), self.clock()
        row = dict(call_id=call_id, purpose=purpose, provider=self.config.provider, model=model, started_at=started, finished_at=None,
                   latency_ms=None, status='NETWORK', http_status=None, prompt_tokens=None, completion_tokens=None, reasoning_tokens=None,
                   candidates=candidates, valid_items=0, error_kind=None, fallback_of=fallback_of, prompt_version=prompt_version)
        t0 = time.monotonic()
        try:
            status, text, resp_headers = self.transport(self.config.base_url + '/chat/completions', body, headers, self.config.timeout)
        except LlmUnavailable as e:
            row.update(status='TIMEOUT' if e.kind == 'TIMEOUT' else 'NETWORK', error_kind=e.kind, finished_at=self.clock(),
                       latency_ms=int((time.monotonic() - t0) * 1000))
            self._record(row)
            return None, row
        row.update(http_status=status, finished_at=self.clock(), latency_ms=int((time.monotonic() - t0) * 1000))
        if status == 429:
            retry = resp_headers.get('Retry-After') or resp_headers.get('retry-after')
            wait = float(retry) if retry and str(retry).replace('.', '', 1).isdigit() else 60.0
            self.cooldown_until = self.clock() + timedelta(seconds=min(1800.0, wait))
            row.update(status='RATE_LIMITED', error_kind='HTTP_429')
            self._record(row)
            return None, row
        if status != 200:
            row.update(status='HTTP_ERROR', error_kind='HTTP_%d' % status)
            self._record(row)
            return None, row
        try:
            data = json.loads(text)
            choice = data['choices'][0]
            usage = data.get('usage') or {}
            row.update(prompt_tokens=usage.get('prompt_tokens'), completion_tokens=usage.get('completion_tokens'),
                       reasoning_tokens=(usage.get('completion_tokens_details') or {}).get('reasoning_tokens'))
            content = choice['message'].get('content') or ''
            if choice.get('finish_reason') == 'length':
                raise ValueError('truncated')
            parsed = json.loads(content)
        except (ValueError, KeyError, IndexError, TypeError) as e:
            row.update(status='INVALID_RESPONSE', error_kind='TRUNCATED' if str(e) == 'truncated' else 'UNPARSABLE')
            self._record(row)
            return None, row
        row['status'] = 'SUCCEEDED'
        return parsed, row

    def complete(self, messages, schema, *, purpose='PIPELINE', candidates=1, prompt_version='', validate=None):
        """(parsed, call_row). validate(parsed) -> number of valid items (0 = treat as a failed primary answer)."""
        self._admit()
        parsed, row = self._once(self.config.primary, messages, schema, purpose, candidates, prompt_version)
        if parsed is not None:
            row['valid_items'] = validate(parsed) if validate else candidates
            self._record(row)
            if row['valid_items'] > 0 or not self.config.fallback:
                return parsed, row
        if not self.config.fallback or row['status'] == 'RATE_LIMITED' and self.cooldown_until:
            raise LlmUnavailable(row['status'], row.get('error_kind') or '')
        # the primary failed: one request to the fallback model (never both on a good answer)
        self._admit()
        parsed2, row2 = self._once(self.config.fallback, messages, schema, purpose, candidates, prompt_version, fallback_of=row['call_id'])
        if parsed2 is None:
            raise LlmUnavailable(row2['status'], row2.get('error_kind') or '')
        row2['valid_items'] = validate(parsed2) if validate else candidates
        self._record(row2)
        return parsed2, row2
