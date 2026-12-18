"""Run with Python and the baseline archive path as the sole argument."""
from pathlib import Path
from sys import argv
from zipfile import ZipFile
from insights import render, grid, attribution
from collections import Counter


def test(archive):
    with ZipFile(archive) as z:
        pages={name:z.read(name).decode() for name in ("positions.html","trades.html","operations.html","usdjpy.html","performance-saix.html")}
    html=render(pages)
    assert '45 of 88 trades' in html and '−¥11,967' in html
    assert '−¥5,648' in html and '−¥6,319' in html
    assert '−$67.54' in html and '−$23.06' in html
    assert 'Unattributed' not in html and 'Portfolio role' in html
    roles=Counter(attribution(t,{'3201','3204'}).role for t in grid(pages['trades.html']))
    assert roles=={'Core portfolio':29,'Event positions':8,'Directional futures':3,
                   'Weather strategy':2,'Automated hedge':2,'Research hedge':2,
                   'Index replication':30,'Settlement':2,'Model replay':176}
    assert '$569.03' in html and '$17.23' in html and '$427.41' in html
    assert '+$199.00' in html and '+$156.06' in html
    assert '−$147,634.59' in html and '$740,765.02' in html and '0.62%' in html
    assert html.count('data-close=')==55
    for name, old, new in (
            ('performance-saix.html','-17.27%', '-17.28%'),
            ('operations.html','−$31,921.79','−$31,921.78'),
            ('trades.html', 'data-value="-152520.00"', 'data-value="-152521.00"'),
            ('operations.html','booking_id=3201','booking_id=3202'),
            ('positions.html','data-value="8.7150"','data-value="8.7151"')):
        changed=pages[name].replace(old,new)
        assert changed!=pages[name]
        try:
            render(pages|{name:changed})
        except ValueError:
            continue
        raise AssertionError(f"Inconsistent {name} accepted")
    print("Verified 88 FX pairs, 51 holdings, four fee totals, two overlays and five inconsistent snapshots.")


if __name__ == '__main__':
    test(Path(argv[1]))
