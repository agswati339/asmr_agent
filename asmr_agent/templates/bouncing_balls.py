"""Bouncing balls template: balls drop into a rotating arena and try to escape.

The scene: an arena (circle, rounded square or hexagon) sits in the middle of
the screen with one gap in its wall. Balls drop in one after another, faster as
the video goes on, and bounce around. A ball that finds the gap escapes and
falls away; a ball that has not escaped within its escape window fades out.

This module follows the template interface in template_interface.py:

- `sample_params` picks the settings for one video (shape, gap size, gravity,
  colours, musical scale and so on), preferring settings unlike past videos.
- `simulate` runs the physics with pymunk and returns, for every frame, where
  each ball is, plus a sound event for each drop, hit and escape.

It does not draw images or make audio; video_generation/ does that.
The allowed range of every setting is recorded in brain/spec.md
(Template: Bouncing Balls).
"""

import json
import math
from dataclasses import dataclass
from typing import Any, Iterable

import numpy as np
import pymunk

from .template_interface import (FRAMES_PER_SECOND, SAFE_MARGIN_BOTTOM_PX,
                                 SAFE_MARGIN_RIGHT_PX, SAFE_MARGIN_TOP_PX,
                                 VIDEO_HEIGHT_PX, VIDEO_WIDTH_PX,
                                 SimulationResult, SoundEvent)

TEMPLATE_NAME = "bouncing_balls"
SETTINGS_VERSION = 1   # bump when the settings below change meaning

# --- settings a video can vary ----------------------------------------------

ARENA_SHAPES = ("circle", "rounded_square", "hexagon")

COLOR_PALETTES = {
    "midnight": {"background_color": "#05060f", "wall_color": "#3a4a8c",
                 "ball_colors": ["#4f7cff", "#7a5cff", "#9fb4ff", "#5ad1ff"]},
    "violet":   {"background_color": "#0a0612", "wall_color": "#5b3a8c",
                 "ball_colors": ["#a066ff", "#d08cff", "#6f5cff", "#ff8cd9"]},
    "deep_sea": {"background_color": "#030a10", "wall_color": "#1f5a73",
                 "ball_colors": ["#2fb3c9", "#4f7cff", "#8ce0ff", "#6a7dff"]},
    "dusk":     {"background_color": "#0b0710", "wall_color": "#4a3a6e",
                 "ball_colors": ["#ff9f6e", "#b07cff", "#6e8cff", "#ffd36e"]},
}

# Each scale lists its notes as semitones above the root note.
MUSICAL_SCALES = {
    "major_pentatonic": [0, 2, 4, 7, 9],
    "minor_pentatonic": [0, 3, 5, 7, 10],
    "lydian": [0, 2, 4, 6, 7, 9, 11],
    "dorian": [0, 2, 3, 5, 7, 9, 10],
}

# Number settings: (lowest, highest) allowed value.
NUMBER_SETTING_RANGES = {
    "duration_seconds": (10.0, 15.0),
    "rotation_speed_radians_per_second": (0.0, 0.6),
    "gap_share_of_wall": (0.08, 0.20),
    "first_drop_interval_seconds": (2.5, 4.0),
    "drop_interval_shrink_factor": (0.85, 0.95),   # each wait = previous wait x this
    "escape_window_seconds": (3.0, 5.0),
    "gravity_px_per_second_squared": (600.0, 1400.0),
    "bounciness": (0.85, 0.98),                    # 1 = no energy lost on a bounce
    "ball_radius_px": (25.0, 50.0),
}

# Choice settings: picked from a list. Two videos differ fully if these differ.
CHOICE_SETTINGS = ("arena_shape", "color_palette", "musical_scale", "rotation_direction")

ROOT_NOTE_MIDI_RANGE = (57, 69)   # A3 to A4

# --- fixed behaviour ----------------------------------------------------------

CANDIDATE_COUNT = 16                       # sample_params draws this many, keeps the most different
PHYSICS_STEPS_PER_FRAME = 8                # 240 steps a second, so fast balls do not pass through walls
FIRST_BALL_DROP_SECONDS = 0.3              # so the video does not open on an empty arena
SHORTEST_DROP_INTERVAL_SECONDS = 1.0
NO_DROPS_IN_LAST_SECONDS = 1.0
FADE_OUT_SECONDS = 0.5
MAX_BALL_SPEED_PX_PER_SECOND = 2500.0
WALL_PIECE_COUNT = 96                      # the wall is built from this many straight pieces
WALL_THICKNESS_PX = 4.0
MIN_SECONDS_BETWEEN_SOUNDS_PER_BALL = 0.05 # one contact should not make many sounds
IMPACT_FOR_FULL_LOUDNESS = 1500.0          # collision impulse (per unit mass) that gives loudness 1
QUIETEST_HIT_LOUDNESS = 0.05               # softer hits make no sound
DROP_LOUDNESS = 0.5
ESCAPE_LOUDNESS = 0.8

# Arena position: centred in the safe zone, and small enough that a ball
# inside it never crosses a safe-zone margin.
ARENA_CENTER_X_PX = (VIDEO_WIDTH_PX - SAFE_MARGIN_RIGHT_PX) / 2
ARENA_CENTER_Y_PX = SAFE_MARGIN_TOP_PX + (VIDEO_HEIGHT_PX - SAFE_MARGIN_TOP_PX - SAFE_MARGIN_BOTTOM_PX) / 2
ARENA_MAX_RADIUS_PX = 420.0                # farthest point of the wall from the centre, for every shape

# pymunk tags shapes with a number so collision handlers know what hit what.
WALL_COLLISION_TYPE = 1
BALL_COLLISION_TYPE = 2


# --- what one frame holds -----------------------------------------------------

@dataclass(frozen=True)
class BallState:
    """One ball on one frame."""
    ball_id: int
    x_px: float
    y_px: float
    radius_px: float
    color: str           # "#rrggbb"
    opacity: float       # 1 = solid, 0 = invisible (used while fading out)
    has_escaped: bool


@dataclass(frozen=True)
class FrameState:
    """Everything that moves, on one frame."""
    time_seconds: float
    arena_rotation_radians: float   # how far the arena has turned about its centre
    balls: tuple[BallState, ...]


# --- choosing settings --------------------------------------------------------

def _draw_random_settings(random_generator: np.random.Generator) -> dict[str, Any]:
    settings: dict[str, Any] = {"settings_version": SETTINGS_VERSION}
    for name, (lowest, highest) in NUMBER_SETTING_RANGES.items():
        settings[name] = round(float(random_generator.uniform(lowest, highest)), 3)
    settings["arena_shape"] = str(random_generator.choice(ARENA_SHAPES))
    settings["color_palette"] = str(random_generator.choice(list(COLOR_PALETTES)))
    settings["musical_scale"] = str(random_generator.choice(list(MUSICAL_SCALES)))
    settings["root_note_midi"] = int(random_generator.integers(ROOT_NOTE_MIDI_RANGE[0],
                                                               ROOT_NOTE_MIDI_RANGE[1] + 1))
    settings["rotation_direction"] = int(random_generator.choice([-1, 1]))   # -1 anticlockwise, 1 clockwise
    settings["gap_center_angle_radians"] = round(float(random_generator.uniform(0, 2 * math.pi)), 3)
    return settings


def _settings_from_past_video(past_video: Any) -> dict[str, Any] | None:
    """Accept a settings dict, or a database row whose params_json holds the settings."""
    if isinstance(past_video, dict) and "params_json" not in past_video:
        return past_video
    try:
        settings_json = past_video["params_json"]
    except (KeyError, IndexError, TypeError):
        return None
    return json.loads(settings_json) if settings_json else None


def settings_difference(first: dict[str, Any], second: dict[str, Any]) -> float:
    """How different two videos' settings are: 0 = identical, 1 = completely different.

    Each setting's difference is scaled to 0..1, then all are averaged equally.
    """
    differences = []
    for name, (lowest, highest) in NUMBER_SETTING_RANGES.items():
        if name in first and name in second:
            differences.append(min(1.0, abs(first[name] - second[name]) / (highest - lowest)))
    for name in CHOICE_SETTINGS:
        if name in first and name in second:
            differences.append(0.0 if first[name] == second[name] else 1.0)
    return sum(differences) / len(differences) if differences else 1.0


def sample_params(random_generator: np.random.Generator,
                  past_videos: Iterable[Any] = ()) -> dict[str, Any]:
    """Pick settings for one video, preferring ones least like past videos.

    There is no pass/fail limit here; that is the uniqueness check's job.
    """
    past_settings = [s for s in (_settings_from_past_video(v) for v in past_videos) if s]
    if not past_settings:
        return _draw_random_settings(random_generator)
    candidates = [_draw_random_settings(random_generator) for _ in range(CANDIDATE_COUNT)]
    return max(candidates, key=lambda candidate: min(
        settings_difference(candidate, past) for past in past_settings))


def available_notes_midi(settings: dict[str, Any]) -> list[int]:
    """Notes the sound step may play: two octaves of the chosen scale, as MIDI numbers."""
    root = settings["root_note_midi"]
    scale = MUSICAL_SCALES[settings["musical_scale"]]
    return [root + octave * 12 + semitones for octave in (0, 1) for semitones in scale]


# --- arena shape --------------------------------------------------------------

def _wall_distance_from_center(arena_shape: str, angle_radians: float) -> float:
    """How far the wall is from the arena centre in a given direction."""
    if arena_shape == "circle":
        return ARENA_MAX_RADIUS_PX
    if arena_shape == "hexagon":   # corners at ARENA_MAX_RADIUS_PX
        angle_from_side_middle = (angle_radians % (math.pi / 3)) - math.pi / 6
        return ARENA_MAX_RADIUS_PX * math.cos(math.pi / 6) / math.cos(angle_from_side_middle)
    # Rounded square, drawn as a superellipse; corners at ARENA_MAX_RADIUS_PX.
    roundness = 6.0   # higher = sharper corners
    cos_part, sin_part = abs(math.cos(angle_radians)), abs(math.sin(angle_radians))
    corner_scale = 2 ** (1 / roundness) * math.sqrt(0.5)
    return (ARENA_MAX_RADIUS_PX * corner_scale
            / (cos_part ** roundness + sin_part ** roundness) ** (1 / roundness))


def _angle_between(first_radians: float, second_radians: float) -> float:
    """Smallest angle between two directions, 0 to pi."""
    return abs((first_radians - second_radians + math.pi) % (2 * math.pi) - math.pi)


Point = tuple[float, float]


def wall_pieces(settings: dict[str, Any]) -> list[tuple[Point, Point]]:
    """The wall as straight pieces (start, end), with the gap left out.

    Coordinates are relative to the arena centre, with y pointing down like
    screen pixels. The renderer rotates them by the frame's arena rotation.
    """
    corners = []
    for index in range(WALL_PIECE_COUNT):
        angle = 2 * math.pi * index / WALL_PIECE_COUNT
        distance = _wall_distance_from_center(settings["arena_shape"], angle)
        corners.append((angle, (distance * math.cos(angle), distance * math.sin(angle))))

    half_gap_radians = math.pi * settings["gap_share_of_wall"]
    pieces = []
    for index in range(WALL_PIECE_COUNT):
        (start_angle, start), (_, end) = corners[index], corners[(index + 1) % WALL_PIECE_COUNT]
        piece_middle_angle = start_angle + math.pi / WALL_PIECE_COUNT
        if _angle_between(piece_middle_angle, settings["gap_center_angle_radians"]) < half_gap_radians:
            continue   # this piece is part of the gap
        pieces.append((start, end))
    return pieces


# --- simulation ---------------------------------------------------------------

def _ball_drop_times(settings: dict[str, Any]) -> list[float]:
    """When each ball drops in. The wait between drops shrinks, so the pace picks up."""
    drop_times = []
    time_seconds = FIRST_BALL_DROP_SECONDS
    wait_seconds = settings["first_drop_interval_seconds"]
    while time_seconds < settings["duration_seconds"] - NO_DROPS_IN_LAST_SECONDS:
        drop_times.append(round(time_seconds, 4))
        time_seconds += wait_seconds
        wait_seconds = max(SHORTEST_DROP_INTERVAL_SECONDS,
                           wait_seconds * settings["drop_interval_shrink_factor"])
    return drop_times


def simulate(params: dict[str, Any], seed: int) -> SimulationResult:
    """Run the scene with these settings. The same settings and seed give the same result."""
    settings = params
    random_generator = np.random.default_rng(seed)
    palette = COLOR_PALETTES[settings["color_palette"]]
    physics_step_seconds = 1.0 / (FRAMES_PER_SECOND * PHYSICS_STEPS_PER_FRAME)
    frame_count = int(round(settings["duration_seconds"] * FRAMES_PER_SECOND))
    ball_radius_px = settings["ball_radius_px"]

    space = pymunk.Space()
    space.gravity = (0.0, settings["gravity_px_per_second_squared"])   # y down, like screen pixels

    # The arena wall is moved by code, not by physics (a "kinematic" body).
    arena = pymunk.Body(body_type=pymunk.Body.KINEMATIC)
    arena.position = (ARENA_CENTER_X_PX, ARENA_CENTER_Y_PX)
    arena.angular_velocity = (settings["rotation_speed_radians_per_second"]
                              * settings["rotation_direction"])
    space.add(arena)
    pieces = wall_pieces(settings)
    for start, end in pieces:
        wall = pymunk.Segment(arena, start, end, WALL_THICKNESS_PX)
        wall.elasticity, wall.friction = 1.0, 0.0
        wall.collision_type = WALL_COLLISION_TYPE
        space.add(wall)

    # ball_id -> {"body", "shape", "color", "dropped_at", "escaped_at", "fading_since"}
    live_balls: dict[int, dict[str, Any]] = {}
    sound_events: list[SoundEvent] = []
    last_sound_time_by_ball: dict[int, float] = {}
    clock = {"seconds": 0.0}   # physics time, read inside the collision handler

    def limit_ball_speed(body, gravity, damping, step_seconds):
        pymunk.Body.update_velocity(body, gravity, damping, step_seconds)
        if body.velocity.length > MAX_BALL_SPEED_PX_PER_SECOND:
            body.velocity = body.velocity.scale_to_length(MAX_BALL_SPEED_PX_PER_SECOND)

    def record_hit_sound(arbiter, _space, _data):
        if not arbiter.is_first_contact:
            return
        ball_shapes = [s for s in arbiter.shapes if s.collision_type == BALL_COLLISION_TYPE]
        kind = "ball" if len(ball_shapes) == 2 else "wall"
        ball_id = ball_shapes[0].ball_id
        now_seconds = clock["seconds"]
        if now_seconds - last_sound_time_by_ball.get(ball_id, -1.0) < MIN_SECONDS_BETWEEN_SOUNDS_PER_BALL:
            return
        impact = arbiter.total_impulse.length / ball_shapes[0].body.mass
        loudness = min(1.0, impact / IMPACT_FOR_FULL_LOUDNESS)
        if loudness < QUIETEST_HIT_LOUDNESS:
            return
        last_sound_time_by_ball[ball_id] = now_seconds
        sound_events.append(SoundEvent(round(now_seconds, 4), kind, ball_id, round(loudness, 3)))

    space.on_collision(BALL_COLLISION_TYPE, WALL_COLLISION_TYPE, post_solve=record_hit_sound)
    space.on_collision(BALL_COLLISION_TYPE, BALL_COLLISION_TYPE, post_solve=record_hit_sound)

    drops_remaining = _ball_drop_times(settings)
    next_ball_id = 0
    frames: list[FrameState] = []

    for frame_index in range(frame_count):
        frame_time = frame_index / FRAMES_PER_SECOND

        # Drop in any balls due by this frame.
        while drops_remaining and drops_remaining[0] <= frame_time + 1e-9:
            drops_remaining.pop(0)
            body = pymunk.Body(1.0, pymunk.moment_for_circle(1.0, 0, ball_radius_px))
            body.position = (
                ARENA_CENTER_X_PX + random_generator.uniform(-0.25, 0.25) * ARENA_MAX_RADIUS_PX,
                ARENA_CENTER_Y_PX - 0.5 * ARENA_MAX_RADIUS_PX)
            body.velocity = (random_generator.uniform(-300, 300), random_generator.uniform(-100, 100))
            body.velocity_func = limit_ball_speed
            shape = pymunk.Circle(body, ball_radius_px)
            shape.elasticity, shape.friction = settings["bounciness"], 0.0
            shape.collision_type = BALL_COLLISION_TYPE
            shape.ball_id = next_ball_id
            space.add(body, shape)
            ball_colors = palette["ball_colors"]
            live_balls[next_ball_id] = {
                "body": body, "shape": shape,
                "color": ball_colors[next_ball_id % len(ball_colors)],
                "dropped_at": frame_time, "escaped_at": None, "fading_since": None}
            sound_events.append(SoundEvent(round(frame_time, 4), "drop", next_ball_id, DROP_LOUDNESS))
            next_ball_id += 1

        # Check escapes and fade-outs, then record where every ball is.
        ball_states = []
        for ball_id, ball in list(live_balls.items()):
            body = ball["body"]
            still_in_play = ball["escaped_at"] is None and ball["fading_since"] is None

            offset = body.position - arena.position
            angle_in_arena = math.atan2(offset.y, offset.x) - arena.angle
            wall_distance = _wall_distance_from_center(settings["arena_shape"], angle_in_arena)
            if still_in_play and offset.length > wall_distance + WALL_THICKNESS_PX:
                ball["escaped_at"] = frame_time
                sound_events.append(SoundEvent(round(frame_time, 4), "escape", ball_id, ESCAPE_LOUDNESS))
                space.remove(ball["shape"])   # outside the arena: no more hits
                still_in_play = False

            if still_in_play and frame_time - ball["dropped_at"] >= settings["escape_window_seconds"]:
                ball["fading_since"] = frame_time
                space.remove(ball["shape"])

            opacity = 1.0
            if ball["fading_since"] is not None:
                opacity = 1.0 - (frame_time - ball["fading_since"]) / FADE_OUT_SECONDS
            x_px, y_px = body.position
            fell_off_screen = ball["escaped_at"] is not None and y_px - ball_radius_px > VIDEO_HEIGHT_PX
            if opacity <= 0 or fell_off_screen:
                space.remove(body)
                del live_balls[ball_id]
                continue
            ball_states.append(BallState(ball_id, round(x_px, 2), round(y_px, 2), ball_radius_px,
                                         ball["color"], round(opacity, 3),
                                         ball["escaped_at"] is not None))
        frames.append(FrameState(round(frame_time, 4), round(arena.angle, 5), tuple(ball_states)))

        for _ in range(PHYSICS_STEPS_PER_FRAME):
            space.step(physics_step_seconds)
            clock["seconds"] += physics_step_seconds
            for ball in live_balls.values():   # fading balls hold still
                if ball["fading_since"] is not None:
                    ball["body"].velocity = (0, 0)

    scene = {
        "template": TEMPLATE_NAME,
        "arena_center_px": (ARENA_CENTER_X_PX, ARENA_CENTER_Y_PX),
        "wall_pieces": pieces,
        "wall_thickness_px": WALL_THICKNESS_PX,
        "background_color": palette["background_color"],
        "wall_color": palette["wall_color"],
        "notes_midi": available_notes_midi(settings),
    }
    return SimulationResult(
        frames_per_second=FRAMES_PER_SECOND,
        duration_seconds=frame_count / FRAMES_PER_SECOND,
        width_px=VIDEO_WIDTH_PX,
        height_px=VIDEO_HEIGHT_PX,
        scene=scene,
        frames=frames,
        sound_events=sorted(sound_events, key=lambda event: event.time_seconds))


class BouncingBalls:
    """This template as one object, for code that handles templates generically."""
    name = TEMPLATE_NAME
    sample_params = staticmethod(sample_params)
    simulate = staticmethod(simulate)
