"""Bounded, opt-in observation of an already authorized center V2 calculation."""
import json
import logging
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Thread, BoundedSemaphore
import time

from taiko_application.private_input import thaw
from .artifacts import load_pair, cohort_member, require
from .catalog import load
from .shadow import compare

_BUSY = BoundedSemaphore(1)
LOG = logging.getLogger(__name__)


def capture(private, limit, served, root, storage, pin, at, inputs):
    # The host passes only frozen request data. No credentials or authority port.
    current = thaw(private.current)
    principal = private.authorized_target.user_id
    meta = current['_meta']
    require(meta['source'] == 'wahlap' and str(meta['source_account']) == principal
            and not meta.get('merge_topology') and not meta.get('member_ids'))
    catalog = load(root, os.getenv('TAIKO_V3_STRUCTURE'))
    require(inputs == dict(songs=catalog.songs, defaults=catalog.defaults, refs=catalog.refs,
                           available=catalog.available))
    models = load_pair(os.environ['TAIKO_V3_BUNDLE'], catalog, at, approval=pin)
    require(cohort_member(principal) != models.reference_fold)
    pair = compare(catalog, current['songs'], models, at, limit=limit)
    stripped = [{k: v for k, v in row.items() if k != 'stars'} for row in served.rows]
    require(pair['v2'] == stripped and served.current_rating == pair['currentRating'])
    directory = Path(storage) / 'recommendation-v3' / 'shadow'
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with NamedTemporaryFile(dir=directory, delete=False, mode='w') as out:
        temp = Path(out.name)
        try:
            json.dump(pair, out, allow_nan=False, ensure_ascii=False)
            out.close()
            temp.replace(directory / (pair['evidence']['snapshot'] + '.json'))
        finally:
            temp.unlink(missing_ok=True)
    for old in directory.glob('*.json'):
        if old.stat().st_mtime < at - 14 * 86400:
            old.unlink(missing_ok=True)


def submit(private, limit, served, inputs):
    target = private.authorized_target
    pin = os.getenv('TAIKO_V3_APPROVED_SHA256')
    if (not pin or not os.getenv('TAIKO_V3_BUNDLE') or target.actor != target.principal
            or target.actor not in os.getenv('TAIKO_V3_REVIEWERS', '').split(',')
            or not _BUSY.acquire(blocking=False)):
        return
    at = int(time.time())

    def run():
        try:
            from taiko_bot.settings import get_settings
            from taiko_bot.runtime.player.center.recommendation_support.paths import ROOT
            capture(private, limit, served, ROOT / 'songs', get_settings().storage_dir, pin, at, inputs)
        except Exception as error:
            LOG.warning('Skipped V3 shadow (%s)', type(error).__name__)
        finally:
            _BUSY.release()

    try:
        Thread(target=run, daemon=True, name='recommendation-shadow').start()
    except RuntimeError:
        _BUSY.release()
