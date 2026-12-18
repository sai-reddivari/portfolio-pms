"""Replace the sharing paragraph in the versioned guide, preserving its original links."""
from io import BytesIO
import re

from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject
from reportlab.pdfgen.canvas import Canvas


def update(data):
    writer = PdfWriter()
    page = writer.add_page(PdfReader(BytesIO(data)).pages[0])
    old = page.get_contents().get_data()
    # Remove precisely the original three text runs, leaving the tagged footer and email.
    tag = b'/NonStruct <</MCID 44 >>BDC'
    begin = old.index(tag) + len(tag)
    end = old.index(b'EMC', begin)
    assert old[begin:end].count(b' Tm') == 3 and b'906 Tm' in old[begin:end]
    body = DecodedStreamObject()
    body.set_data(old[:begin] + b'\n' + old[end:])
    page.replace_contents(body)
    layer = BytesIO()
    c = Canvas(layer, pagesize=(612,792), invariant=True)
    c.setFillColorRGB(.094,.161,.271)
    c.setFont("Helvetica",10)
    for i, line in enumerate((
        "This private edition uses simulated trades and dated market inputs. The demonstration scenarios run in your browser.",
        "Please keep access details and materials private. Third-party market data remains subject to each provider's terms.",
        "Access to this edition grants no permission to copy or redistribute that data.",
    )):
        assert c.stringWidth(line, "Helvetica", 10) < 535
        c.drawString(39.5, 89.25 - i*12.75, line)
    c.save()
    page.merge_page(PdfReader(layer).pages[0])
    result = BytesIO()
    writer.write(result)
    text = PdfReader(BytesIO(result.getvalue())).pages[0].extract_text()
    assert 'welcome to share' not in text and 'This private edition' in text
    return result.getvalue()
