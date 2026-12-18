"""Private localhost-only approval surface. No broker endpoints or background executions."""
from html import escape as esc
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import parse_qs,urlsplit
import uuid
import hmac
from pathlib import Path
from .review import connect,run,clock
from .orders import decide,block,resize,candidate
from .ui_helpers import TOKEN,confirm,form
from .view import render,size_page

HOST='127.0.0.1:8921'
STYLE=Path(__file__).with_name('research.css')


class Handler(BaseHTTPRequestHandler):
    def page(self,body,status=200):
        self.send_response(status)
        self.send_header('Content-Type','text/html; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('Referrer-Policy','same-origin')
        self.send_header('Content-Security-Policy',"default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <title>Multi-Strategy Hedge Research · SaiFi Investment Lab</title>
        <style>{STYLE.read_text(encoding='utf-8')}</style></head><body>{body}</body></html>"""
        self.wfile.write(html.encode())

    def problem(self,message,status=409):
        self.page('<main style="max-width:42rem;margin:10vh auto;padding:1.5rem">'
                  '<h1>Review required</h1><p>'+esc(message)+'</p>'
                  '<a href="/">Return to hedge research</a></main>',status)

    def do_GET(self):
        u=urlsplit(self.path)
        if self.headers.get('Host')!=HOST or u.path!='/':return self.send_error(404)
        with connect() as db:self.page(render(db,parse_qs(u.query).get('slot',[''])[0]))

    def do_POST(self):
        if self.headers.get('Host')!=HOST or self.headers.get('Origin')!='http://'+HOST or self.path!='/':return self.send_error(403)
        try:size=int(self.headers.get('Content-Length','0'))
        except ValueError:return self.send_error(400)
        if not 0<size<2048:return self.send_error(400)
        fields={k:v[0] for k,v in parse_qs(self.rfile.read(size).decode()).items()}
        if fields.get('token')!=TOKEN:return self.problem('This page has expired. Reload the saved proposals to continue.',403)
        try:
            with connect() as db:
                action=fields['action']
                if action=='refresh':
                    run(db,uuid.uuid4().hex)
                    self.page(render(db))
                    return
                key=fields['key']
                n=int(fields.get('qty','0'))
                if action=='size':
                    data,c=candidate(db,key)
                    why=block(data,c,clock())
                    i=resize(c,n,preview=True)
                    if i['offset_pct']<1:why='Less than 1% protection. Increase the size or pass.'
                    approval='<p><b>Scenario only · '+esc(why)+'</b></p>' if why else form(dict(key=key,qty=str(n),signature=confirm(key,n)),'<button name="action" value="approve">Approve and book paper fill</button>')
                    self.page(size_page(data,c,i,n,why,approval,key))
                    return
                if action=='approve' and not hmac.compare_digest(fields.get('signature',''),confirm(key,n)):
                    return self.send_error(403)
                self.page(render(db,key.split('/')[0],decide(db,key,n,action)))
        except Exception as e:
            self.problem(str(e) if type(e)==ValueError else 'Refresh and check the decision record before retrying.')
if __name__=='__main__':
    ThreadingHTTPServer(('127.0.0.1',8921),Handler).serve_forever()
