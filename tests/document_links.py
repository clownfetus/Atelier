# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Offline check for local links and images in the checkout's documentation."""
from html import unescape
from html.parser import HTMLParser
from pathlib import PurePosixPath
import posixpath
import re
import subprocess
from urllib.parse import unquote, urlsplit


class _HTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.ids = set()

    def handle_starttag(self, tag, attrs):
        line = self.getpos()[0]
        for key, value in attrs:
            if not value:
                continue
            if key == 'id' or tag == 'a' and key == 'name':
                self.ids.add(value)
            if key in ('src', 'href', 'poster'):
                self.links.append((line, value))
            if key == 'srcset':
                for source in re.split(r',\s+', value):
                    if source.strip():
                        self.links.append((line, source.split()[0]))


_LINK = re.compile(r'(?:\]\(\s*|^\s{0,3}\[[^\]]+\]:\s*)(?:<([^>]+)>|((?:[^\s()]|\([^()\s]*\))+))')


def _document(path):
    html = _HTML()
    text = path.read_text(encoding='utf-8-sig')
    if path.suffix.lower() == '.md':
        fence = None
        lines = []
        for number, line in enumerate(text.splitlines(), 1):
            marker = re.match(r'^\s*(`{3,}|~{3,})', line)
            if fence or marker:
                if not fence:
                    fence = marker.group(1)
                elif marker and marker.group(1).startswith(fence) and not line[marker.end():].strip():
                    fence = None
                lines.append('')
                continue
            content = re.sub(r'`[^`]+`', '', line)
            for link in _LINK.finditer(content):
                html.links.append((number, unescape(link[1] or link[2])))
            lines.append(content)
            heading = re.match(r'^\s{0,3}#{1,6}\s+(.+)', line)
            if heading:
                title = re.sub(r'\[([^\]]+)\]\([^)]*\)', r'\1', heading[1])
                title = unescape(re.sub(r'<[^>]*>', '', title)).strip().lower()
                slug = re.sub(r'[^\w -]', '', title).replace(' ', '-')
                identifier, duplicate = slug, 0
                while identifier in html.ids:
                    duplicate += 1
                    identifier = f'{slug}-{duplicate}'
                html.ids.add(identifier)
        text = '\n'.join(lines)
    html.feed(text)
    html.close()
    return html


def verify_links(root, required):
    # Exported skill-only trees may lack Git. Keep checking their entry points.
    tracked = (root / '.git').exists()
    files = set()
    if tracked:
        raw = subprocess.check_output(['git', 'ls-files', '-z'], cwd=root)
        files = set(raw.decode('utf-8').rstrip('\0').split('\0'))
    directories = {parent.as_posix() for f in files for parent in PurePosixPath(f).parents}
    paths = {path.relative_to(root).as_posix() for path in required}
    paths.update(f for f in files if f.lower().endswith(('.md', '.html', '.htm')))
    docs = {f: _document(root / f) for f in sorted(paths)}
    failures = []
    count = 0
    for source, document in list(docs.items()):
        for number, link in document.links:
            url = urlsplit(link)
            if url.netloc or url.scheme:
                continue
            name, fragment = unquote(url.path), unquote(url.fragment)
            if source == 'gui/index.html':
                if name.startswith('/api/'):
                    continue  # Dynamic responses, e.g. the extension ZIP.
                if name.startswith('/static/'):
                    name = '/gui/' + name.removeprefix('/static/')
            target = posixpath.normpath(posixpath.join(posixpath.dirname(source), name)).lstrip('/') if name else source
            count += 1
            if ((tracked and target not in files and target not in directories)
                    or not (root / target).resolve().is_relative_to(root) or not (root / target).exists()):
                failures.append(f'{source}:{number} missing local target {link}')
            elif fragment and target.lower().endswith(('.md', '.html', '.htm')):
                if target not in docs:
                    docs[target] = _document(root / target)
                if fragment not in docs[target].ids:
                    failures.append(f'{source}:{number} missing section {link}')
    assert not failures, '\n'.join(failures)
    print(f'PASS {count} local links across {len(docs)} Markdown and HTML files')
