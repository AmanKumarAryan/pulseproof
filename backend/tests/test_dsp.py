import numpy as np
import pytest

from pulseproof.dsp import heart_rate, pos

FS = 30.0
SKIN = np.array([180.0, 130.0, 110.0])
PULSE_DIR = np.array([0.33, 0.77, 0.53])  # blood-volume colour direction


def synth_face(bpm: float, seconds: float, noise: float = 0.05, seed: int = 0, delay: float = 0.0, pulse: bool = True):
    """Mean skin colour of one patch: PPG-shaped pulse + lighting flicker + sensor noise."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * FS)) / FS
    beats = np.arange(0.3, seconds + 1, 60 / bpm) + delay
    p = np.zeros_like(t)
    for b in beats:
        d = t - b
        p += np.exp(-((d - 0.1) ** 2) / (2 * 0.06**2)) + 0.4 * np.exp(-((d - 0.4) ** 2) / (2 * 0.1**2))
    if not pulse:
        p[:] = 0
    illum = 1 + 0.01 * np.sin(2 * np.pi * 0.05 * t) + 0.003 * rng.standard_normal(len(t))
    rgb = SKIN * (1 + 0.003 * p[:, None] * PULSE_DIR) * illum[:, None] + noise * rng.standard_normal((len(t), 3))
    return t, rgb


@pytest.mark.parametrize("bpm", [55, 72, 95, 130])
def test_pos_recovers_heart_rate(bpm):
    _, rgb = synth_face(bpm, 12, seed=bpm)
    est, snr, _ = heart_rate(pos(rgb, FS), FS)
    assert abs(est - bpm) < 2
    assert snr > -2


def test_no_pulse_gives_low_snr():
    _, real = synth_face(70, 12, seed=1)
    _, fake = synth_face(70, 12, seed=1, pulse=False)
    assert heart_rate(pos(fake, FS), FS)[1] < heart_rate(pos(real, FS), FS)[1] - 5
