"""Tests for the video encoder: the MP4 has the format in brain/spec.md (codecs,
size, frame rate, colour labels, faststart, duration, loudness), the volume
change respects the peak limit, and failures give clear errors without leaving
a partial file behind.

The format is read with a small ffprobe helper kept here, so these tests do
not depend on the validate step (task 8)."""

import json
import re
import subprocess

import numpy as np
import pytest

from asmr_agent.templates import bouncing_balls
from asmr_agent.video_generation import encoder

pytestmark = pytest.mark.skipif(not encoder.shutil.which("ffmpeg"), reason="ffmpeg not installed")


@pytest.fixture(scope="module")
def simulation_result():
    settings = bouncing_balls.sample_params(np.random.default_rng(1), [])
    return bouncing_balls.simulate(settings, 1)


@pytest.fixture(scope="module")
def encoded(simulation_result, tmp_path_factory):
    output_path = tmp_path_factory.mktemp("encode") / "video.mp4"
    return encoder.encode_video(simulation_result, output_path)


def probe_streams(path):
    completed = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        capture_output=True, text=True, check=True)
    info = json.loads(completed.stdout)
    streams = {stream["codec_type"]: stream for stream in info["streams"]}
    return streams["video"], streams["audio"], info["format"]


def test_video_stream_has_spec_format(encoded, simulation_result):
    video, _, _ = probe_streams(encoded.output_path)
    assert video["codec_name"] == "h264"
    assert video["profile"] == "High"
    assert video["pix_fmt"] == "yuv420p"
    assert (video["width"], video["height"]) == (1080, 1920)
    assert video["r_frame_rate"] == video["avg_frame_rate"] == "30/1"
    assert int(video["nb_frames"]) == len(simulation_result.frames)
    assert video["color_space"] == video["color_primaries"] == video["color_transfer"] == "bt709"
    assert video["color_range"] == "tv"


def test_bitrate_stays_under_cap_without_collapsing(encoded):
    # spec.md#encoding-decided-2026-12-28: up to about 12 Mbps; simple scenes come
    # out lower (about 5 Mbps measured). The floor catches an accidental drop in quality.
    _, _, container = probe_streams(encoded.output_path)
    bitrate_mbps = int(container["bit_rate"]) / 1e6
    assert 2 <= bitrate_mbps <= 12.5


def test_audio_stream_has_spec_format(encoded):
    _, audio, _ = probe_streams(encoded.output_path)
    assert audio["codec_name"] == "aac"
    assert audio["profile"] == "LC"
    assert int(audio["sample_rate"]) == 48_000
    assert audio["channels"] == 2


def test_duration_matches_simulation(encoded, simulation_result):
    video, audio, _ = probe_streams(encoded.output_path)
    one_frame_seconds = 1 / simulation_result.frames_per_second
    assert abs(float(video["duration"]) - simulation_result.duration_seconds) <= one_frame_seconds
    assert abs(float(audio["duration"]) - simulation_result.duration_seconds) <= 2 * one_frame_seconds


def test_index_is_at_the_front_for_faststart(encoded):
    head = encoded.output_path.read_bytes()[:200_000]
    assert head.find(b"moov") != -1
    assert head.find(b"moov") < head.find(b"mdat")


def test_loudness_is_near_target_and_peaks_stay_under_limit(encoded):
    completed = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(encoded.output_path), "-map", "0:a",
         "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True, check=True)
    summary = completed.stderr[completed.stderr.rfind("Summary:"):]
    loudness_lufs = float(re.search(r"I:\s+(-?[\d.]+) LUFS", summary).group(1))
    true_peak_dbtp = float(re.search(r"True peak:\s+Peak:\s+(-?[\d.]+) dBFS", summary).group(1))
    assert abs(loudness_lufs - encoder.TARGET_LOUDNESS_LUFS) <= 1.0
    assert true_peak_dbtp <= encoder.TRUE_PEAK_LIMIT_DBTP + 0.5   # AAC may overshoot slightly
    assert encoded.expected_loudness_lufs == pytest.approx(
        encoded.measured_loudness_lufs + encoded.volume_change_db, abs=0.01)


def test_no_partial_file_left_after_success(encoded):
    assert [path.name for path in encoded.output_path.parent.iterdir()] == ["video.mp4"]


def test_volume_change_respects_peak_limit():
    assert encoder.volume_change_for(-20.0, -10.0) == 6.0    # reaches target
    assert encoder.volume_change_for(-20.0, -4.0) == 3.0     # held back by the peak limit
    assert encoder.volume_change_for(-11.0, -3.0) == -3.0    # turned down
    assert encoder.volume_change_for(float("-inf"), float("-inf")) == 0.0   # silent track


def test_missing_ffmpeg_gives_clear_error(simulation_result, tmp_path, monkeypatch):
    monkeypatch.setattr(encoder.shutil, "which", lambda name: None)
    with pytest.raises(encoder.EncoderNotFoundError):
        encoder.encode_video(simulation_result, tmp_path / "video.mp4")


def test_failed_encode_gives_log_and_leaves_no_file(simulation_result, tmp_path, monkeypatch):
    monkeypatch.setattr(encoder, "VIDEO_CODEC", "no_such_codec")
    with pytest.raises(encoder.EncodeError, match="no_such_codec"):
        encoder.encode_video(simulation_result, tmp_path / "video.mp4")
    assert list(tmp_path.iterdir()) == []
