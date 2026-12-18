"""Tests for the frame renderer: frame size and type, repeatable output, the
background colour at the edges, balls drawn where the simulation puts them,
and a clear error for a template with no renderer."""

import dataclasses
import time

import numpy as np
import pytest

from asmr_agent.templates import bouncing_balls
from asmr_agent.video_generation import frame_renderer
from asmr_agent.video_generation.bouncing_balls_renderer import _hex_to_rgb


@pytest.fixture(scope="module")
def simulation_result():
    settings = bouncing_balls.sample_params(np.random.default_rng(3), [])
    return bouncing_balls.simulate(settings, 3)


def first_frames(result, count):
    frames = []
    for pixels in frame_renderer.render_frames(result):
        frames.append(pixels)
        if len(frames) == count:
            break
    return frames


def test_every_frame_has_video_size_and_type(simulation_result):
    frame_count = 0
    for pixels in frame_renderer.render_frames(simulation_result):
        assert pixels.shape == (simulation_result.height_px, simulation_result.width_px, 3)
        assert pixels.dtype == np.uint8
        frame_count += 1
    assert frame_count == len(simulation_result.frames)


def test_same_input_gives_identical_frames(simulation_result):
    first = first_frames(simulation_result, 20)
    second = first_frames(simulation_result, 20)
    for first_pixels, second_pixels in zip(first, second):
        assert np.array_equal(first_pixels, second_pixels)


def test_corners_are_dark_background(simulation_result):
    background_rgb = np.array(_hex_to_rgb(simulation_result.scene["background_color"]))
    pixels = first_frames(simulation_result, 1)[0].astype(int)
    for corner in (pixels[0, 0], pixels[0, -1], pixels[-1, 0], pixels[-1, -1]):
        assert np.all(corner <= background_rgb + 2)   # corners are the background or darker


def test_ball_is_drawn_at_its_simulated_position(simulation_result):
    frame_index = next(index for index, frame in enumerate(simulation_result.frames)
                       if any(ball.opacity == 1 for ball in frame.balls))
    ball = next(ball for ball in simulation_result.frames[frame_index].balls if ball.opacity == 1)
    pixels = first_frames(simulation_result, frame_index + 1)[-1]
    center_pixel = pixels[round(ball.y_px), round(ball.x_px)].astype(int)
    assert np.all(np.abs(center_pixel - np.array(_hex_to_rgb(ball.color))) <= 3)


def test_unknown_template_raises_clear_error(simulation_result):
    other_scene = dict(simulation_result.scene, template="no_such_template")
    other_result = dataclasses.replace(simulation_result, scene=other_scene)
    with pytest.raises(frame_renderer.UnknownTemplateError):
        frame_renderer.render_frames(other_result)


def test_save_preview_frames_writes_pngs(simulation_result, tmp_path):
    paths = frame_renderer.save_preview_frames(simulation_result, tmp_path, count=3)
    assert len(paths) == 3
    assert all(path.suffix == ".png" and path.stat().st_size > 0 for path in paths)


def test_report_render_time(simulation_result):
    """Reports how long one full video takes to draw. Never fails on speed."""
    start_seconds = time.perf_counter()
    for _ in frame_renderer.render_frames(simulation_result):
        pass
    print(f"\nrendered {len(simulation_result.frames)} frames in "
          f"{time.perf_counter() - start_seconds:.1f} s")
