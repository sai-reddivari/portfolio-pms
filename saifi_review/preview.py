"""Serve only the manifest-listed files of this local review, never the workspace."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from mimetypes import guess_type
from pathlib import Path
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parents[1]/'output'/'saifi-review'
NAMES={k for k in json.loads((ROOT/'manifest.json').read_text())['assets'] if not k.startswith('_') and k==Path(k).name}


class Preview(BaseHTTPRequestHandler):
    def do_GET(self):
        key=urlsplit(self.path).path.lstrip('/') or 'index.html'
        if key+'.html' in NAMES:
            key+='.html'
        if key not in NAMES:
            self.send_error(404)
            return
        data=(ROOT/'site'/key).read_bytes()
        self.send_response(200)
        self.send_header('Content-Type',guess_type(key)[0] or 'application/octet-stream')
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Security-Policy',"connect-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.end_headers()
        if self.command!='HEAD':
            self.wfile.write(data)
    do_HEAD=do_GET

    def log_message(self,*args):
        pass


if __name__=='__main__':
    with ThreadingHTTPServer(('127.0.0.1',8918),Preview) as app:
        print('http://127.0.0.1:8918/',flush=True)
        app.serve_forever()
