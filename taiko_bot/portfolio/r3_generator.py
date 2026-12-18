"""Opt-in R3 generation over one authorized Publication and one projected CN catalog."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
import re

from . import generator, r3_facts, intensity_material
from .acceptance import digest
from .catalog_material import load_material
from .cn_shelf import reconciled_stars
from .contracts import PlayerSnapshot
from .inputs import accepted_portfolio, action_row, player_inputs, read
from .policy import PB_MODEL, R3 as POLICY
from .specialist_p2_profile import _v2_profile
from .viewer_facts import freeze_parser_observation
from .specialist_direction import VERSION as DIRECTION_VERSION

ARMS = {'R3-M1': (True, False), 'R3-M2': (False, True), 'R3-M3': (True, True)}


@dataclass
class Inputs:
    snapshot: PlayerSnapshot
    current: dict
    songs: Path
    index: dict
    profile: tuple
    families: dict
    rhythm: dict
    descriptor: dict
    archive: dict | None
    player: str
    observed: float
    ambiguous: set
    deep: list | None
    issues: dict
    scoring: dict = field(default_factory=dict)
    cohort_revision: str = 'unavailable'
    cohort: dict = field(default_factory=dict)


def prepare(root, player, publication, fingerprint, current, songs, observed_at, at, *, defer=False):
    from . import r3_special

    if fingerprint != digest(current) or not publication or observed_at > at.timestamp():
        raise ValueError('unavailable Publication at decision time')
    root, songs = Path(root), Path(songs)
    header, material, rhythm = load_material(root, songs, read(root/'inputs/catalog.json'))
    records, ambiguous, issues = r3_facts.project(current, player, at)
    index, charts, defaults, families = generator._charts(material, songs, records, availability=reconciled_stars)
    for cid in list(charts):
        if cid in ambiguous or not re.fullmatch('[0-9a-f]{64}', index[cid].get('sourceHash') or ''):
            del charts[cid], index[cid]
    current = dict(current, _r3InputRows=len(current['songs']), songs=[row for cid,row in records.items() if cid in charts])
    snapshot = PlayerSnapshot(publication, fingerprint, header['catalogRevision'], at.isoformat(),
                              tuple(charts.values()), {})
    special_inputs = r3_special.prepare(current, songs, index, families, ambiguous)
    profile = _v2_profile(current, songs/'constants_id_v2.csv', snapshot.charts, defaults, set(),
                          include_reached_complex=True, prepared=special_inputs)
    descriptor = player_inputs(root, player)
    data = Inputs(snapshot, current, songs, index, profile, families, rhythm, descriptor,
                  accepted_portfolio(descriptor), player, observed_at, ambiguous, None, issues)
    if not defer:
        Evidence(data)()
    return data


@dataclass
class Evidence:
    data: Inputs

    def __call__(self):
        self.data.deep = self.specialist()
        self.read_cohort()

    def specialist(self):
        return _specialist_rows(self.data)

    def read_cohort(self):
        data = self.data
        data.cohort_revision, cohort = generator._cohort(
            data.descriptor, data.player, data.songs, data.current, data.snapshot)
        data.cohort.update(cohort)


def _specialist_rows(data):
    charts = {c.chart_id: c for c in data.snapshot.charts}
    return [action_row(charts[a.chart_id], a) for a in generator._specialist(
        charts, data.index, data.profile, data.descriptor.get('history', {}), data.ambiguous,
        all_directions=True)]


def compose(data, arm='R3-M3'):
    from sakura_taiko_core import __version__ as core_version
    from . import r3_special, r3_quality

    expand, strict = ARMS[arm]
    s = data.snapshot
    diagnostics = {}
    special_counts = {}
    trainings = None

    def prepare_special():
        nonlocal trainings
        trainings = r3_special.generate(
            s, data.current, data.songs, data.index, data.profile, data.families,
            data.descriptor, data.ambiguous, data.deep, arm='S5' if expand else 'S0',
            diagnostics=special_counts, reserves=arm == 'R3-M3')

    scores = r3_quality.generate(s, data.current, data.songs, data.index, data.profile, data.families,
                                 data.cohort, data.rhythm, data.descriptor, data.archive, data.player, data.observed,
                                 expand=expand, strict=strict, diagnostics=diagnostics, prepared=data.scoring,
                                 prepare_evidence=Evidence(data) if data.deep is None else None,
                                 prepare_special=prepare_special if data.deep is None else None)
    if trainings is None:  # empty Publication or a replay with shared scoring inputs
        prepare_special()
    families_by_source = special_counts.pop('qualifiedFamilies')
    diagnostics['specialist'] = dict(special_counts, uniquePersonalFamilies=len(set().union(*families_by_source.values())))
    # Freeze observations on an arm-owned
    # evidence dictionary so replay order cannot change another arm's inputs.
    trainings = [dict(a, evidence=dict(a['evidence'], details=dict(a['evidence']['details'])))
                 for a in trainings]
    for a in trainings:
        freeze_parser_observation(a, data.index[a['chart_id']])
    pool = [*scores, *trainings]
    ids = set()
    for a in pool:
        if a['chart_id'] not in data.index or a['actionId'] in ids:
            raise ValueError('inconsistent candidate identity')
        ids.add(a['actionId'])
        details = a['evidence']['details']
        details['factVersion'] = r3_facts.VERSION
        details['chartSourceHash'] = data.index[a['chart_id']]['sourceHash']
        readiness = (a['evidence'].get('b4') or {}).get('actionability', {}).get('readiness')
        if a['kind'] == 'explore_chart':
            details['classification'] = dict(group='D', reason=a['reason'], contractRef='B4/Discovery')
        elif readiness in ('ready_now', 'reasonable_stretch'):
            details['classification'] = dict(group='B', reason=a['reason'], readiness=readiness,
                                             contractRef='B4/Worth-Improving')
    version = POLICY if arm == 'R3-M3' else 'experiment/' + arm
    display = {}
    if arm == 'R3-M3':
        from . import display_capacity
        dataset = data.profile[3]['singleAxisInputs'].dataset
        pool = intensity_material.bind(pool, dataset.song_map, data.index,
                                       checks=data.scoring.get('pb_evidence', {}),
                                       as_of=datetime.fromisoformat(s.as_of))
        display['displayPolicy'] = display_capacity.freeze(s.charts, (data.current.get('_meta') or {}).get('source'), pool)
    return dict(**display, candidatePool=pool, catalogRevision=s.catalog_revision, policyVersion=version,
                cohortRevision=data.cohort_revision, coreVersion=core_version, scoringAssumption={'rollSpeedIPS':20},
                modelVersions=dict(policy=POLICY, arm=arm, facts=r3_facts.VERSION, v2Dataset=data.profile[3]['revision'],
                                   pb=PB_MODEL, flag='flag-r3.1', specialist='specialist-r3.2', crown='crown-r3.1',
                                   specialistDirection=DIRECTION_VERSION, intensity=intensity_material.VERSION,
                                   scoreCore=core_version, scoreSource='current-core'),
                r3Diagnostics=dict(sourceIssues=data.issues, quality=diagnostics,
                                   peerCharts=len(data.cohort)))


def generate(root, player, publication, fingerprint, current, songs, observed_at, *, as_of=None):
    from taiko_bot.runtime.player.center.recommendation_support.score_line import published_scorelines
    with published_scorelines():
        data = prepare(root, player, publication, fingerprint, current, songs, observed_at,
                       as_of or datetime.now(timezone.utc), defer=True)
        return compose(data)
