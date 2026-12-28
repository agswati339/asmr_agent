"""Tests for the photosensitivity check: small generated videos with known
flashing fail or pass as the rule says (fast flashing, large and small
areas, slow fades, bright-only flicker, the 6-or-7-changes edge), a real
encoded video passes, setup problems give clear errors, and no palette
contains saturated red (the red-flash rule is not checked, see spec.md)."""

import subprocess

import numpy as np
import pytest

from asmr_agent.templates import bouncing_balls
from asmr_agent.validate import photosensitivity_check as check
from asmr_agent.video_generation import encoder
from asmr_agent.video_generation.bouncing_balls_renderer import _hex_to_rgb

pytestmark = pytest.mark.skipif(not check.shutil.which("ffmpeg"), reason="ffmpeg not installed")

WIDTH_PX, HEIGHT_PX = 108, 192
FRAMES_PER_SECOND = 30


def srgb_value_for_luminance(luminance: float) -> int:
    """The grey level (0..255) whose relative luminance is closest to `luminance`."""
    return int(np.argmin(np.abs(check.SRGB_TO_LINEAR - luminance)))


def write_video(path, frame_luminances, flashing_share=1.0):
    """Encode a test video: the top `flashing_share` of the screen shows each frame's
    luminance; the rest stays black."""
    flashing_rows = int(round(HEIGHT_PX * flashing_share))
    process = subprocess.Popen(
        ["ffmpeg", "-hide_banner", "-v", "error", "-y",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{WIDTH_PX}x{HEIGHT_PX}",
         "-framerate", str(FRAMES_PER_SECOND), "-i", "pipe:0",
         "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
         "-c:v", "libx264", "-preset", "ultrafast", "-qp", "0", str(path)],
        stdin=subprocess.PIPE)
    for luminance in frame_luminances:
        frame = np.zeros((HEIGHT_PX, WIDTH_PX, 3), dtype=np.uint8)
        frame[:flashing_rows] = srgb_value_for_luminance(luminance)
        process.stdin.write(frame.tobytes())
    process.stdin.close()
    assert process.wait() == 0
    return path


def square_wave(period_frames, low, high, seconds=2.0):
    half = period_frames / 2
    return [high if (index % period_frames) >= half else low
            for index in range(int(seconds * FRAMES_PER_SECOND))]


def toggles_at(frame_indexes, total_frames=60, low=0.0, high=1.0):
    luminances, level = [], low
    for index in range(total_frames):
        if index in frame_indexes:
            level = high if level == low else low
        luminances.append(level)
    return luminances


def test_fast_full_screen_flashing_fails(tmp_path):
    result = check.check_photosensitivity(write_video(tmp_path / "v.mp4", square_wave(6, 0.0, 1.0)))
    assert not result.passed
    assert result.most_changes_in_one_second >= 9
    assert "flashes" in result.problem


def test_slow_flashing_passes(tmp_path):
    result = check.check_photosensitivity(write_video(tmp_path / "v.mp4", square_wave(15, 0.0, 1.0)))
    assert result.passed
    assert result.most_changes_in_one_second == 4


def test_flashing_on_30_percent_of_screen_fails(tmp_path):
    path = write_video(tmp_path / "v.mp4", square_wave(6, 0.0, 1.0), flashing_share=0.30)
    assert not check.check_photosensitivity(path).passed


def test_flashing_on_20_percent_of_screen_passes(tmp_path):
    path = write_video(tmp_path / "v.mp4", square_wave(6, 0.0, 1.0), flashing_share=0.20)
    result = check.check_photosensitivity(path)
    assert result.passed
    assert result.largest_changed_screen_share == pytest.approx(0.20, abs=0.02)


def test_flicker_between_two_bright_levels_passes(tmp_path):
    result = check.check_photosensitivity(write_video(tmp_path / "v.mp4", square_wave(6, 0.85, 1.0)))
    assert result.passed


def slow_fade_luminances():
    """Fades 0.1 -> 0.4 -> 0.1 over 8 frames, about 4 flashes a second. Each frame
    step is 0.075, below the 0.1 needed between consecutive frames."""
    one_cycle = [0.1, 0.175, 0.25, 0.325, 0.4, 0.325, 0.25, 0.175]
    return one_cycle * 8


def test_slow_fades_fail(tmp_path):
    result = check.check_photosensitivity(write_video(tmp_path / "v.mp4", slow_fade_luminances()))
    assert not result.passed


def test_slow_fades_would_pass_comparing_only_consecutive_frames(tmp_path, monkeypatch):
    # Shows why the check looks up to 5 frames back (spec.md, superseded 2026-12-28).
    monkeypatch.setattr(check, "MAX_FRAMES_BACK", 1)
    result = check.check_photosensitivity(write_video(tmp_path / "v.mp4", slow_fade_luminances()))
    assert result.passed


def test_seven_changes_in_a_second_fail_and_six_pass(tmp_path):
    seven = write_video(tmp_path / "seven.mp4", toggles_at({4, 8, 12, 16, 20, 24, 28}))
    six = write_video(tmp_path / "six.mp4", toggles_at({4, 8, 12, 16, 20, 24}))
    assert check.check_photosensitivity(seven).most_changes_in_one_second == 7
    assert not check.check_photosensitivity(seven).passed
    assert check.check_photosensitivity(six).passed


def test_changes_more_than_a_second_apart_are_not_counted_together(tmp_path):
    spread_out = toggles_at({1, 8, 16, 24, 40, 48, 56}, total_frames=70)
    assert check.check_photosensitivity(write_video(tmp_path / "v.mp4", spread_out)).passed


def test_encoded_bouncing_balls_video_passes(tmp_path):
    settings = bouncing_balls.sample_params(np.random.default_rng(4), [])
    result = bouncing_balls.simulate(settings, 4)
    path = encoder.encode_video(result, tmp_path / "video.mp4").output_path
    check_result = check.check_photosensitivity(path)
    assert check_result.passed
    assert check_result.frame_count == len(result.frames)
    assert check_result.largest_changed_screen_share < 0.05


def test_missing_file_gives_clear_error(tmp_path):
    with pytest.raises(check.PhotosensitivityCheckToolError, match="no video file"):
        check.check_photosensitivity(tmp_path / "missing.mp4")


def test_missing_ffmpeg_gives_clear_error(tmp_path, monkeypatch):
    path = write_video(tmp_path / "v.mp4", [0.0] * 5)
    monkeypatch.setattr(check.shutil, "which", lambda name: None)
    with pytest.raises(check.PhotosensitivityCheckToolError, match="not found"):
        check.check_photosensitivity(path)


def test_unreadable_file_gives_clear_error(tmp_path):
    path = tmp_path / "broken.mp4"
    path.write_bytes(b"not a video")
    with pytest.raises(check.PhotosensitivityCheckToolError):
        check.check_photosensitivity(path)


def test_no_palette_has_saturated_red():
    # ITU-R BT.1702: saturated red is red at 80% or more of R+G+B. The red-flash
    # rule is not checked (spec.md), which is only safe while this holds.
    for palette_name, palette in bouncing_balls.COLOR_PALETTES.items():
        colors = [palette["background_color"], palette["wall_color"], *palette["ball_colors"]]
        for color in colors:
            red, green, blue = _hex_to_rgb(color)
            assert red / max(1, red + green + blue) < 0.8, (palette_name, color)
