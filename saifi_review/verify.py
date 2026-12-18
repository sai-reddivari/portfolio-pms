"""Check the review edition's manifest, internal links and guide before review."""
import json
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from pypdf import PdfReader

root = Path(__file__).resolve().parents[1] / 'output' / 'saifi-review'
folder = root / 'site'
assets = json.loads((root/'manifest.json').read_text())['assets']
links, anchors = [], set()


class Links(HTMLParser):
    def handle_starttag(self, tag, attrs):
        data = dict(attrs)
        if 'href' in data:
            links.append((self.filename,data['href']))
        if tag=='article' and 'data-view' in data:
            anchors.add((self.filename,data['data-view']))
        if 'id' in data:
            anchors.add((self.filename,data['id']))


for name, checksum in assets.items():
    file = folder/name
    assert sha256(file.read_bytes()).hexdigest() == checksum, name
    if file.suffix == '.html':
        parser = Links()
        parser.filename = name
        parser.feed(file.read_text())
        parser.close()
internal = 0
for origin, href in links:
    url = urlsplit(href)
    if url.scheme in {'https','mailto'}:
        continue
    assert not url.scheme and not url.netloc
    filename = url.path or origin
    assert filename in assets, (origin,href)
    internal += 1
    if not url.fragment or '=' in url.fragment:
        continue
    if filename == 'desk.html' and url.fragment in {'positions','orders','ideas','friday'}:
        continue
    assert (filename,url.fragment) in anchors, (origin,href)
doc=PdfReader(folder/'technical-guide.pdf')
assert len(doc.pages)==1 and len(doc.pages[0]['/Annots'])==5
assert 'keep access details' in doc.pages[0].extract_text()
print(len(assets),'verified assets,',internal,'internal link destinations checked. One-page guide retains five links.')
