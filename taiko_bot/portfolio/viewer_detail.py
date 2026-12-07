"""Owner-visible or visibility-authorized action explanations, with a scalar allowlist."""
from dataclasses import dataclass

from .presentation import ViewerCard, viewer_card


@dataclass(frozen=True)
class ViewerActionDetail:
    card: ViewerCard
    reason: str
    confidence: str
    summary: str
    evidence_details: dict
    lifecycle: dict
    weak_dimensions: tuple[str, ...]


def _fields(source, keys):
    return {key: source[key] for key in keys if type(source.get(key)) in (int, float, str, bool)}


def project_detail(action):
    evidence = action['evidence']
    raw = evidence.get('details', {})
    module = action['module']
    details = _fields((evidence.get('b4') or {}).get('actionability', {}), ('readiness',))
    if module == 'pb':
        details.update(_fields(raw, ('scoreCeiling', 'referenceRollIPS', 'stableSource')))
    elif module == 'flag':
        details.update(_fields(raw, ('observedRank', 'targetRank', 'scoreline', 'rollSpeedIPS')))
        details.update(_fields(raw.get('flagChallengeFit') or {}, ('band', 'scoreGap', 'overallLoad')))
    elif module == 'specialist':
        details.update(_fields(raw, ('dimension',)))
        # V1 high-speed processing is a distinct practice focus. Its internal
        # speed axis is not the public goal type expected by Viewer's decoder.
        if action['kind'] == 'train_high_speed_processing' and details.get('dimension') == 'speed':
            details.pop('dimension')
        details.update(_fields(raw.get('fit') or {}, ('stage', 'trainingMode', 'load', 'referenceLoad', 'demand', 'actual')))
    elif module == 'crown':
        details.update(_fields(raw.get('core') or {}, ('kind', 'gap', 'index')))
    return ViewerActionDetail(viewer_card(action), action.get('reason', ''), evidence.get('confidence', ''),
                              evidence.get('summary', ''), details,
                              _fields(action.get('lifecycle') or {}, ('field', 'threshold')),
                              tuple(action.get('weak_dimensions', ())))


def project_evidence_detail(action, batch):
    from .viewer_contract import wire
    from .viewer_facts import project_facts, measure, VERSION

    legacy = project_detail(action)
    return dict(schemaVersion=2, batchId=batch['batchId'], sourcePublicationId=batch['sourcePublicationId'],
                fingerprint=batch['fingerprint'], evidenceRevision=batch['evidenceRevision'],
                modelVersion=measure(batch['modelVersions'].get(action['module']), VERSION),
                facts=project_facts(action, batch['record']), **wire(legacy))
