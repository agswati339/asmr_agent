"""Instrument synthesis: makes the piano, bell and clink sounds in code.

Every sound in the videos is generated here from sine waves, so no recorded
sample or sound library is used and there is nothing to license (see
brain/intent.md, Rights and Safety). This file only knows how to make one
note of one instrument. Which notes play, and when, is decided per template
(for example bouncing_balls_sound.py); sound_synthesizer.py mixes them.

The output is the same every time for the same input: there is no randomness,
so a video regenerated from its seed has identical audio.
"""

from dataclasses import dataclass
from functools import lru_cache

import numpy as np

SAMPLE_RATE_HZ = 48_000   # spec.md#video-format: AAC-LC, 48 kHz

A4_NOTE_MIDI = 69
A4_FREQUENCY_HZ = 440.0


@dataclass(frozen=True)
class PlacedNote:
    """One note of one instrument, placed in time and in the stereo field."""
    time_seconds: float   # when the note starts, from the start of the video
    instrument: str       # a key of INSTRUMENTS
    note_midi: int        # pitch as a MIDI number (60 = middle C)
    gain: float           # 0 (silent) to 1 (full)
    pan: float            # -1 (left) to 1 (right), 0 = centre


def note_frequency_hz(note_midi: int) -> float:
    return A4_FREQUENCY_HZ * 2 ** ((note_midi - A4_NOTE_MIDI) / 12)


def _time_axis_seconds(duration_seconds: float) -> np.ndarray:
    return np.arange(int(duration_seconds * SAMPLE_RATE_HZ)) / SAMPLE_RATE_HZ


def _attack_ramp(sample_count: int, attack_seconds: float) -> np.ndarray:
    """0 to 1 over the attack, then 1: stops a hard click at the note start."""
    attack_samples = max(1, int(attack_seconds * SAMPLE_RATE_HZ))
    ramp = np.ones(sample_count)
    ramp[:attack_samples] = np.linspace(0.0, 1.0, attack_samples, endpoint=False)
    return ramp


def _sum_of_decaying_partials(frequency_hz: float, partials: list[tuple[float, float, float]],
                              duration_seconds: float, attack_seconds: float) -> np.ndarray:
    """Each partial is (frequency ratio, amplitude, decay time in seconds)."""
    time_seconds = _time_axis_seconds(duration_seconds)
    nyquist_hz = SAMPLE_RATE_HZ / 2
    sound = np.zeros_like(time_seconds)
    for frequency_ratio, amplitude, decay_seconds in partials:
        partial_frequency_hz = frequency_hz * frequency_ratio
        if partial_frequency_hz >= nyquist_hz * 0.9:   # too high to play cleanly
            continue
        sound += (amplitude * np.exp(-time_seconds / decay_seconds)
                  * np.sin(2 * np.pi * partial_frequency_hz * time_seconds))
    sound *= _attack_ramp(len(sound), attack_seconds)
    return sound


def _peak_normalised(sound: np.ndarray) -> np.ndarray:
    peak = np.max(np.abs(sound))
    result = (sound / peak if peak > 0 else sound).astype(np.float32)
    result.setflags(write=False)   # cached and shared: nobody may change it
    return result


# --- instruments ---------------------------------------------------------------

PIANO_HARMONIC_COUNT = 8
PIANO_STRING_STIFFNESS = 0.0004   # real strings sound slightly sharp in the upper harmonics
PIANO_DURATION_SECONDS = 2.5
PIANO_BASE_DECAY_SECONDS = 0.9    # decay of the main tone at middle C; lower notes ring longer
PIANO_ATTACK_SECONDS = 0.004


@lru_cache(maxsize=256)
def piano(note_midi: int) -> np.ndarray:
    """A soft piano-like note: harmonics that fade, the higher ones faster."""
    frequency_hz = note_frequency_hz(note_midi)
    main_decay_seconds = PIANO_BASE_DECAY_SECONDS * float(np.clip((261.6 / frequency_hz) ** 0.5, 0.5, 2.0))
    partials = []
    for harmonic in range(1, PIANO_HARMONIC_COUNT + 1):
        frequency_ratio = harmonic * np.sqrt(1 + PIANO_STRING_STIFFNESS * harmonic ** 2)
        amplitude = 1.0 / harmonic ** 1.5
        decay_seconds = main_decay_seconds / (1 + 0.7 * (harmonic - 1))
        partials.append((frequency_ratio, amplitude, decay_seconds))
    return _peak_normalised(_sum_of_decaying_partials(
        frequency_hz, partials, PIANO_DURATION_SECONDS, PIANO_ATTACK_SECONDS))


# A struck bell's partials are not whole-number multiples of its pitch, which
# is what makes it sound like a bell. Ratios are relative to the "prime" tone,
# which is the pitch asked for.
BELL_PARTIALS = [
    # (frequency ratio, amplitude, decay seconds)
    (0.5, 0.35, 2.4),    # hum: low, long ring
    (1.0, 1.0, 1.6),     # prime: the note's pitch
    (1.183, 0.45, 1.1),  # tierce: the minor-third colour of a bell
    (1.506, 0.30, 0.9),  # quint
    (2.0, 0.40, 0.8),    # nominal
    (2.514, 0.18, 0.5),
    (2.662, 0.15, 0.45),
    (3.011, 0.10, 0.35),
]
BELL_DURATION_SECONDS = 3.0
BELL_ATTACK_SECONDS = 0.002


@lru_cache(maxsize=256)
def bell(note_midi: int) -> np.ndarray:
    """A small bell: bright inharmonic strike that rings for a few seconds."""
    return _peak_normalised(_sum_of_decaying_partials(
        note_frequency_hz(note_midi), BELL_PARTIALS, BELL_DURATION_SECONDS, BELL_ATTACK_SECONDS))


# Ratios loosely follow the vibration modes of a glass or a small metal bar.
CLINK_PARTIALS = [
    (1.0, 1.0, 0.12),
    (2.32, 0.5, 0.07),
    (4.25, 0.25, 0.04),
    (6.63, 0.12, 0.025),
]
CLINK_DURATION_SECONDS = 0.5
CLINK_ATTACK_SECONDS = 0.001


@lru_cache(maxsize=256)
def clink(note_midi: int) -> np.ndarray:
    """A short glassy clink: high, quick, almost no ring."""
    return _peak_normalised(_sum_of_decaying_partials(
        note_frequency_hz(note_midi), CLINK_PARTIALS, CLINK_DURATION_SECONDS, CLINK_ATTACK_SECONDS))


INSTRUMENTS = {
    "piano": piano,
    "bell": bell,
    "clink": clink,
}
