"""Sound choices for the bouncing balls template: which note plays for each event.

The bouncing balls simulation (templates/bouncing_balls.py) lists a sound
event for every drop, wall hit, ball-on-ball hit and escape, and gives the
notes of the video's musical scale in `scene["notes_midi"]`. This module turns
those events into placed notes (instrument, pitch, volume, stereo position),
following brain/spec.md (Sound Synthesis):

- drop: a soft piano note on the scale's root, an octave down.
- wall hit: a piano note; each ball keeps its own note of the scale.
- ball-on-ball hit: a clink on that ball's note, an octave up.
- escape: a bell on the scale's highest note, the payoff sound.

Volume follows the event's loudness; the stereo position follows the ball's
place across the screen. sound_synthesizer.py calls this module and mixes
the result; nothing else should need to.
"""

from asmr_agent.templates.bouncing_balls import FrameState
from asmr_agent.templates.template_interface import SimulationResult

from .instrument_synthesis import PlacedNote

# Relative volume of each event's sound, before the event's own loudness.
DROP_GAIN = 0.45
WALL_HIT_GAIN = 0.7
BALL_HIT_GAIN = 0.5
ESCAPE_GAIN = 0.8

LOUDNESS_CURVE_EXPONENT = 0.6   # below 1 lifts soft hits, so the mix stays even and gentle
STEREO_WIDTH = 0.6              # 1 = a ball at the screen edge plays fully from one side


def _ball_pan(result: SimulationResult, time_seconds: float, ball_id: int) -> float:
    """Left-right position of the ball at that moment, -STEREO_WIDTH to STEREO_WIDTH."""
    frames: list[FrameState] = result.frames
    frame_index = min(len(frames) - 1, max(0, round(time_seconds * result.frames_per_second)))
    for ball in frames[frame_index].balls:
        if ball.ball_id == ball_id:
            share_across_screen = ball.x_px / result.width_px   # 0 = left edge, 1 = right edge
            return max(-1.0, min(1.0, 2 * share_across_screen - 1)) * STEREO_WIDTH
    return 0.0


def place_notes(result: SimulationResult) -> list[PlacedNote]:
    """One placed note per sound event, in time order."""
    scale_notes_midi = result.scene["notes_midi"]
    root_note_midi = scale_notes_midi[0]
    placed_notes = []
    for event in result.sound_events:
        ball_note_midi = scale_notes_midi[event.object_id % len(scale_notes_midi)]
        if event.kind == "drop":
            instrument, note_midi, gain = "piano", root_note_midi - 12, DROP_GAIN
        elif event.kind == "wall":
            instrument, note_midi, gain = "piano", ball_note_midi, WALL_HIT_GAIN
        elif event.kind == "ball":
            instrument, note_midi, gain = "clink", ball_note_midi + 12, BALL_HIT_GAIN
        elif event.kind == "escape":
            instrument, note_midi, gain = "bell", max(scale_notes_midi), ESCAPE_GAIN
        else:
            raise ValueError(f"unknown bouncing balls sound event kind {event.kind!r}")
        placed_notes.append(PlacedNote(
            time_seconds=event.time_seconds,
            instrument=instrument,
            note_midi=note_midi,
            gain=gain * event.loudness ** LOUDNESS_CURVE_EXPONENT,
            pan=_ball_pan(result, event.time_seconds, event.object_id)))
    return placed_notes
