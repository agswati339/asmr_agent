"""Tests for the format check: a real encoded video passes; small generated
videos that each break one rule fail with that rule named; a video with
several problems lists them all; a missing file or tool gives a clear error."""

import subprocess

import numpy as np
import pytest

from asmr_agent.templates import bouncing_balls
from asmr_agent.validate import format_check
from asmr_agent.video_generation import encoder

pytestmark = pytest.mark.skipif(not format_check.shutil.which("ffmpeg"), reason="ffmpeg not installed")


@pytest.fixture(scope="module")
def encoded_video_path(tmp_path_factory):
    settings = bouncing_balls.sample_params(np.random.default_rng(2), [])
    result = bouncing_balls.simulate(settings, 2)
    return encoder.encode_video(result, tmp_path_factory.mktemp("good") / "video.mp4").output_path


def make_test_video(path, size="216x384", frames_per_second=30, duration_seconds=12.0,
                    video_codec="libx264", pixel_format="yuv420p", with_audio=True,
                    audio_sample_rate_hz=48_000, audio_channel_count=2, faststart=True):
    """A small generated video with chosen settings, for breaking one rule at a time."""
    arguments = ["ffmpeg", "-hide_banner", "-v", "error", "-y",
                 "-f", "lavfi", "-i", f"testsrc2=size={size}:rate={frames_per_second}:d={duration_seconds}"]
    if with_audio:
        arguments += ["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate={audio_sample_rate_hz}:d={duration_seconds}"]
    arguments += ["-c:v", video_codec, "-pix_fmt", pixel_format]
    if video_codec == "libx264":
        arguments += ["-preset", "ultrafast"]
    if with_audio:
        arguments += ["-c:a", "aac", "-b:a", "192k", "-ac", str(audio_channel_count)]
    if faststart:
        arguments += ["-movflags", "+faststart"]
    subprocess.run([*arguments, str(path)], check=True)
    return path


def failed_checks(path):
    return {problem.check for problem in format_check.check_format(path).problems}


def test_encoded_video_passes(encoded_video_path):
    result = format_check.check_format(encoded_video_path)
    assert result.passed, result.problems
    assert result.measured["resolution_px"] == (1080, 1920)


@pytest.mark.parametrize("settings, expected_check", [
    ({"size": "1080x1080"}, "resolution"),
    ({"frames_per_second": 25}, "frame_rate"),
    ({"duration_seconds": 9.0}, "duration"),
    ({"duration_seconds": 15.5}, "duration"),
    ({"video_codec": "mpeg4"}, "video_codec"),
    ({"pixel_format": "yuv444p"}, "pixel_format"),
    ({"with_audio": False}, "audio_stream"),
    ({"audio_channel_count": 1}, "audio_channels"),
    ({"audio_sample_rate_hz": 44_100}, "audio_sample_rate"),
    ({"faststart": False}, "faststart"),
    ({}, "loudness"),        # a plain test tone is far quieter than -14 LUFS
    ({}, "color_labels"),    # no BT.709 labels
])
def test_broken_rule_is_reported(tmp_path, settings, expected_check):
    path = make_test_video(tmp_path / "video.mp4", **settings)
    assert expected_check in failed_checks(path)


def test_rule_not_broken_is_not_reported(tmp_path):
    path = make_test_video(tmp_path / "video.mp4")
    assert {"frame_rate", "duration", "video_codec", "pixel_format", "audio_stream",
            "audio_channels", "audio_sample_rate", "faststart"}.isdisjoint(failed_checks(path))


def test_every_problem_is_listed(tmp_path):
    path = make_test_video(tmp_path / "video.mp4", size="1080x1080", frames_per_second=25,
                           duration_seconds=9.0, audio_channel_count=1, faststart=False)
    result = format_check.check_format(path)
    assert not result.passed
    assert {"resolution", "frame_rate", "duration", "audio_channels", "faststart"} <= {
        problem.check for problem in result.problems}


def test_missing_file_gives_clear_error(tmp_path):
    with pytest.raises(format_check.FormatCheckToolError, match="no video file"):
        format_check.check_format(tmp_path / "missing.mp4")


def test_missing_ffprobe_gives_clear_error(encoded_video_path, monkeypatch):
    monkeypatch.setattr(format_check.shutil, "which", lambda name: None)
    with pytest.raises(format_check.FormatCheckToolError, match="not found"):
        format_check.check_format(encoded_video_path)


def test_top_level_boxes_are_read_in_file_order(tmp_path):
    with_faststart = make_test_video(tmp_path / "fast.mp4", duration_seconds=1.0)
    without_faststart = make_test_video(tmp_path / "slow.mp4", duration_seconds=1.0, faststart=False)
    fast_boxes = format_check.top_level_box_types(with_faststart)
    slow_boxes = format_check.top_level_box_types(without_faststart)
    assert fast_boxes.index("moov") < fast_boxes.index("mdat")
    assert slow_boxes.index("moov") > slow_boxes.index("mdat")
