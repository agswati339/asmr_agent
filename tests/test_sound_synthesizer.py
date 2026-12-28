"""Tests for sound synthesis: each instrument's pitch, track length and shape,
repeatable output, no clipping, silence until the first sound, sound at each
event's time, the bouncing balls event-to-sound mapping, and a clear error for
a template with no sound module."""

import dataclasses
import wave

import numpy as np
import pytest

from asmr_agent.templates import bouncing_balls
from asmr_agent.templates.template_interface import SoundEvent
from asmr_agent.video_generation import bouncing_balls_sound, sound_synthesizer
from asmr_agent.video_generation.instrument_synthesis import (INSTRUMENTS, SAMPLE_RATE_HZ,
                                                             PlacedNote, note_frequency_hz)


@pytest.fixture(scope="module")
def simulation_result():
    settings = bouncing_balls.sample_params(np.random.default_rng(3), [])
    return bouncing_balls.simulate(settings, 3)


@pytest.fixture(scope="module")
def audio(simulation_result):
    return sound_synthesizer.synthesize_audio(simulation_result)


def strongest_frequency_hz(sound: np.ndarray) -> float:
    spectrum = np.abs(np.fft.rfft(sound * np.hanning(len(sound))))
    frequencies_hz = np.fft.rfftfreq(len(sound), 1 / SAMPLE_RATE_HZ)
    return float(frequencies_hz[np.argmax(spectrum)])


@pytest.mark.parametrize("instrument", sorted(INSTRUMENTS))
@pytest.mark.parametrize("note_midi", [57, 69, 81])
def test_instrument_plays_the_asked_pitch(instrument, note_midi):
    sound = INSTRUMENTS[instrument](note_midi)
    expected_hz = note_frequency_hz(note_midi)
    assert abs(strongest_frequency_hz(sound) - expected_hz) / expected_hz < 0.02
    assert np.max(np.abs(sound)) == pytest.approx(1.0)


def test_track_is_stereo_and_as_long_as_the_video(simulation_result, audio):
    assert audio.dtype == np.float32
    assert audio.shape == (round(simulation_result.duration_seconds * SAMPLE_RATE_HZ), 2)


def test_same_input_gives_identical_audio(simulation_result, audio):
    assert np.array_equal(sound_synthesizer.synthesize_audio(simulation_result), audio)


def test_peaks_stay_below_clipping(audio):
    peak = np.max(np.abs(audio))
    assert peak == pytest.approx(sound_synthesizer.PEAK_LEVEL, rel=1e-3)
    assert peak < 1.0


def test_silent_before_first_event_and_sound_after_each_event(simulation_result, audio):
    events = simulation_result.sound_events
    first_sample = round(events[0].time_seconds * SAMPLE_RATE_HZ)
    assert np.all(audio[:first_sample] == 0)
    window_samples = int(0.03 * SAMPLE_RATE_HZ)
    for event in events:
        start = round(event.time_seconds * SAMPLE_RATE_HZ)
        if start + window_samples <= len(audio) - sound_synthesizer.END_FADE_SECONDS * SAMPLE_RATE_HZ:
            assert np.max(np.abs(audio[start:start + window_samples])) > 0.005


def test_track_fades_to_silence_at_the_end():
    loud_note_near_end = [PlacedNote(9.9, "bell", 69, 1.0, 0.0)]
    audio = sound_synthesizer.mix_notes(loud_note_near_end, 10.0)
    assert np.all(audio[-1] == 0)


def test_pan_moves_sound_to_one_side():
    audio = sound_synthesizer.mix_notes([PlacedNote(0.0, "piano", 60, 1.0, -1.0)], 1.0)
    assert np.max(np.abs(audio[:, 0])) > 0.5
    assert np.max(np.abs(audio[:, 1])) < 1e-6


def test_overlapping_notes_are_capped():
    crowd = [PlacedNote(0.01 * index, "clink", 80, 1.0, 0.0) for index in range(20)]
    kept = sound_synthesizer._notes_within_overlap_limit(crowd)
    assert len(kept) == sound_synthesizer.MAX_OVERLAPPING_NOTES


def test_bouncing_balls_events_map_to_their_instruments(simulation_result):
    events = [SoundEvent(0.5, "drop", 0, 0.5), SoundEvent(1.0, "wall", 1, 0.8),
              SoundEvent(1.5, "ball", 1, 0.4), SoundEvent(2.0, "escape", 0, 0.8)]
    result = dataclasses.replace(simulation_result, sound_events=events)
    notes = bouncing_balls_sound.place_notes(result)
    scale_notes_midi = result.scene["notes_midi"]
    assert [(note.instrument, note.note_midi) for note in notes] == [
        ("piano", scale_notes_midi[0] - 12),
        ("piano", scale_notes_midi[1]),
        ("clink", scale_notes_midi[1] + 12),
        ("bell", max(scale_notes_midi)),
    ]
    assert all(-1 <= note.pan <= 1 and 0 < note.gain <= 1 for note in notes)


def test_unknown_template_gives_clear_error(simulation_result):
    other_scene = {**simulation_result.scene, "template": "no_such_template"}
    result = dataclasses.replace(simulation_result, scene=other_scene)
    with pytest.raises(sound_synthesizer.UnknownTemplateError):
        sound_synthesizer.synthesize_audio(result)


def test_preview_wav_is_48_khz_stereo(simulation_result, tmp_path):
    path = sound_synthesizer.save_preview_wav(simulation_result, tmp_path / "preview.wav")
    with wave.open(str(path), "rb") as wav_file:
        assert wav_file.getnchannels() == 2
        assert wav_file.getframerate() == SAMPLE_RATE_HZ
        assert wav_file.getnframes() == round(simulation_result.duration_seconds * SAMPLE_RATE_HZ)
