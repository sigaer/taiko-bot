"""Request-owned regional song/course projection for every song-progress view.

CN is the Wahlap roster; overseas is the independently attributed arcade
evidence, never the complement of CN. No player data or global region cache.
"""
from taiko_application.presentation import local
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import json
from pathlib import Path


class ProgressCatalogUnavailable(ValueError):
    pass


def valid_star(value):
    if type(value) is int:
        return value if 1 <= value <= 10 else None
    if isinstance(value, str) and value.isascii() and value.isdigit():
        number = int(value)
        return number if 1 <= number <= 10 else None
    return None


def region_for_source(source):
    if source == "hiroba":
        return "overseas"
    if source in ("wahlap", "manual"):
        return "cn"
    raise ProgressCatalogUnavailable("无法确认当前账户地区，请重新切换绑定账户后查询。")


@dataclass
class RegionalCatalog:
    region: str
    songs: dict
    charts: set

    @property
    def label(self):
        return {
            "cn": local("国行", "中国本土"), "jp": "日本", "asia": local("亚洲", "アジア"),
            "kr": local("韩国", "韓国"), "overseas": local("海外街机", "海外版"),
        }[self.region]


def _listed_in_market(proof, region):
    # Do not infer releases from missing flags or a rejected title match.
    for match in proof.get("matches") or ():
        if not isinstance(match, dict) or match.get("accepted") is not True:
            continue
        def clear(flag):
            return type(match.get(flag)) is int and match[flag] == 0
        if not clear("isDeleted"):
            continue
        if region == "jp" or (clear("isAsiaBanned") and (region != "kr" or clear("isKrBanned"))):
            return True
    return False


def overseas_levels(song, region="overseas"):
    """All five courses, before any query-specific filter. None means no supported snapshot."""
    proof = (song.get("arcade_availability") or {}).get("overseas") or {}
    if (proof.get("source") == "https://taiko.wiki/api/song"
            and proof.get("snapshot_sha256") and proof.get("freshness") in ("live", "cache")
            and isinstance(proof.get("levels"), dict)):
        if region != "overseas" and (str(song.get("shelf_status")) == "2" or not _listed_in_market(proof, region)):
            return {}
        return proof["levels"] if proof.get("status") == "available_candidate" else {}
    return None


def project_catalog(songs, raw, region):
    if region not in ("cn", "overseas", "jp", "asia", "kr"):
        raise ValueError("Unknown progress region")
    raw_by_id = {int(s["id"]): s for s in raw}
    projected, charts = {}, set()
    has_overseas_evidence = False
    for song in songs:
        sid = int(song["id"])
        if any("双打" in str(song.get(k) or "") for k in ("song_name", "song_name_jp")):
            continue
        proof = song.get("arcade_availability") or {}
        if region == "cn":
            cn = proof.get("cn")
            if cn is not None:
                levels = cn.get("levels", {}) if cn.get("status") == "available" else {}
            else:
                # The existing Wahlap raw catalog remains the CN course source
                # before the first evidence-bearing daily update.
                national = raw_by_id.get(sid, {})
                levels = {str(i): national.get(f"level_{i}") for i in range(1, 6)} if str(national.get("shelf_status")) == "0" else {}
        else:
            levels = overseas_levels(song, region)
            has_overseas_evidence |= levels is not None
            levels = levels or {}
        levels = {str(i): star for i in range(1, 6)
                  if (star := valid_star(levels.get(str(i)))) is not None}
        offered = {(sid, i) for i in (4, 5) if str(i) in levels}
        if not offered:
            continue
        # A projection for the domain query, never a write to the shared catalog.
        projected[sid] = {**song, "shelf_status": 0,
                          **{f"level_{i}": levels.get(str(i), "-") for i in range(1, 6)}}
        charts.update(offered)
    if region != "cn" and not has_overseas_evidence:
        raise ProgressCatalogUnavailable("海外曲库实装证据暂不可用，请等待曲库更新后重试。")
    return RegionalCatalog(region, projected, charts)


def _read(path):
    from .progress_data import load
    try:
        value = load(Path(path))
    except (OSError, ValueError, KeyError) as exc:
        raise ProgressCatalogUnavailable(f"进度曲库暂不可用（{path.stem}）。") from exc
    if not value:
        raise ProgressCatalogUnavailable(f"进度曲库为空（{path.stem}）。")
    return value


def read_catalog(path, region):
    path = Path(path)
    return project_catalog(_read(path), _read(path.with_name("song_data_raw.json")), region)


_current = ContextVar("taiko_regional_progress", default=None)


def scoped_catalog(path):
    current = _current.get()
    return current[1] if current and current[0] == Path(path) else None


@contextmanager
def progress_scope(path, source):
    with catalog_scope(path, region_for_source(source)) as catalog:
        yield catalog


@contextmanager
def catalog_scope(path, region):
    catalog = read_catalog(path, region)
    token = _current.set((Path(path), catalog))
    try:
        yield catalog
    finally:
        _current.reset(token)


class ProgressQueries:
    """Shared host adapter; domain queries consume already-filtered inputs."""
    def __init__(self, path):
        self.path = path

    def state(self):
        path = Path(self.path())
        return scoped_catalog(path) or read_catalog(path, "cn")

    def load_song_index(self):
        return self.state().songs

    def load_active_song_ids(self):
        return set(self.state().songs)

    def load_star_progress_chart_keys(self):
        return self.state().charts

    def label(self):
        return self.state().label

    def inputs(self, *, rating=False, static=False):
        from sakura_taiko_core.chart.progress_catalog import ProgressCatalogInputs
        state = self.state()
        base = Path(self.path()).parent
        entries, mapping = [], {}
        if rating:
            entries = _read(base / "rating_structured_with_ids.json")["songs"]
            entries = list(entries.values()) if isinstance(entries, dict) else entries
            entries = [e for e in entries if self._key(e) in state.charts]
        if static:
            raw = _read(base / "song_difficulty.json")
            mapping = {k: [v for v in values if type(v) is int and
                           ((v - 100000, 5) if v >= 100000 else (v, 4)) in state.charts]
                       for k, values in raw.items() if isinstance(values, list)}
        return ProgressCatalogInputs(song_index=state.songs, active_song_ids=set(state.songs),
                                     cn_available_chart_keys=state.charts,
                                     rating_entries=entries, static_progress_map=mapping)

    @staticmethod
    def _key(row):
        try:
            return int(row.get("id")), int(row.get("level"))
        except (TypeError, ValueError):
            return None

    def query_progress_items_by_star(self, value):
        from sakura_taiko_core.chart import progress_catalog as domain
        return domain.query_progress_items_by_star(value, catalog=self.inputs())

    def query_progress_items_by_const(self, value):
        from sakura_taiko_core.chart import progress_catalog as domain
        return domain.query_progress_items_by_const(value, catalog=self.inputs(rating=True))

    def query_progress_items_by_pass_const(self, value):
        from sakura_taiko_core.chart import progress_catalog as domain
        return domain.query_progress_items_by_pass_const(value, catalog=self.inputs(static=True))

    def available_star_progress_values(self):
        from sakura_taiko_core.chart import progress_catalog as domain
        return domain.available_star_progress_values(catalog=self.inputs())

    def available_const_progress_keys(self):
        from sakura_taiko_core.chart import progress_catalog as domain
        return domain.available_const_progress_keys(catalog=self.inputs(rating=True))

    def available_pass_progress_keys(self):
        from sakura_taiko_core.chart import progress_catalog as domain
        return domain.available_pass_progress_keys(catalog=self.inputs(static=True))
