from copy import deepcopy
import unittest
from taiko_bot.recommendation_pilot.review_adapter_r12 import parse_owner_review, classify, digest, aggregate_reviews


def fixture():
    c=dict(caseId='synthetic-case',canonicalChartId='synthetic:1:4',title='Synthetic',difficultyName='鬼',
           mode='six:stamina',originalRank=1,originalTarget={'score':None},review={'status':'pending'})
    report=dict(schema='bot-r1.1-real-owner-review/1',player={'scoreSha256':'synthetic-scores'},
                catalog={'catalogRevision':'synthetic-catalog'},cases=[c])
    c['exactReviewKey']=digest(dict(playerSnapshot='synthetic-scores',catalog='synthetic-catalog',case=c))
    md=f"### 1. Synthetic · 鬼\nCanonical Chart ID：`synthetic:1:4`；原入口 `six:stamina` 排名 #1。\n案例键：`synthetic-case`；精确评价键：`{c['exactReviewKey']}`。\n评价：合适；目标高低：合适；兴趣反馈：____；原因/建议：____\n"
    return report,md


class ReviewAdapterTests(unittest.TestCase):
    def test_changed_display_and_negation_never_rebind_or_reverse_labels(self):
        original,md=fixture();md+='| PB | Target |\n| 100 | 200 |\n'
        with self.assertRaises(ValueError):
            parse_owner_review(md.replace('200','300'),original,original_markdown=md,known_at='x')
        raw=dict(plausibility=None,target_assessment=None,interest='不想打',notes='不适合训练；不想试试')
        result=classify(raw)
        self.assertEqual(result['interest']['value'],'not_interested')
        self.assertEqual(result['training_value']['value'],'insufficient')
        raw.update(interest=None,notes='可以看看达到目标分的玩家是什么水平')
        self.assertIsNone(classify(raw)['interest']['value'])

    def test_exact_case_binding_preserves_null_and_original_text(self):
        original,md=fixture()
        result=parse_owner_review(md,original,original_markdown=md,known_at='2026-11-29T00:00:00+00:00')
        self.assertIsNone(result[0]['interest']['value'])
        self.assertIsNone(result[0]['training_value']['value'])
        self.assertEqual(result[0]['raw']['plausibility'],'合适')
        self.assertEqual(result[0]['assessmentKind'],'action_difficulty')
        self.assertNotIn('synthetic-case',str(aggregate_reviews(result)))

    def test_keys_ids_titles_modes_duplicates_and_missing_rejected(self):
        original,md=fixture()
        variants=[md.replace('synthetic:1:4','synthetic:2:4'),md.replace('排名 #1','排名 #2'),
                  md.replace('Synthetic · 鬼','Different · 鬼'),md+md,'',md.replace('合适','____')]
        for candidate in variants:
            with self.subTest(candidate=candidate[:50]),self.assertRaises(ValueError):
                parse_owner_review(candidate,original,original_markdown=md,known_at='2026-11-29T00:00:00+00:00')
        changed=deepcopy(original);changed['cases'][0]['originalTarget']['score']=999
        with self.assertRaises(ValueError): parse_owner_review(md,changed,original_markdown=md,known_at='x')

    def test_interest_does_not_set_technical_or_training_labels(self):
        raw=dict(plausibility=None,target_assessment=None,interest='不喜欢',notes=None)
        result=classify(raw)
        self.assertEqual(result['interest']['value'],'not_interested')
        self.assertIsNone(result['technical_mismatch']['value'])
        self.assertIsNone(result['training_value']['value'])
        self.assertIsNone(result['target_assessment']['value'])

    def test_ambiguous_interest_and_technique_notes_do_not_become_capability(self):
        raw=dict(plausibility='合适',target_assessment='略高',interest='略高',notes='BPM很高')
        result=classify(raw)
        self.assertIsNone(result['interest']['value'])
        self.assertIsNone(result['technical_mismatch']['value'])
        self.assertIsNone(result['training_value']['value'])
        raw['notes']='用户不会该技术；训练刺激不足'
        result=classify(raw)
        self.assertEqual(result['technical_mismatch']['value'],'prerequisite_missing')
        self.assertEqual(result['training_value']['value'],'insufficient')

    def test_duplicate_reviews_not_counted_twice(self):
        original,md=fixture();reviews=parse_owner_review(md,original,original_markdown=md,known_at='x')
        with self.assertRaises(ValueError): aggregate_reviews(reviews*2)
