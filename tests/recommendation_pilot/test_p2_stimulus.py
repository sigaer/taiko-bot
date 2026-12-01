"""Structural stimulus regressions with synthetic, explicitly timed hit streams."""
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from taiko_bot.portfolio.stimulus_p2 import _measure, prepare


def sequence(gaps, grids=None, colors='11212212', *, bpm=160, cid='song:1:course:4'):
    t = 0.
    times = [t]
    for g in gaps:
        t += g
        times.append(t)
    events = [dict(seconds=t, measure=int(t)+1, bpm=bpm, note=colors[i%len(colors)],
                   delayEpoch=0,longEpoch=0) for i,t in enumerate(times)]
    return dict(canonicalChartId=cid,sourceHash='f'*64,events=events,noteCount=len(events),
                status='available',extractionStatus='successful',eligibleForProfile=True,
                measures=[dict(measure=i+1,startSeconds=i,endSeconds=i+1) for i in range(int(times[-1])+1)],
                intervals=[dict(subdivision=g,seconds=d) for d,g in zip(gaps,grids or [16]*len(gaps))])


class StimulusTests(unittest.TestCase):
    def test_isolated_peak_vs_continuous_speed(self):
        isolated = _measure(sequence([.25]*60+[.0625]*32+[.25]*60,bpm=280))
        sustained = _measure(sequence([.083333]*180+[.2]*20,bpm=125))
        fast = sustained.dimensions['speed']
        peak = isolated.dimensions['speed']
        self.assertGreaterEqual(peak.metrics['peak1sHz'],fast.metrics['peak1sHz'])
        self.assertFalse(peak.supported)
        self.assertTrue(fast.supported)
        self.assertGreater(fast.duration,12)
        self.assertGreater(fast.metrics['longestFastMeasures'],10)
        self.assertGreater(fast.coverage,peak.coverage)

    def test_stamina_durations_and_recoveries(self):
        seq = sequence([.125]*104+[3.5]+[.125]*104)
        result = _measure(seq)
        stamina=result.dimensions['stamina']
        self.assertTrue(stamina.supported)
        self.assertEqual(stamina.metrics['sectionCount'],2)
        self.assertAlmostEqual(stamina.metrics['medianRecoverySeconds'],3.5)
        self.assertAlmostEqual(stamina.duration,26)
        self.assertAlmostEqual(result.metrics['activeSeconds'],26)
        self.assertFalse(result.dimensions['speed'].supported)

    def test_mixed_rhythm_and_color_structure(self):
        grids = [12,16,24,16]*48
        seq = sequence([1.5/g for g in grids],grids)
        rich = _measure(seq).dimensions
        self.assertTrue(rich['complex'].supported)
        self.assertTrue(rich['rhythm'].supported)
        self.assertGreater(rich['rhythm'].metrics['mixedSeconds'],0)
        self.assertGreater(rich['rhythm'].metrics['repeatedMixedMotifs'],0)
        self.assertGreater(rich['complex'].metrics['longestMixedNotes'],12)
        plain = _measure(sequence([.09]*192,colors='1')).dimensions
        self.assertFalse(plain['rhythm'].supported)
        self.assertFalse(plain['complex'].supported)

    def test_epochs_break_apparently_continuous_runs(self):
        seq = sequence([.083]*160)
        for i,event in enumerate(seq['events']):
            event['longEpoch'] = i//16
        speed = _measure(seq).dimensions['speed']
        self.assertFalse(speed.supported)
        self.assertEqual(speed.metrics['longestFastMeasures'],0)

    def test_identity_failures_are_local_and_duplicates_fail_closed(self):
        rows = [sequence([.09]*60,cid=f'song:{i}:course:4') for i in range(1,7)]
        charts = [SimpleNamespace(chart_id=r['canonicalChartId'],evidence={'rhythm':dict(r)}) for r in rows]
        rows[1]['sourceHash']='e'*64
        rows[2]['eligibleForProfile']=False
        rows[3]['events']=[]
        rows[4]['canonicalChartId']=rows[0]['canonicalChartId']
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'rhythm.gz'
            with gzip.open(path,'wt') as stream:
                stream.write('invalid JSON\n')
                for seq in rows:
                    stream.write(json.dumps(seq)+'\n')
            output=prepare(path,charts)
        self.assertEqual(output[charts[0].chart_id].metrics['reason'],'ambiguous_cached_timeline')
        self.assertEqual(output[charts[1].chart_id].status,'unavailable')
        self.assertEqual(output[charts[2].chart_id].status,'unavailable')
        self.assertEqual(output[charts[3].chart_id].metrics['reason'],'invalid_hit_timeline')
        self.assertEqual(output[charts[4].chart_id].metrics['reason'],'no_bound_timeline')
        self.assertEqual(output[charts[5].chart_id].status,'available')
        self.assertEqual(output[charts[5].chart_id].source_hash,'f'*64)
