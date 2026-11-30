"""The public .env.example lists every external-source variable the package reads (offline, no .env read)."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_PREFIXES = ('INSTAGRAM_', 'META_', 'FACEBOOK_', 'NAVER_DATALAB_', 'YOUTUBE_', 'FOODSAFETY_', 'RSS_')
READ = re.compile(r"""(?:getenv|environ\.get|environ\[|\.get)\(?\s*['"]([A-Z][A-Z0-9_]{3,})['"]""")
DECLARED = re.compile(r'^\s*([A-Z][A-Z0-9_]*)\s*=', re.M)


class EnvTemplateTest(unittest.TestCase):
    def test_every_source_variable_is_declared(self):
        read = set()
        for path in (ROOT / 'food_trends').glob('*.py'):
            read |= {name for name in READ.findall(path.read_text(encoding='utf-8')) if name.startswith(SOURCE_PREFIXES)}
        declared = set(DECLARED.findall((ROOT / '.env.example').read_text(encoding='utf-8')))
        self.assertIn('FOODSAFETY_I1250_KEY', read)  # the scan itself still finds the variables
        self.assertEqual(sorted(read - declared), [])

    def test_template_holds_no_credential_values(self):
        for line in (ROOT / '.env.example').read_text(encoding='utf-8').splitlines():
            key, sep, value = line.partition('=')
            if sep and not key.lstrip().startswith('#') and re.search(r'TOKEN|SECRET|_KEY$|CLIENT_ID', key):
                self.assertEqual(value.strip(), '', key)


if __name__ == '__main__':
    unittest.main()
