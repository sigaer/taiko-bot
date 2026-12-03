import copy
from pathlib import Path
import tempfile
import unittest

from contract import DOC, decode, digest, validate
from experiment import error_metrics, upper_delta, evaluate, train
from slate import compare

def example_slate():
    examples=DOC.parent/'recommendation-r23'
    batch=decode((examples/'snapshot.example.json').read_bytes())
    details=[]
    for module,cards in batch['modules'].items():
        for card in cards:
            detail=decode((examples/f'{module}.example.json').read_bytes())
            detail['card']=card
            details.append(detail)
    return dict(source='synthetic',ratingBand='middle',publication=batch['sourcePublicationId'],sequence=batch['sourceSequence'],
        catalog=batch['catalogRevision'],fingerprint=batch['fingerprint'],candidatePoolSHA256=digest(batch['modules']),
        filterSHA256=digest(['synthetic', [d['card']['chartId'] for d in details]]),actions=details)

class Shadow(unittest.TestCase):
    def test_histogram_error_bounds(self):
        h={1000:10,2000:10}
        self.assertEqual(error_metrics(h)['medianAbsoluteError'],1500)
        self.assertEqual(error_metrics(h,1000)['residualQuantiles'],[0,500,1000])
        self.assertEqual(upper_delta({1000:20},5000),4000)
        self.assertEqual(upper_delta({8000:30},5000),-5000)
    def test_same_slate_and_no_evidence_fallback(self):
        s=example_slate(); original=copy.deepcopy(s)
        a=dict(studyDigest='a'*64,observationWindow={},groups=[],provenance={'source':'synthetic'})
        plan=train(a,'b'*64)
        models=[compare(s,plan,m) for m in ('M0','M1','M2')]
        self.assertTrue(all(m['quality']['changedEvidence']==0 for m in models))
        self.assertEqual(models[0]['rows'],models[-1]['rows'])
        self.assertEqual(s,original)
        result=evaluate(plan,a,'M1')
        self.assertFalse(any(result['gates'].values()))
        s['actions'][0]['fingerprint']='changed'
        with self.assertRaises(ValueError): compare(s,plan,'M1')

if __name__=='__main__': unittest.main()
