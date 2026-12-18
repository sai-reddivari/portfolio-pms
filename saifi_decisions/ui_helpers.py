"""Formatting and request signatures for the local investor interface."""
from decimal import Decimal as D
from html import escape as esc
import secrets
import hmac

TOKEN=secrets.token_urlsafe(32)

def usd(value):
    amount = D(str(value))
    return ('−' if amount < 0 else '') + f'${abs(amount):,.2f}'

def confirm(key,n):
    return hmac.digest(TOKEN.encode(),f'{key}:{n}'.encode(),'sha256').hex()

def form(fields,body):
    return '<form method="post" action="/">'+''.join(f'<input type="hidden" name="{k}" value="{esc(v)}">' for k,v in dict(fields,token=TOKEN).items())+body+'</form>'
