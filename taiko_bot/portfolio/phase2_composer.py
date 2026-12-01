"""Recompose two new pools with two immutable, Owner-accepted action lists."""
from dataclasses import dataclass

from .composer import action_cards, compose
from .contracts import EvidenceBundle, ModuleResult, QUOTAS, RecommendationAction, RecommendationLifecycle

FROZEN = ('pb', 'flag')


def module_rows(bundle, name):
    return sorted(((c, g) for c in bundle['cards'] for g in c['goals'] if g['module']==name),
                  key=lambda item:item[1]['rank'])


def frozen_payload(bundle, name):
    return [({k:card[k] for k in ('chart_id','title','course','stars')}, goal)
            for card,goal in module_rows(bundle,name)]


@dataclass(frozen=True)
class FrozenModule:
    name: str
    archive: dict

    def generate(self, snapshot):
        if any(self.archive[key]!=getattr(snapshot,key)
               for key in ('publication','fingerprint','catalog_revision')):
            raise ValueError('frozen goals require their original input revision')
        rows = module_rows(self.archive,self.name)
        if [g['rank'] for _,g in rows] != list(range(1,QUOTAS[self.name]+1)):
            raise ValueError('incomplete frozen module')
        actions=[]
        for card, original in rows:
            goal=dict(original)
            if goal['chart_id']!=card['chart_id']:
                raise ValueError('frozen chart binding mismatch')
            goal.pop('rank')
            goal['evidence']=EvidenceBundle(**goal['evidence'])
            goal['lifecycle']=RecommendationLifecycle(**goal['lifecycle'])
            actions.append(RecommendationAction(**goal))
        return ModuleResult(self.name,tuple(actions),{'frozen':True})


def compose_phase2(snapshot, archive, specialist, achievement):
    result=compose(snapshot, (*[FrozenModule(m,archive) for m in FROZEN], specialist, achievement))
    bundle={k:archive[k] for k in ('schema','principal','publication','publication_view',
                                     'fingerprint','catalog_revision')}
    bundle['cards']=action_cards(result)
    for name in FROZEN:
        if frozen_payload(bundle,name)!=frozen_payload(archive,name):
            raise ValueError('frozen recommendation changed or is no longer active')
    return bundle,result
