"""
Writes static/css/site.css and admin.css from the classes used in the pages. Needs Node, only on the developer's computer.
Run it after using a class that no page had before; a test tells when that was forgotten.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'static' / 'css'
NAMES = ('site', 'admin')


def used_classes():
    """Every class written in a page or a form."""
    words = set()
    for path in [*(ROOT / 'templates').rglob('*.html'), *(ROOT / 'accounts').glob('*.py'), *(ROOT / 'manage_panel').rglob('*.py'),
                 *(ROOT / 'core' / 'templatetags').glob('*.py')]:
        text = re.sub(r'{%.*?%}|{{.*?}}', ' ', path.read_text(encoding='utf-8'), flags=re.S)
        for value in re.findall(r'''class(?:'\s*:\s*'|=\\?")([^"']*)''', text):
            words.update(value.split())
    return words


def without_style():
    """Classes that no stylesheet knows: names for scripts, icons, and mistakes."""
    css = ''.join((OUT / f'{name}.css').read_text(encoding='utf-8') for name in NAMES)
    # A comma in a class name is written as its number: \2c and a space.
    names = re.findall(r'\.((?:\\[0-9a-f]{1,6} |\\.|[\w-])+)', css)
    known = {re.sub(r'\\(.)', r'\1', re.sub(r'\\([0-9a-f]{1,6}) ', lambda m: chr(int(m[1], 16)), name)) for name in names}
    return used_classes() - known


if __name__ == '__main__':
    for name in NAMES:
        subprocess.run(['npx', '--yes', 'tailwindcss@3.4.17', '-c', f'styles/{name}.js', '-i', 'styles/start.css', '-o', f'static/css/{name}.css', '--minify'],
                       cwd=ROOT, check=True, shell=sys.platform == 'win32')
    (ROOT / 'styles' / 'no_style.json').write_text(json.dumps(sorted(without_style()), indent=0, ensure_ascii=False) + '\n', encoding='utf-8')
