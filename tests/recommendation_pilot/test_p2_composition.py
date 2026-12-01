from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from taiko_bot.portfolio.acceptance import digest,metrics,review_rows
from taiko_bot.portfolio.composer import action_cards
from taiko_bot.portfolio.contracts import ModuleResult
from taiko_bot.portfolio.phase2_composer import compose_phase2,frozen_payload
from taiko_bot.portfolio.review_versions import actions_by_key,version_portfolio
from test_portfolio_composer import compose,fixture


def inputs():
    snapshot,pools=fixture()
    archive=dict(schema='bot-r2.0-portfolio/1',principal='p',publication=snapshot.publication,
                 publication_view='view',fingerprint=snapshot.fingerprint,catalog_revision=snapshot.catalog_revision,
                 cards=action_cards(compose(snapshot,pools)))
    history={r['id']:dict(status='ACCEPT',note='Owner') for r in review_rows(archive)}
    receipt=dict(portfolioDigest=digest(archive),records=history,reportedGroups={'A':[20,20],'B':[12,12]})
    return snapshot,pools,archive,receipt


def run(snapshot,pools,archive):
    def module(name):
        return SimpleNamespace(generate=lambda s:ModuleResult(name,tuple(pools[name])))
    return compose_phase2(snapshot,archive,module('specialist'),module('crown'))


class Phase2Tests(unittest.TestCase):
    def test_exact_frozen_rows_and_cross_module_goals(self):
        snapshot,pools,archive,_=inputs()
        with patch('taiko_bot.portfolio.pb.generate',side_effect=AssertionError):
            bundle,result=run(snapshot,pools,archive)
        self.assertEqual(len(result.actions),32)
        for key in ('pb','flag'):
            self.assertEqual(frozen_payload(bundle,key),frozen_payload(archive,key))
        self.assertTrue(all(len(set((g['module'],g['kind']) for g in c['goals']))==len(c['goals'])
                            for c in bundle['cards']))
        with self.assertRaises(ValueError):
            run(replace(snapshot,publication='later'),pools,archive)

    def test_only_exact_content_inherits(self):
        snapshot,pools,archive,receipt=inputs()
        # A change in private core evidence is material even with identical display text.
        old=pools['specialist'][0]
        pools['specialist'][0]=replace(old,evidence=replace(old.evidence,details={'different':1}))
        pools['crown'].reverse()
        bundle,_=run(snapshot,pools,archive)
        history=version_portfolio(archive,bundle,receipt)
        self.assertEqual(history['round1']['A']['accepted'],20)
        self.assertEqual(history['active']['groups']['A']['gate'],'Passed')
        self.assertEqual(history['active']['groups']['B']['gate'],'Pending')
        revised=next(r for r in review_rows(bundle) if r['module']=='specialist' and r['chart_id']=='0')
        previous=next(r for r in review_rows(archive) if r['module']=='specialist' and r['chart_id']=='0')
        self.assertNotEqual(revised['id'],previous['id'])
        self.assertEqual(history['versions'][previous['id']]['source'],'round2')
        card,goal=actions_by_key(bundle)[revised['id']]
        goal['evidence']['details']['different']=2
        with self.assertRaises(ValueError):
            review_rows(bundle)

    def test_unchanged_adjustment_is_not_reopened(self):
        snapshot,pools,archive,receipt=inputs()
        key=next(r['id'] for r in review_rows(archive) if r['module']=='specialist')
        receipt['records'][key]['status']='ADJUST'
        receipt['reportedGroups']['B']=[11,12]
        bundle,_=run(snapshot,pools,archive)
        result=version_portfolio(archive,bundle,receipt)
        self.assertEqual(result['versions'][key]['initialStatus'],'ADJUST')
        self.assertEqual(result['round2']['newActions'],0)

    def test_historical_rejection_and_underfill(self):
        snapshot,pools,archive,receipt=inputs()
        prev=next(r for r in review_rows(archive) if r['module']=='specialist')
        receipt['records'][prev['id']]['status']='REJECT'
        receipt['reportedGroups']['B']=[11,12]
        preserved=deepcopy(receipt)
        pools['specialist']=[]
        bundle,portfolio=run(snapshot,pools,archive)
        history=version_portfolio(archive,bundle,receipt)
        self.assertEqual(history['history'],preserved)
        self.assertEqual(history['active']['groups']['B']['gate'],'Pending')
        self.assertEqual(portfolio.diagnostics['modules']['specialist']['weak_shortfall'],3)
        self.assertEqual(len(portfolio.actions),26)
