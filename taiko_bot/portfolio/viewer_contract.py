"""JSON transport for the existing Viewer projections; no recommendation logic."""
from dataclasses import fields, is_dataclass


def _camel(name):
    first, *tail = name.split('_')
    return first + ''.join(part.title() for part in tail)


def wire(value):
    if is_dataclass(value):
        return {_camel(f.name): wire(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, dict):
        return {key: wire(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [wire(item) for item in value]
    return value


def snapshot(sheet):
    return dict(schemaVersion=1, batchId=sheet.batch_id, sourcePublicationId=sheet.source_publication_id,
                sourceSequence=sheet.source_sequence, fingerprint=sheet.fingerprint,
                generatedAt=sheet.generated_at, catalogRevision=sheet.catalog_revision,
                cohortRevision=sheet.cohort_revision,
                modules={section.module: [wire(card) for card in section.cards] for section in sheet.sections})


def detail(batch_id, value):
    return dict(schemaVersion=1, batchId=batch_id, **wire(value))
