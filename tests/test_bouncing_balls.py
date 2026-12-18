"""Tests for the bouncing balls template: settings stay in range, results repeat
for the same seed, balls stay inside the safe zone, and sounds are produced."""

import json
import math

import numpy as np
import pytest

from asmr_agent.templates import bouncing_balls
from asmr_agent.templates.template_interface import (
    FRAMES_PER_SECOND, SAFE_MARGIN_BOTTOM_PX, SAFE_MARGIN_RIGHT_PX,
    SAFE_MARGIN_TOP_PX, VIDEO_HEIGHT_PX, VIDEO_WIDTH_PX)

SEEDS = range(6)


def settings_for(seed):
    return bouncing_balls.sample_params(np.random.default_rng(seed), [])


def test_settings_are_in_range_and_save_as_json():
    for seed in range(20):
        settings = settings_for(seed)
        for name, (lowest, highest) in bouncing_balls.NUMBER_SETTING_RANGES.items():
            assert lowest <= settings[name] <= highest, name
        assert json.loads(json.dumps(settings)) == settings


def test_same_seed_gives_same_result():
    settings = settings_for(1)
    first, second = bouncing_balls.simulate(settings, 42), bouncing_balls.simulate(settings, 42)
    assert first.frames == second.frames
    assert first.sound_events == second.sound_events


@pytest.mark.parametrize("seed", SEEDS)
def test_duration_and_video_format(seed):
    settings = settings_for(seed)
    result = bouncing_balls.simulate(settings, seed)
    assert 10.0 <= result.duration_seconds <= 15.0
    assert len(result.frames) == round(settings["duration_seconds"] * FRAMES_PER_SECOND)
    assert (result.width_px, result.height_px, result.frames_per_second) == (1080, 1920, 30)


@pytest.mark.parametrize("seed", SEEDS)
def test_balls_stay_in_safe_zone_until_they_escape(seed):
    result = bouncing_balls.simulate(settings_for(seed), seed)
    for frame in result.frames:
        for ball in frame.balls:
            if ball.has_escaped:
                continue
            assert ball.x_px - ball.radius_px >= 0
            assert ball.x_px + ball.radius_px <= VIDEO_WIDTH_PX - SAFE_MARGIN_RIGHT_PX
            assert ball.y_px - ball.radius_px >= SAFE_MARGIN_TOP_PX
            assert ball.y_px + ball.radius_px <= VIDEO_HEIGHT_PX - SAFE_MARGIN_BOTTOM_PX


@pytest.mark.parametrize("seed", SEEDS)
def test_sound_events_are_produced_in_time_order(seed):
    result = bouncing_balls.simulate(settings_for(seed), seed)
    kinds = {event.kind for event in result.sound_events}
    assert "drop" in kinds and kinds & {"wall", "ball", "escape"}
    for event in result.sound_events:
        assert 0 <= event.time_seconds <= result.duration_seconds
        assert 0 <= event.loudness <= 1
    times = [event.time_seconds for event in result.sound_events]
    assert times == sorted(times)


def test_drops_come_faster_over_time():
    settings = dict(settings_for(0), duration_seconds=15.0,
                    first_drop_interval_seconds=4.0, drop_interval_shrink_factor=0.85)
    drop_times = bouncing_balls._ball_drop_times(settings)
    waits = [later - earlier for earlier, later in zip(drop_times, drop_times[1:])]
    assert all(next_wait <= wait for wait, next_wait in zip(waits, waits[1:]))


def test_gap_has_no_wall_pieces():
    settings = dict(settings_for(0), gap_share_of_wall=0.2)
    pieces = bouncing_balls.wall_pieces(settings)
    assert len(pieces) < bouncing_balls.WALL_PIECE_COUNT
    for (start_x, start_y), (end_x, end_y) in pieces:
        piece_middle_angle = math.atan2((start_y + end_y) / 2, (start_x + end_x) / 2)
        angle_from_gap = bouncing_balls._angle_between(
            piece_middle_angle, settings["gap_center_angle_radians"])
        assert angle_from_gap >= math.pi * 0.2 * 0.9


def test_past_videos_steer_towards_different_settings():
    past_settings = [settings_for(seed) for seed in range(10)]
    database_rows = [{"params_json": json.dumps(s)} for s in past_settings]
    chosen = bouncing_balls.sample_params(np.random.default_rng(7), database_rows)
    chosen_without_history = settings_for(99)

    def closest_past_difference(settings):
        return min(bouncing_balls.settings_difference(settings, past) for past in past_settings)

    assert closest_past_difference(chosen) >= closest_past_difference(chosen_without_history)
