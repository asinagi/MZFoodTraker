"""VM-DEPLOY-1: the compose stack's exposure, the import check and the shell scripts' guards (no Docker needed)."""
import json
import re
import tempfile
import unittest
from pathlib import Path

from deploy.vm import verify_import
from deploy.app import make_variables, supervisor

ROOT = Path(__file__).resolve().parents[1]
VM = ROOT / 'deploy' / 'vm'
APPROVAL = {'schema': 'MZ_APP', 'approved_by': 'owner', 'approved_at': '2026-11-08T00:00:00+00:00',
            'gates': {'G-OPS-1': 'backup', 'G-OPS-2': 'stopped', 'G-OPS-3': 'path', 'G-OPS-6': 'cutover'}}


def services(text):
    """{service: block text} of the compose file (top-level 'services:' children, two-space indent)."""
    body = text.split('\nservices:\n', 1)[1].split('\nnetworks:\n', 1)[0]
    blocks, name = {}, None
    for line in body.splitlines():
        match = re.match(r'^  ([a-z]+):$', line)
        if match:
            name = match.group(1)
            blocks[name] = []
        elif name:
            blocks[name].append(line)
    return {k: '\n'.join(v) for k, v in blocks.items()}


class ComposeTests(unittest.TestCase):
    def setUp(self):
        self.text = (VM / 'compose.yaml').read_text(encoding='utf-8')
        self.services = services(self.text)

    def test_only_the_reverse_proxy_publishes_ports(self):
        self.assertEqual(set(self.services), {'oracle', 'app', 'caddy', 'trend'})
        self.assertNotIn('ports:', self.services['oracle'])
        self.assertNotIn('ports:', self.services['app'])
        self.assertNotIn('ports:', self.services['trend'])
        self.assertNotIn('1521', self.text.replace('oracle:1521/FREEPDB1', ''))  # the DSN inside the network only
        self.assertRegex(self.services['caddy'], r'"\$\{MZ_HTTP_PORT:-80\}:80"')
        self.assertRegex(self.services['caddy'], r'"\$\{MZ_HTTPS_PORT:-443\}:443"')

    def test_app_waits_for_a_healthy_database_and_the_database_volume_is_named_by_setting(self):
        self.assertIn('condition: service_healthy', self.services['app'])
        # TREND-UPGRADE worker: same image, own capped resources, never builds or pulls on its own
        trend = self.services['trend']
        self.assertIn('condition: service_healthy', trend)
        self.assertIn('image: mzfoodtraker-app:local', trend)
        self.assertIn('pull_policy: never', trend)
        self.assertRegex(trend, r'mem_limit: \$\{MZ_TREND_MEMORY:-1536m\}')   # 1.5 GiB since 2026-12-09 (worker memory)
        self.assertIn('name: ${MZ_ORACLE_VOLUME:-mzfoodtraker_oracle-data}', self.text)

    def test_database_network_is_internal_and_every_service_restarts_with_capped_logs(self):
        self.assertRegex(self.text, r'(?m)^  internal:\n    internal: true$')
        self.assertIn('networks: [internal]', self.services['oracle'])
        self.assertIn('networks: [edge]', self.services['caddy'])
        for name, block in self.services.items():
            self.assertIn('restart: unless-stopped', block, name)
            self.assertIn('logging: *logging', block, name)
        self.assertIn('max-size: "10m"', self.text)

    def test_secrets_come_from_files_outside_the_repository(self):
        self.assertIn('${ORACLE_PWD:?', self.services['oracle'])
        self.assertIn('/etc/mzfoodtraker/app.env', self.services['app'])
        self.assertNotRegex(self.text, r'(?i)(password|token|secret|key)\s*[:=]\s*["\']?[A-Za-z0-9]{8,}')
        self.assertIn('header_up X-Real-IP {remote_host}', (VM / 'Caddyfile').read_text(encoding='utf-8'))


class ScriptTests(unittest.TestCase):
    def read(self, name):
        return (VM / name).read_text(encoding='utf-8')

    def test_scripts_are_strict_lf_and_never_wipe_data(self):
        for name in ('mz', 'bootstrap.sh', 'import.sh', 'verify.sh', 'backup.sh', 'update.sh', 'export-local.sh', 'audit_gcp.sh'):
            data = (VM / name).read_bytes()
            self.assertNotIn(b'\r', data, name)  # bash on the server would choke on CRLF
            self.assertIn('set -euo pipefail', data.decode('utf-8'), name)
            for forbidden in ('down -v', 'volume rm', 'DROP USER', 'drop user', 'reset_target_schema', 'table_exists_action'):
                self.assertNotIn(forbidden, data.decode('utf-8'), '%s: %s' % (name, forbidden))

    def test_import_refuses_an_existing_schema_turns_archiving_off_and_verifies(self):
        text = self.read('import.sh')
        self.assertLess(text.index('alter database noarchivelog'), text.index('impdp'))
        refuse = text.index("select count(*) from dba_users where username='MZ_APP'")
        self.assertLess(refuse, text.index('impdp'))
        self.assertIn('exit 3', text)
        self.assertTrue(text.rstrip().endswith('exec bash "$HERE/verify.sh" "$SOURCE_SNAPSHOT"'))

    def test_bootstrap_opens_only_web_ports_and_keeps_ssh_key_only(self):
        text = self.read('bootstrap.sh')
        self.assertEqual(sorted(set(re.findall(r'for port in ([0-9 ]+); do', text))), ['80 443'])
        self.assertIn('PasswordAuthentication no', text)
        self.assertIn('PermitRootLogin no', text)
        self.assertNotIn('1521', text.split('# Host firewall', 1)[1].split('done', 1)[0].replace('1521 and the app ports stay closed', ''))

    def test_audit_reads_only_and_writes_no_secret(self):
        text = self.read('audit_db.py')
        self.assertEqual(text.count('SET TRANSACTION READ ONLY'), 1)
        self.assertIn('report = analyse(posts', text)  # the analysis only: never discovery.run, which submits candidates
        for verb in ('INSERT', 'UPDATE ', 'DELETE', 'MERGE', 'commit(', 'submit_', '.write('):
            self.assertNotIn(verb, text.split('def main', 1)[0], verb)
        self.assertNotIn("'caption'", text)
        token = text.split('def instagram_token', 1)[1].split('def main', 1)[0]
        self.assertNotIn("'token':", token.split('return', 1)[1])  # expiry and scopes only
        shell = self.read('audit_gcp.sh')
        self.assertNotIn('app.env', shell)
        self.assertIn("d.pop('items', None)", shell)

    def test_update_rolls_back_when_unhealthy(self):
        text = self.read('update.sh')
        self.assertIn('deploy "$PREVIOUS"', text)
        self.assertIn('MZ_UPDATE_COPY', text)  # runs from a copy: the checkout replaces the script itself


class VerifyImportTests(unittest.TestCase):
    def snapshot(self):
        return {'schema': 'MZ_APP', 'tables': {'FOODS': {'rows': 2, 'columns': {'ID': 1}}},
                'objects': {'TABLE FOODS': {'status': 'VALID', 'last_ddl_time': '2026-11-07 15:38:27'}},
                'privileges': {'system': ['CREATE SESSION', 'CREATE TABLE'], 'roles': []}}

    def test_ddl_times_may_differ_but_data_objects_and_privileges_may_not(self):
        source, imported = self.snapshot(), self.snapshot()
        imported['objects']['TABLE FOODS']['last_ddl_time'] = '2026-12-01 07:04:37'
        self.assertEqual(verify_import.differences(source, imported), [])
        changed = json.loads(json.dumps(imported))
        changed['tables']['FOODS']['rows'] = 1
        changed['objects']['TABLE FOODS']['status'] = 'INVALID'
        changed['privileges']['roles'] = ['DBA']
        self.assertEqual(verify_import.differences(source, changed), ['table FOODS', 'object TABLE FOODS', 'privileges'])
        missing = json.loads(json.dumps(imported))
        missing['objects'] = {}
        self.assertEqual(verify_import.differences(source, missing), ['object TABLE FOODS'])


class EnvFileTests(unittest.TestCase):
    def test_quoted_json_from_an_env_file_is_accepted(self):
        quoted = make_variables.render({'ORACLE_PRODUCTION_APPROVAL_JSON': make_variables.compact(APPROVAL)}).split('=', 1)[1].strip()
        self.assertTrue(quoted.startswith("'"))
        self.assertEqual(json.loads(supervisor.unquote(quoted)), APPROVAL)
        with tempfile.TemporaryDirectory() as temp:
            path = supervisor.write_approval({'ORACLE_PRODUCTION_APPROVAL_JSON': quoted}, Path(temp) / 'a.json')
            self.assertEqual(json.loads(path.read_text(encoding='utf-8')), APPROVAL)
            with self.assertRaises(supervisor.ConfigError):
                supervisor.write_approval({}, Path(temp) / 'b.json')

    def test_oci_app_env_has_no_address_or_port_and_is_written_with_lf(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'data' / 'oracle-prod').mkdir(parents=True)
            (root / 'data' / 'ops-prod').mkdir(parents=True)
            (root / 'data' / 'oracle-prod' / 'approval.json').write_text(json.dumps(APPROVAL), encoding='utf-8')
            (root / 'data' / 'oracle-prod' / 'oracle-prod.env').write_text(
                'ORACLE_DSN=localhost:1521/FREEPDB1\nORACLE_USER=MZ_APP\nORACLE_PASSWORD=pw-local\nORACLE_PRODUCTION_SCHEMA=MZ_APP\n'
                'ORACLE_PRODUCTION_APPROVAL=%s\n' % (root / 'data' / 'oracle-prod' / 'approval.json'), encoding='utf-8')
            (root / 'data' / 'ops-prod' / 'registry.json').write_text('[]', encoding='utf-8')
            (root / '.env').write_text('FOODSAFETY_API_KEY=k1\n', encoding='utf-8')
            values = make_variables.build(root, public_host='34-64-236-178.sslip.io')
            self.assertNotIn('ORACLE_DSN', values)
            self.assertNotIn('PORT', values)
            self.assertEqual((values['ORACLE_PASSWORD'], values['MZ_PUBLIC_HOSTS'], values['MZ_COLLECTION_MODE']),
                             ('pw-local', '34-64-236-178.sslip.io', 'off'))
            out = root / 'app.env'
            self.assertEqual(make_variables.main(['--root', str(root), '--output', str(out)]), 0)
            self.assertNotIn(b'\r', out.read_bytes())


if __name__ == '__main__':
    unittest.main()
