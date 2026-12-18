"""Private hedge dashboard checks with invented scenarios and no order submissions."""
from datetime import datetime, UTC
from unittest import TestCase
from unittest.mock import Mock, patch

from . import view
from .orders import resize
from .ui_helpers import confirm, form


class ReviewDisplayTests(TestCase):
    def test_limited_depth_and_rounded_coverage(self):
        c = dict(idea=dict(depth=500.5), cases={name: dict(qty=500) for name in view.p.POLICIES})
        self.assertIn('500 whole contracts', view.sizing_limit(c))
        c['cases']['Conservative']['qty'] = 100
        self.assertEqual(view.sizing_limit(c), '')
        self.assertEqual(view.coverage(99.9975), '&lt;100%')

    def test_first_review_has_no_decision_controls(self):
        db = Mock()
        db.execute.return_value.fetchall.return_value = []
        html = view.render(db)
        self.assertIn('value="refresh"', html)
        for action in ('size', 'reject', 'approve'):
            self.assertNotIn(f'value="{action}"', html)

    def test_risk_message_identifies_excess(self):
        _, lead = view.decision({'limits': [
            dict(name='LQD + VCIT + VCSH', weight='66.38', low=0, high=65, excess='30820.08')
        ]})
        for item in ('66.38%', '65%', '$30,820.08'):
            self.assertIn(item, lead)

    def test_escaped_research_and_no_proposals(self):
        db = Mock()
        db.execute.return_value.fetchall.return_value = [('run/empty', datetime.now(UTC))]
        db.execute.return_value.fetchone.return_value = ('<script>test</script>',)
        data = dict(session='2026-12-17', finished='2026-12-18T20:00:00+00:00',
                    candidates=[], skipped=['<missing>'], spent=0, outstanding=0,
                    risk=dict(limits=[], groups={}, core=1, positions={}))
        with patch.object(view, 'load', return_value=data), patch.object(view,'attribution',return_value=[]):
            html = view.render(db)
        self.assertIn('No proposals', html)
        self.assertIn('&lt;missing&gt;', html)
        self.assertIn('&lt;script&gt;', html)
        self.assertNotIn('value="approve"', html)

    def test_resizing_preserves_the_comparison_without_an_order(self):
        t = '2026-12-18T20:00:00+00:00'
        data = dict(session='2026-12-17', finished=t)
        idea = dict(outcome='NO', price='.20', depth=500, target_loss=3672.18,
                    stress=-32613.87, focus='XOM', ticker='KXWTI-example',
                    rules='Sample settlement', observed_at=t, sleeve='US Equities')
        c = dict(idea=idea, cases={'Conservative': {'qty':500}}, baseline={'equity':-32613.87,'other':-53680.14})
        result = resize(c,100,preview=True)
        html = view.size_page(data,c,result,100,'Expired','Scenario only','review/1')
        for part in ('$78.88','$21.12','$1.12','2.15%','−$86,215.13','−$86,315.13','#case-1'):
            self.assertIn(part,html)
        self.assertNotIn('value="approve"',html)

    def test_confirmation_is_specific_to_the_proposal_and_size(self):
        sig = confirm('example/1',100)
        self.assertNotEqual(sig,confirm('example/1',101))
        self.assertNotEqual(sig,confirm('example/2',100))
        self.assertIn('method="post"',form({'signature':sig},''))
