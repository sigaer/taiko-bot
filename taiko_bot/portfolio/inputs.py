"""Private, read-only recommendation inputs and current CN shelf."""
from contextlib import nullcontext
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path

from .acceptance import digest
from .bot import PUBLIC_FILES, catalog_stamp


def v2_dataset(path):
    """Use the same published charts as Rating, including the same ignored IDs."""
    from da2 import catalog
    if catalog.run_id():
        return catalog.v2_snapshot()
    return _offline_v2(path, stamp(path))


@lru_cache(maxsize=2)
def _offline_v2(path, file_stamp):
    from sakura_taiko_core.parser.v2_dataset import parse_v2_dataset_csv
    return parse_v2_dataset_csv(read_constants(path), loaded_at_monotonic=0)


def read_constants(path):
    from da2 import catalog
    if catalog.enabled(path):
        return catalog.read(path)
    if catalog.run_id():
        from da2 import compute
        return compute.document(path)
    return Path(path).read_text(encoding='utf-8-sig')


def read(path):
    from da2 import catalog
    if catalog.enabled(path):
        return catalog.read(path)
    if catalog.run_id():
        from da2 import compute
        return compute.document(path)
    with Path(path).open(encoding='utf-8') as stream:
        return json.load(stream)


def stamp(path):
    from da2 import catalog
    if catalog.enabled(path):
        return catalog.stamp(path)
    if catalog.run_id():
        from da2 import compute
        return compute.stamp(path)
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def catalog_reads():
    """One connection and one snapshot for the public catalog reads of a block."""
    from da2 import catalog, runtime
    return runtime.reading('catalog') if catalog.run_id() else nullcontext()


def stamps(paths, revision=None):
    """The stamps of one release. PostgreSQL answers all in a single read, or none when the release is known."""
    from da2 import catalog
    if revision is not None and catalog.run_id():
        return catalog.release_stamps(paths, revision)
    if paths and all(catalog.enabled(path) for path in paths):
        return catalog.stamps(paths)
    return tuple(stamp(path) for path in paths)


@lru_cache(maxsize=2)
def _revision(songs, stamps):
    return catalog_stamp(songs)


def revision(songs):
    from da2 import catalog
    if catalog.run_id():
        return catalog.revision()
    return _revision(songs, tuple(stamp(songs/name) for name in PUBLIC_FILES))


@lru_cache(maxsize=2)
def _shelf(songs, stamps, reconciled):
    from .cn_shelf import offered_stars, reconciled_stars
    merged, raw = (read(songs/name) for name in PUBLIC_FILES[:2])
    return frozenset(reconciled_stars(merged, raw) if reconciled else offered_stars(merged, raw))


def shelf(songs, policy_version=None, *, song_ids=None):
    from . import policy
    if policy_version is None:
        policy_version = policy.selected()
    from da2 import catalog
    if catalog.run_id():
        if song_ids is not None:
            from .cn_shelf import offered_stars, reconciled_stars
            merged, raw = catalog.sheet_songs(song_ids)
            if not merged or not raw:
                return frozenset()
            charts = reconciled_stars if policy_version == policy.R3 else offered_stars
            return frozenset(charts(merged, raw))
        stamps = catalog.stamps(PUBLIC_FILES[:2])
    else:
        stamps = tuple(stamp(songs/name) for name in PUBLIC_FILES[:2])
    return _shelf(songs, stamps, policy_version == policy.R3)


def player_inputs(root, player):
    path = root/'inputs'/('player-'+digest(player)+'.json')
    try:
        descriptor = read(path)
    except FileNotFoundError:
        return {}
    if descriptor['playerId'] != player:
        raise ValueError('incorrect player input binding')
    return descriptor


def accepted_portfolio(descriptor):
    """Read exactly the bytes bound by the final Owner receipt at input preparation."""
    path = descriptor.get('acceptedPortfolio')
    if not path:
        return None
    from da2 import compute
    if compute.run_id():
        if compute.stamp(path)[2] != descriptor.get('acceptedPortfolioSHA256'):
            raise ValueError('accepted portfolio differs from the Owner receipt')
        return compute.document(path)
    raw = Path(path).read_bytes()
    if sha256(raw).hexdigest() != descriptor.get('acceptedPortfolioSHA256'):
        raise ValueError('accepted portfolio differs from the Owner receipt')
    return json.loads(raw)


def action_row(chart, action):
    from .contracts import plain
    result = plain(action)
    result.update(title=chart.title, course=chart.course, stars=chart.stars, family=chart.family)
    result['actionId'] = action_id(result)
    return result


def action_id(row):
    return digest([row[key] for key in ('module','chart_id','kind','goal','lifecycle','target','challenge')])
