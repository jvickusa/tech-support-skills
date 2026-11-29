from html import escape
from html.parser import HTMLParser
from pathlib import Path
import re
import unittest

ASSETS = Path(__file__).resolve().parents[1] / 'skills/internet-diagnostics/assets'


class ReportParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []
        self.links = []
        self.ids = set()
        self.policies = []
        self.resources = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.append(tag)
        if 'id' in attrs:
            self.ids.add(attrs['id'])
        if tag == 'a':
            self.links.append(attrs.get('href', ''))
        if 'src' in attrs:
            self.resources.append(attrs['src'])
        if tag == 'link':
            self.resources.append(attrs.get('href', ''))
        if tag == 'meta' and attrs.get('http-equiv', '').lower() == 'content-security-policy':
            self.policies.append(attrs['content'])
        if any(key.startswith('on') for key in attrs):
            raise AssertionError('Report cannot have executable event attributes')


class ReportTests(unittest.TestCase):
    def test_static_offline_html(self):
        paths = [ASSETS / name for name in ['report.html', 'report-example.html']]
        paths += [ASSETS.parent.parent / skill / 'assets/report.html'
                  for skill in ['game-diagnostic', 'game-optimizer']]
        for path in paths:
            text = path.read_text(encoding='utf-8')
            parsed = ReportParser()
            parsed.feed(text)
            self.assertFalse(set(parsed.tags) & {'script', 'iframe', 'object', 'embed', 'form'})
            self.assertFalse(parsed.resources)
            self.assertEqual(parsed.tags.count('h1'), 1)
            self.assertIn("default-src 'none'", parsed.policies[0])
            self.assertIn("font-src data:", parsed.policies[0])
            self.assertNotIn('@import', text)
            self.assertTrue(all(url.startswith('data:font/woff2;base64,') for url in re.findall(r'url\((.*?)\)', text)))
            self.assertIn('SIL OPEN FONT LICENSE', text)
            for link in parsed.links:
                if link.startswith('#'):
                    self.assertIn(link[1:], parsed.ids)
                else:
                    self.assertTrue(link.startswith('https://'))

    def test_preview_has_no_template_markers(self):
        for name in ['report-example.html', 'report-example.md']:
            text = (ASSETS / name).read_text(encoding='utf-8')
            self.assertNotRegex(text, r'\{\{[^}]+\}\}')
            self.assertIn('fictional readings', text)

    def test_disk_cleanup_report_is_offline_and_escapes_text_slots(self):
        assets = ASSETS.parent.parent / 'disk-cleanup/assets'
        template = (assets / 'report.html').read_text(encoding='utf-8')
        example = (assets / 'report-example.html').read_text(encoding='utf-8')
        markdown = (assets / 'report-example.md').read_text(encoding='utf-8')
        hostile = """</p><img src="https://invalid.example/"><script>alert('test')</script>&"""
        simulated = re.sub(r'\{\{[a-z_]+\}\}', lambda _: escape(hostile), template)
        self.assertIn('&lt;script&gt;', simulated)
        for text in [example, simulated]:
            parsed = ReportParser()
            parsed.feed(text)
            self.assertFalse(set(parsed.tags) & {'script', 'iframe', 'object', 'embed', 'form', 'img'})
            self.assertFalse(parsed.resources)
            self.assertFalse(parsed.links)
            self.assertEqual(parsed.tags.count('h1'), 1)
            self.assertIn("default-src 'none'", parsed.policies[0])
            self.assertNotRegex(text, r'@import|url\(')
        for text in [example, markdown]:
            self.assertIn('fictional readings', text)
            self.assertNotRegex(text, r'\{\{[^}]+\}\}|(?:/home/|C:\\Users|/Users/|volume_id|scope_id)')

    def test_disk_cleanup_package_has_local_references(self):
        skill = ASSETS.parent.parent / 'disk-cleanup'
        self.assertIn('MIT License', (skill / 'LICENSE').read_text(encoding='utf-8'))
        self.assertTrue((skill / 'scripts/storage.py').is_file())
        self.assertIn('\nname: disk-cleanup\n', (skill / 'SKILL.md').read_text(encoding='utf-8'))
        for source in [skill / 'SKILL.md', *skill.glob('references/*.md')]:
            for url in re.findall(r'\]\(([^)]+)\)', source.read_text(encoding='utf-8')):
                if not url.startswith('https://'):
                    self.assertTrue((source.parent / url).is_file(), (source.name, url))


if __name__ == '__main__':
    unittest.main()
