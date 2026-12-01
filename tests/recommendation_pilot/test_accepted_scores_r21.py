from dataclasses import replace
import unittest

from taiko_bot.portfolio import pb
from taiko_bot.portfolio.accepted_scores import protect
from taiko_bot.portfolio.contracts import plain, RecommendationLifecycle
from test_portfolio_pb import chart, snapshot


def fixture():
    # Build a real R2 PB action and a new B4 on a distinct catalog for the same Publication.
    from taiko_bot.recommendation_pilot.actionability import target_hash
    old_chart = chart()
    snap = snapshot(old_chart)
    original, = pb.generate(snap).candidates
    e = plain(old_chart.evidence)
    prediction = e['prediction']['V1']
    prediction['referenceRollSpeedIPS'] = 20
    scope = prediction['evidence']['scope']
    scope.update(profile=snap.fingerprint, portfolioRevision=snap.publication,
                 scoreRevision=snap.fingerprint,catalogRevision=snap.catalog_revision)
    for k in ('rating','prediction'):
        prediction['evidence'][k]['scoreRevision'] = snap.fingerprint
    for target in e['decision']['targets'].values():
        raw = target['action']['action']
        raw.update(scope)
        raw['targetHash'] = target_hash(raw)
    snap = replace(snap,charts=[replace(old_chart,evidence=e)])
    new, = pb.generate(snap).candidates
    goal = plain(original)
    goal['target'] = goal['lifecycle']['threshold'] = 955000
    goal['challenge'] = 970000
    archive = dict(principal='7',publication=snap.publication,fingerprint=snap.fingerprint,
                   catalog_revision='old-catalog',cards=[dict(chart_id=new.chart_id,goals=[goal])])
    return snap,archive,new


class AcceptedScoresTest(unittest.TestCase):
    def test_archive_must_match_owner_receipt_bytes(self):
        from hashlib import sha256
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from taiko_bot.portfolio.inputs import accepted_portfolio
        with TemporaryDirectory() as tmp:
            archive = Path(tmp) / 'portfolio.json'
            archive.write_bytes(b'{"cards":[]}')
            descriptor = dict(acceptedPortfolio=str(archive),
                              acceptedPortfolioSHA256=sha256(archive.read_bytes()).hexdigest())
            self.assertEqual(accepted_portfolio(descriptor), {'cards': []})
            archive.write_bytes(b'{"cards":[1]}')
            with self.assertRaisesRegex(ValueError, 'Owner receipt'):
                accepted_portfolio(descriptor)

    def test_numeric_pair_uses_new_bound_evidence(self):
        snap,archive,new = fixture()
        kept, = protect(snap,'7',archive,[new])
        self.assertEqual((955000,970000,955000), (kept.target,kept.challenge,kept.lifecycle.threshold))
        self.assertIn('955,000',kept.goal)
        self.assertEqual(955000,kept.evidence.b4['action']['target_score'])
        self.assertEqual(snap.catalog_revision,kept.evidence.b4['action']['catalogRevision'])
        self.assertEqual((948000,966000),(new.target,new.challenge))

    def test_unsupported_old_challenge_or_changed_scoring_removes_chart(self):
        snap,archive,new = fixture()
        goal = archive['cards'][0]['goals'][0]
        goal['challenge'] = 1080000
        self.assertEqual((),protect(snap,'7',archive,[new]))
        goal['challenge'] = None
        kept, = protect(snap,'7',archive,[new])
        self.assertIsNone(kept.challenge)
        goal['evidence']['b4']['action']['sourceHash']='different'
        self.assertEqual((),protect(snap,'7',archive,[new]))

    def test_family_dedup_prefers_eligible_reviewed_course(self):
        snap,archive,new = fixture()
        other = replace(new,chart_id='song:1:course:5')
        one = snap.charts[0]
        sibling = replace(one,chart_id=other.chart_id,course=5)
        snap = replace(snap,charts=[one,sibling])
        restored, = protect(snap,'7',archive,[other])
        self.assertEqual((new.chart_id,955000,970000),(restored.chart_id,restored.target,restored.challenge))
        # Admission still belongs to R2.0: an unsupported reviewed course cannot displace the sibling.
        evidence = plain(one.evidence)
        evidence['decision']['confidence'] = 'Insufficient'
        held = replace(snap,charts=[replace(one,evidence=evidence),sibling])
        self.assertEqual((other,),protect(held,'7',archive,[other]))

    def test_separate_player_publication_and_fingerprint(self):
        snap,archive,new = fixture()
        for player,current in [('8',snap),('7',replace(snap,publication='later')),
                               ('7',replace(snap,fingerprint='changed'))]:
            applied, = protect(current,player,archive,[new])
            self.assertIs(applied,new)

    def test_changed_official_flag_is_removed_without_replacement(self):
        snap,archive,new = fixture()
        flag = replace(new,module='flag',kind='flag_ziya',target=955555,challenge=None,
            lifecycle=RecommendationLifecycle('best_score_rank',7),
            evidence=replace(new.evidence,details={'targetRank':7,'scoreline':955555}))
        archive['cards'][0]['goals'] = [plain(flag)]
        self.assertEqual((flag,),protect(snap,'7',archive,[flag]))
        self.assertEqual((),protect(snap,'7',archive,[replace(flag,target=955556)]))
        self.assertEqual((),protect(snap,'7',archive,[replace(flag,kind='flag_goku')]))
