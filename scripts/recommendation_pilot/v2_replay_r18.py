"""Read pinned public V2/chart inputs and an existing derived PB snapshot only."""
from datetime import datetime
from hashlib import sha256
from pathlib import Path


def predict(rows, previous, dataset_path, resources, output, input_revision, now):
    from sakura_taiko_core.parser.v2_dataset import parse_v2_dataset_csv
    from taiko_bot.recommendation_pilot.scoring_r18 import score_ceiling, ROLL_SPEED_IPS
    from taiko_bot.runtime.player.center.recommendation_support.score_estimator import _chart_resolver, identity_inputs
    from taiko_bot.recommendation_pilot.v2_prediction_r18 import V2PBSession
    from taiko_bot.recommendation_pilot import v2_prediction_r18
    raw=dataset_path.read_bytes(); dataset=parse_v2_dataset_csv(raw.decode('utf-8-sig'),loaded_at_monotonic=0)
    # The parser hashes decoded content. Preserve byte hash separately for runtime binding.
    pinned=output/'inputs/songs/constants_id_v2.csv';pinned.parent.mkdir(parents=True,exist_ok=True)
    pinned.write_bytes(raw)
    defaults,_=identity_inputs(resources/'songs/song_data.json')
    resolve=_chart_resolver(resources/'songs/taiko_goku_onis.json',resources/'songs/song_data.json')
    metadata={(r['song_id'],r['level']):resolve(r['song_id'],r['level'],r['title']) for r in rows}
    ceilings={k:score_ceiling(v) for k,v in metadata.items() if v}
    session=V2PBSession(rows,dataset=dataset,metadata=metadata,ceilings=ceilings,default_ids=defaults,input_revision=input_revision)
    original=next(r['prediction']['evidence'] for r in rows if r['prediction'].get('status')=='available')
    scope=original['scope'];cutoff=datetime.fromisoformat(original['prediction']['featureCutoff'])
    predictions={r['canonicalChartId']:session.predict(r['canonicalChartId'],scope=scope,feature_cutoff=cutoff,as_of=now) for r in rows}
    if dataset_path.read_bytes()!=raw:raise ValueError('V2 dataset advanced during replay')
    source=dict(status='implemented_independent_v2',model='v2-local-pb/1',datasetSha256=sha256(raw).hexdigest(),rollSpeedIPS=ROLL_SPEED_IPS,
        datasetRevision=dataset.revision,implementationSha256=sha256(Path(v2_prediction_r18.__file__).read_bytes()).hexdigest(),
        trainingFamilies=sorted({r['family'] for r in session.training}),
        policy='same-course distinct families; train-only IQR max-distance <=1; 6..24 neighbors; ratio Q25 stable proxy / Q50 PB')
    return predictions,source,{r['canonicalChartId']:ceilings.get((r['song_id'],r['level'])) for r in rows}
