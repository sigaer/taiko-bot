"""Verified OurTaiko resource downloads, separate from the maintained ESE checkout."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit

import requests

from taiko_bot.ourtaiko_site import DISTRIBUTION_API, OFFICIAL_API

from .paths import CHARTS

SOURCE_NAME = "ourtaiko"


def resource_root(runtime_root):
    local = Path(runtime_root) / "assets/catalog_sources/ourtaiko"
    if local.resolve() == Path("/home/sigaer/taiko/assets/catalog_sources/ourtaiko"):
        return CHARTS / SOURCE_NAME
    return local


def catalog_resource_root(song, ese_root, *, runtime_root=None):
    if song.get("resource_source") == SOURCE_NAME:
        if runtime_root is None:
            from .paths import root
            runtime_root = root()
        return resource_root(runtime_root)
    return Path(ese_root)


def file_hash(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def download_file(descriptor, destination, *, maximum, session):
    digest, size, url = descriptor["sha256"], descriptor["size"], descriptor["url"]
    parsed = urlsplit(url)
    prefix = {'distrib.ourtaiko.org': '/database/',
              'static.sakura-bot.cn': '/ourtaiko/database/'}.get(parsed.netloc)
    if (not re.fullmatch(r"[a-f0-9]{64}", digest) or type(size) is not int or not 0 < size <= maximum
            or parsed.scheme != "https" or prefix is None
            or parsed.username or parsed.password
            or not re.fullmatch(re.escape(prefix or '') + digest + r"\.[a-z0-9]+", parsed.path)):
        raise ValueError("Invalid OurTaiko resource manifest")
    path = Path(destination)
    if path.resolve().is_relative_to(CHARTS.resolve()):
        raise ValueError("Use an isolated download directory outside the published catalog")
    if path.is_file() and path.stat().st_size == size and file_hash(path) == digest:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".download-", dir=path.parent)
    try:
        observed, hashed = 0, hashlib.sha256()
        with os.fdopen(fd, "wb") as output:
            with session.get(url, stream=True, timeout=(10, 30), allow_redirects=False) as response:
                response.raise_for_status()
                if response.status_code != 200:
                    raise ValueError("Unexpected OurTaiko download response")
                for block in response.iter_content(65536):
                    observed += len(block)
                    if observed > size or observed > maximum:
                        raise ValueError("OurTaiko resource size exceeded")
                    output.write(block); hashed.update(block)
            if observed != size or hashed.hexdigest() != digest:
                raise ValueError("OurTaiko resource integrity mismatch")
            output.flush(); os.fsync(output.fileno()); os.fchmod(output.fileno(), 0o644)
        os.replace(temporary, path)
        return path
    finally:
        Path(temporary).unlink(missing_ok=True)


def read_json(session, url):
    response = session.get(url, timeout=(10, 30))
    response.raise_for_status()
    return response.json()


def download_resource(descriptor, destination, *, distribution, maximum, session):
    """Download a manifest's file from the site's nearest root, else from its canonical one."""
    def fetch(root):
        return download_file({**descriptor, "url": root + descriptor["path"]},
                             destination, maximum=maximum, session=session)

    nearest, canonical = distribution["baseUrl"], distribution["canonicalBaseUrl"]
    try:
        return fetch(nearest)
    except (requests.RequestException, ValueError):
        if nearest == canonical:
            raise
        return fetch(canonical)


def download_chart_resources(chart, runtime_root):
    source = chart["id"]
    if not re.fullmatch(r"[a-f0-9]{32}", source):
        raise ValueError("Invalid OurTaiko source ID")
    if not chart.get("hasFiles"):
        raise ValueError("OurTaiko has no resource files")
    with requests.Session() as session:
        payload = read_json(session, f"{OFFICIAL_API}/charts/{source}/resources")
        if payload.get("chartId") != source:
            raise ValueError("OurTaiko resource identity mismatch")
        resources = payload["resources"]
        distribution = read_json(session, DISTRIBUTION_API)
        directory = resource_root(runtime_root) / source
        if directory.resolve().is_relative_to(CHARTS.resolve()):
            raise ValueError("Use an isolated staging root for chart downloads")
        tja = resources["tja"]
        tja_path = download_resource(tja, directory / (tja["sha256"] + ".tja"), distribution=distribution,
                                     maximum=2 * 1024**2, session=session)
        from .tja_roll_parser import read_tja_text
        from .catalog_resources import single_levels
        from .ourtaiko_catalog import chart_levels
        text = read_tja_text(str(tja_path))
        levels = single_levels(text)
        if any(levels.get(course) != level for course, level in chart_levels(chart).items()):
            raise ValueError("OurTaiko chart course identity mismatch")
        wave = re.search(r"^\s*WAVE\s*:(.+?)\s*$", text, re.M | re.I)
        if not wave or wave.group(1) in (".", "..") or "\0" in wave.group(1) or Path(wave.group(1)).name != wave.group(1) or "\\" in wave.group(1):
            raise ValueError("Unsafe or missing OurTaiko WAVE filename")
        audio = resources["audio"]
        suffix = Path(audio["path"]).suffix.lower()
        if suffix not in (".ogg", ".mp3", ".wav"):
            raise ValueError("Unsupported OurTaiko audio resource")
        audio_path = download_resource(audio, directory / wave.group(1), distribution=distribution,
                                       maximum=32 * 1024**2, session=session)
        return {"resource_source": SOURCE_NAME, "resource_revision": chart.get("updateAt"),
                "tja_path": tja_path.relative_to(resource_root(runtime_root)).as_posix(),
                "audio_path": audio_path.relative_to(resource_root(runtime_root)).as_posix(),
                "tja_sha256": tja["sha256"], "audio_sha256": audio["sha256"]}
