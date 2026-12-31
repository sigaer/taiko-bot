"""Offline preview publication checks with synthetic non-musical signals."""
from pathlib import Path
import subprocess

import numpy as np
import pytest

from taiko_bot.offline import ese_audio_sync as sync
from taiko_bot.offline.mix_verification import verify_mixes


@pytest.fixture(autouse=True)
def fake_decoder(monkeypatch):
    # Offline tests use synthetic PCM and never launch a child process.
    def decode(args, **kwargs):
        assert args[0] == "ffmpeg" and args[-2:] == ["f32le", "-"]
        raw = Path(args[args.index("-i") + 1]).read_bytes()
        return subprocess.CompletedProcess(args, int(raw == b"invalid"), raw, b"decode error")

    monkeypatch.setattr(subprocess, "run", decode)


def write_audio(path, samples):
    path.write_bytes(np.asarray(samples, dtype="<f4").tobytes())
    return path


def noise(seed):
    return np.random.default_rng(seed).normal(0, 2400, 32000)


def test_mixed_audio_with_gain_and_leading_pad(tmp_path):
    source = write_audio(tmp_path / "source.wav", noise(1))
    mixed = np.pad(noise(1) * 0.7 + noise(2) * 0.4, (4000, 800))
    target = write_audio(tmp_path / "1_ONI.mp3", mixed)
    assert verify_mixes(source, {target.name: target})[target.name] > 0.75


@pytest.mark.parametrize("case", ["wrong", "silent", "broken", "truncated"])
def test_reject_unusable_or_unrelated_audio(tmp_path, case):
    source = write_audio(tmp_path / "source.wav", noise(1))
    target = tmp_path / "1_ONI.wav"
    if case == "broken":
        target.write_bytes(b"invalid")
    else:
        write_audio(target, {"silent": np.zeros(32000), "wrong": noise(2),
                             "truncated": noise(1)[:16000]}[case])
    with pytest.raises(ValueError):
        verify_mixes(source, {target.name: target})


@pytest.mark.parametrize("case", ["valid", "missing", "wrong_branch", "wrong_catalog"])
def test_check_all_requested_branches_before_any_upload(tmp_path, monkeypatch, case):
    source = write_audio(tmp_path / "source.wav", noise(1))
    chart = tmp_path / "test.tja"
    chart.write_text("TITLE:Test\nWAVE:source.wav\n")
    names = ["1_ONI_普通.mp3", "1_ONI_达人.mp3"]
    candidate = {
        "song": {"id": 1, "audio_path": "other.wav" if case == "wrong_catalog" else source.name},
        "titleja": "Test", "tja_path": chart, "music_path": source, "wave_field": source.name,
        "missing_mix": set(names), "missing_drum": set(), "missing_pure": set(),
        "output_mapping": dict(zip(names, ["a.wav", "b.wav"])),
    }
    uploads = []

    def render(stage, directory, mix_music):
        assert mix_music and case != "wrong_catalog"
        directory.mkdir()
        write_audio(directory / "a.wav", noise(1))
        if case != "missing":
            write_audio(directory / "b.wav", noise(2 if case == "wrong_branch" else 1))

    def upload(prefix, files, dry_run):
        assert prefix == sync.OSS_MIX_AUDIO_PREFIX
        uploads.extend(files)
        return [], []

    write_audio(tmp_path / "other.wav", noise(3))
    monkeypatch.setattr(sync, "_run_tja2audio", render)
    monkeypatch.setattr(sync, "_upload_outputs", upload)
    result = sync._process_candidate(candidate, repo_path=tmp_path)
    if case == "valid":
        assert result["success"] and set(uploads) == set(names)
        assert set(result["mix_correlations"]) == set(names)
    else:
        expected = {"wrong_catalog": "source_precheck", "wrong_branch": "mix_verify",
                    "missing": "mix_standardize"}
        assert not result["success"] and uploads == []
        assert result["failed"][0]["stage"] == expected[case]
