"""Check rendered previews against the chart's audio before publishing a song."""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

_SAMPLE_RATE = 4000
# The drum bus can dominate a dense chart. Compare waveform, not volume or tags.
_MIN_CORRELATION = 0.35


def _decode(path: Path) -> np.ndarray:
    result = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(path),
         "-map", "0:a:0", "-ac", "1", "-ar", str(_SAMPLE_RATE), "-f", "f32le", "-"],
        capture_output=True,
    )
    if result.returncode:
        raise ValueError(f"cannot decode {path.name}: {result.stderr[-300:].decode(errors='replace')}")
    samples = np.frombuffer(result.stdout, dtype="<f4").astype(np.float64)
    if not samples.size or not np.isfinite(samples).all():
        raise ValueError(f"invalid audio: {path.name}")
    samples -= samples.mean()
    norm = np.sqrt(np.sum(samples * samples))
    if not norm:
        raise ValueError(f"silent audio: {path.name}")
    return samples / norm


def _correlation(source: np.ndarray, mix: np.ndarray) -> float:
    # Both signals are normalized over the full recording. A short matching
    # excerpt must not compensate for a missing end or an unrelated backing.
    extra = len(mix) - len(source)
    if extra < -_SAMPLE_RATE // 10:
        return 0.0
    overlap = min(len(source), len(mix))
    aligned = float(np.sum(source[:overlap] * mix[:overlap]))
    if aligned >= _MIN_CORRELATION or extra <= 0:
        return aligned
    # tja2audio prepends silence for negative note times. Only consider shifts
    # that fit the entire source within the mix (no circular wraparound).
    size = 1 << (len(mix) - 1).bit_length()
    spectrum = np.fft.rfft(mix, size) * np.fft.rfft(source, size).conj()
    return float(np.max(np.fft.irfft(spectrum, size)[:extra + 1]))


def verify_mixes(source: Path, mixes: dict[str, Path]) -> dict[str, float]:
    """Reject the entire mix batch before the first upload if any track fails."""
    reference = _decode(source)
    scores = {}
    for name, path in sorted(mixes.items()):
        score = _correlation(reference, _decode(path))
        if score < _MIN_CORRELATION:
            raise ValueError(f"mix source mismatch: {name}, correlation={score:.4f}")
        scores[name] = round(score, 5)
    return scores
