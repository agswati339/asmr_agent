"""Sound synthesizer entry point: turns any template's simulation result into an audio track.

Each template decides which notes its sound events play, in its own module in
this folder (for example bouncing_balls_sound.py). This file picks the right
one from `scene["template"]`, synthesizes the notes with
instrument_synthesis.py, and mixes them into one stereo track:

- `synthesize_audio` returns the whole track as a (samples, 2) float32 array
  at 48 kHz, exactly as long as the video, for the encoder (task 7) to mux
  with the frames.
- `save_preview_wav` writes the track as a WAV file, for listening by ear.

The mix keeps peaks safely below clipping (about -3 dBFS). Loudness is
normalised to about -14 LUFS later, when the video is encoded with ffmpeg
(see brain/spec.md, Sound Synthesis).
"""

import wave
from pathlib import Path
from typing import Callable

import numpy as np

from asmr_agent.templates.template_interface import SimulationResult

from . import bouncing_balls_sound
from .instrument_synthesis import INSTRUMENTS, SAMPLE_RATE_HZ, PlacedNote

CHANNEL_COUNT = 2
PEAK_LEVEL = 10 ** (-3 / 20)        # -3 dBFS: headroom left for the encoder
LIMITER_DRIVE = 1.5                 # how strongly the soft limiter rounds off the loudest peaks
MAX_OVERLAPPING_NOTES = 8           # a new note is skipped while this many still sound
NOTE_AUDIBLE_SECONDS = 1.0          # how long a note counts as "still sounding" for that limit
END_FADE_SECONDS = 0.3              # fade out the last moment so ringing notes do not cut off with a click

NotePlacer = Callable[[SimulationResult], list[PlacedNote]]

NOTE_PLACERS_BY_TEMPLATE: dict[str, NotePlacer] = {
    "bouncing_balls": bouncing_balls_sound.place_notes,
}


class UnknownTemplateError(ValueError):
    """No sound module exists for the simulation's template."""


def _notes_within_overlap_limit(placed_notes: list[PlacedNote]) -> list[PlacedNote]:
    kept_notes: list[PlacedNote] = []
    for note in sorted(placed_notes, key=lambda placed: placed.time_seconds):
        still_sounding = [kept for kept in kept_notes
                          if note.time_seconds - kept.time_seconds < NOTE_AUDIBLE_SECONDS]
        if len(still_sounding) < MAX_OVERLAPPING_NOTES:
            kept_notes.append(note)
    return kept_notes


def _left_right_gains(pan: float) -> tuple[float, float]:
    """Equal-power panning: the note sounds equally loud wherever it is placed."""
    angle = (pan + 1) * np.pi / 4
    return float(np.cos(angle)), float(np.sin(angle))


def _soft_limited(mix: np.ndarray) -> np.ndarray:
    """Round off the loudest peaks gently, then set the peak to PEAK_LEVEL."""
    peak = np.max(np.abs(mix))
    if peak == 0:
        return mix
    limited = np.tanh(LIMITER_DRIVE * mix / peak)
    return limited / np.max(np.abs(limited)) * PEAK_LEVEL


def mix_notes(placed_notes: list[PlacedNote], duration_seconds: float) -> np.ndarray:
    """Mix placed notes into a (samples, 2) float32 track exactly `duration_seconds` long."""
    total_samples = int(round(duration_seconds * SAMPLE_RATE_HZ))
    mix = np.zeros((total_samples, CHANNEL_COUNT), dtype=np.float64)
    for note in _notes_within_overlap_limit(placed_notes):
        start_sample = int(round(note.time_seconds * SAMPLE_RATE_HZ))
        if start_sample >= total_samples or note.gain <= 0:
            continue
        sound = INSTRUMENTS[note.instrument](note.note_midi)
        sound = sound[:total_samples - start_sample]
        left_gain, right_gain = _left_right_gains(note.pan)
        mix[start_sample:start_sample + len(sound), 0] += sound * note.gain * left_gain
        mix[start_sample:start_sample + len(sound), 1] += sound * note.gain * right_gain

    fade_samples = min(total_samples, int(END_FADE_SECONDS * SAMPLE_RATE_HZ))
    if fade_samples:
        mix[-fade_samples:] *= np.linspace(1.0, 0.0, fade_samples)[:, None]
    return _soft_limited(mix).astype(np.float32)


def synthesize_audio(result: SimulationResult) -> np.ndarray:
    """The video's whole audio track: (samples, 2) float32 at SAMPLE_RATE_HZ, values within -1..1."""
    template_name = result.scene.get("template")
    note_placer = NOTE_PLACERS_BY_TEMPLATE.get(template_name)
    if note_placer is None:
        raise UnknownTemplateError(f"no sound module for template {template_name!r}; "
                                   f"known: {sorted(NOTE_PLACERS_BY_TEMPLATE)}")
    return mix_notes(note_placer(result), result.duration_seconds)


def save_preview_wav(result: SimulationResult, path: Path) -> Path:
    """Write the audio track as a 16-bit stereo WAV file. Returns the path."""
    audio = synthesize_audio(result)
    path.parent.mkdir(parents=True, exist_ok=True)
    samples_16_bit = np.round(np.clip(audio, -1.0, 1.0) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as wav_file:
        wav_file.setnchannels(CHANNEL_COUNT)
        wav_file.setsampwidth(2)
        wav_file.setframerate(SAMPLE_RATE_HZ)
        wav_file.writeframes(samples_16_bit.tobytes())
    return path
