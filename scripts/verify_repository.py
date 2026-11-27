"""Check the portable catalog without accessing private build files or credentials."""
from pathlib import Path
import json
import re

root = Path(__file__).resolve().parent.parent
catalog = json.loads((root / 'catalog.json').read_text())
for item in catalog['items']:
    for page in item['pages']:
        assert (root / 'examples' / item['id'] / page['preview']).is_file()
assert sum(item['page_count'] for item in catalog['items']) == catalog['pages']
for file in root.rglob('*'):
    if not file.is_file() or '.git' in file.parts:
        continue
    assert file.suffix not in {'.pptx', '.zip', '.png'}, 'Large originals belong in release assets'
    if file.suffix in {'.md', '.json', '.yaml', '.py', '.txt'}:
        text = file.read_text()
        assert not re.search(r'/(?:Users|home)/[A-Za-z0-9_.-]+/', text), file
        assert not re.search(r'wxid_[A-Za-z0-9]+|gh[pousr]_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9_-]{25,}', text), file
        assert not re.search(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', text), file
for file in (root / 'skills' / 'creative-image-ppt').rglob('*'):
    if file.is_file():
        assert file.suffix in {'.md', '.yaml', '.py'}, 'Skill must remain text-only'
print(json.dumps({'status': 'passed', 'cases': catalog['cases'], 'previews': catalog['pages']}, ensure_ascii=False))
