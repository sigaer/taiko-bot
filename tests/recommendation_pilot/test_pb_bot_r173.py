from copy import deepcopy
from datetime import timedelta
from hashlib import sha256
import json
from pathlib import Path
import tempfile
from unittest.mock import Mock
import unittest

from test_pb_r173 import row,cohort,NOW
from taiko_bot.recommendation_pilot.pb_recommendation_r173 import prepare
from taiko_bot.recommendation_pilot.pb_bot_r173 import parse,bound_rows,handle
from taiko_bot.recommendation_pilot.actionability import target_hash
from taiko_bot.recommendation_pilot.review_adapter_r12 import digest


def fixture():
    current={'songs':[]};r=prepare(row(),cohort(),NOW)
    r['prediction']['evidence']['scope']['profile']=digest(current)
    for k in ('dailyAction','challengeAction'):
        r[k]['action']['profile']=digest(current);r[k]['action']['targetHash']=target_hash(r[k]['action'])
    return current,dict(schema='bot-r1.7.3-pb-comparison/1',source=dict(currentFingerprint=digest(current),player=dict(scoreSha256='score')),fullCandidates=[r])


class BotPBTests(unittest.TestCase):
    def test_parse_and_invalid_page(self):
        self.assertEqual(parse('试点 R1.7.3 M2 PB 2'),('M2',2))
        for text in ('试点 R1.7.3 M4 PB','试点 R1.7.3 M1 PB 0','试点 R1.7.3 M2 综合'):
            with self.assertRaises(ValueError):parse(text)

    def test_changed_player_and_stale_evidence_not_served_as_ready(self):
        current,report=fixture()
        with self.assertRaises(ValueError):bound_rows(report,current={'songs':[{}]},as_of=NOW)
        old=deepcopy(report)
        rows=bound_rows(report,current=current,as_of=NOW+timedelta(days=31))
        self.assertEqual(rows[0]['dailyAction']['actionability']['readiness'],'not_actionable')
        self.assertEqual(report,old)

    def test_scoped_readonly_delivery_and_catalog_change(self):
        current,report=fixture();verify=Mock()
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/'songs').mkdir()
            names=('song_data.json','rating_structured_with_ids.json','taiko_goku_onis.json')
            report['source']['publicSourceInputs']={n:dict(sha256=sha256(b'{}').hexdigest()) for n in names}
            for n in names:(root/'songs'/n).write_text('{}')
            path=root/'pb.json';path.write_text(json.dumps(report))
            text=handle('试点 R1.7.3 M2 PB',current=current,root=root,bundle_path=path,verify=verify,as_of=NOW)
            self.assertIn('稳定目标',text);self.assertEqual(verify.call_count,2)
            (root/'songs/song_data.json').write_text('[]')
            with self.assertRaises(ValueError):handle('试点 R1.7.3 M2 PB',current=current,root=root,bundle_path=path,verify=verify,as_of=NOW)

    def test_page_a_group_is_recomposed(self):
        current,report=fixture()
        # Only a stretch action: no Ready-Now => no A in the page.
        report['fullCandidates'][0]['dailyAction']=None
        from taiko_bot.recommendation_pilot.pb_recommendation_r173 import run_pb_models
        result=run_pb_models(bound_rows(report,current=current,as_of=NOW))
        self.assertEqual(result['models']['M0'][0]['group'],'B')


if __name__=='__main__':unittest.main()
