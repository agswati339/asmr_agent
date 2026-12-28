"""Format check: does a finished MP4 follow the video format rules in the spec?

This is the first check of the validate step (pipeline step 4, see
brain/design.md). It reads a video file with ffprobe, measures its loudness
with ffmpeg, and compares everything against brain/spec.md (Video Format,
Encoding and Format Check). It reports every problem it finds, not only the
first, so a failure alert can list them all.

The expected values are written out here from the spec, not read from the
encoder's settings: if an encoder setting were wrong, reading it from there
would make the wrong value "expected" and the check would pass.

This file only checks. The generate entrypoint (task 14) records a failure as
a `failed_format` attempt and retries with a new seed.
"""

import json
import re
import shutil
import struct
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from asmr_agent.templates.template_interface import (FRAMES_PER_SECOND, VIDEO_HEIGHT_PX,
                                                     VIDEO_WIDTH_PX)

# Expected values (spec.md#video-format, #encoding-decided-2026-12-28,
# #format-check-decided-2026-12-28).
VIDEO_CODEC = "h264"
VIDEO_PROFILE = "High"
PIXEL_FORMAT = "yuv420p"
COLOR_STANDARD = "bt709"
COLOR_RANGE = "tv"
SHORTEST_DURATION_SECONDS = 10.0
LONGEST_DURATION_SECONDS = 15.0
MAX_VIDEO_BITRATE_BITS_PER_SECOND = 12_600_000      # 12 Mbps cap + 5%
AUDIO_CODEC = "aac"
AUDIO_PROFILE = "LC"
AUDIO_SAMPLE_RATE_HZ = 48_000
AUDIO_CHANNEL_COUNT = 2
AUDIO_BITRATE_BITS_PER_SECOND = 192_000
AUDIO_BITRATE_TOLERANCE_SHARE = 0.10
MAX_AUDIO_VIDEO_DURATION_DIFFERENCE_SECONDS = 0.1
TARGET_LOUDNESS_LUFS = -14.0
LOUDNESS_TOLERANCE_LU = 1.0
MAX_TRUE_PEAK_DBTP = -0.5

ERROR_LOG_TAIL_CHARACTERS = 2000


class FormatCheckToolError(RuntimeError):
    """The check could not run (missing file, missing tool, unreadable output).
    This is a broken setup, not a bad video."""


@dataclass(frozen=True)
class FormatProblem:
    """One rule the video breaks."""
    check: str     # short stable name of the rule, e.g. "resolution"
    message: str   # plain-language explanation with the measured and expected values


@dataclass
class FormatCheckResult:
    passed: bool
    problems: list[FormatProblem] = field(default_factory=list)
    measured: dict[str, Any] = field(default_factory=dict)   # values read from the file


def _tool(name: str) -> str:
    executable = shutil.which(name)
    if executable is None:
        raise FormatCheckToolError(f"{name} not found on PATH; install it with `brew install ffmpeg`")
    return executable


def _probe(video_path: Path) -> dict[str, Any]:
    completed = subprocess.run(
        [_tool("ffprobe"), "-v", "error", "-show_streams", "-show_format", "-of", "json",
         str(video_path)], capture_output=True, text=True)
    if completed.returncode != 0:
        raise FormatCheckToolError(f"ffprobe could not read {video_path}:\n"
                                   f"{completed.stderr[-ERROR_LOG_TAIL_CHARACTERS:]}")
    return json.loads(completed.stdout)


def _measure_loudness(video_path: Path) -> tuple[float, float]:
    """Integrated loudness (LUFS) and true peak (dBTP) of the first audio stream."""
    completed = subprocess.run(
        [_tool("ffmpeg"), "-hide_banner", "-nostats", "-nostdin", "-i", str(video_path),
         "-map", "0:a:0", "-af", "ebur128=peak=true", "-f", "null", "-"],
        capture_output=True, text=True)
    summary = completed.stderr[completed.stderr.rfind("Summary:"):]
    loudness_match = re.search(r"I:\s+(-?[\d.]+|-inf) LUFS", summary)
    peak_match = re.search(r"True peak:\s+Peak:\s+(-?[\d.]+|-inf) dBFS", summary)
    if completed.returncode != 0 or not loudness_match or not peak_match:
        raise FormatCheckToolError(f"ffmpeg could not measure loudness of {video_path}:\n"
                                   f"{completed.stderr[-ERROR_LOG_TAIL_CHARACTERS:]}")
    return float(loudness_match.group(1)), float(peak_match.group(1))


def top_level_box_types(video_path: Path) -> list[str]:
    """The MP4's top-level sections ("boxes") in file order, e.g. ["ftyp", "moov", "mdat"]."""
    box_types = []
    file_size = video_path.stat().st_size
    with open(video_path, "rb") as video_file:
        position = 0
        while position + 8 <= file_size:
            video_file.seek(position)
            box_size, box_type = struct.unpack(">I4s", video_file.read(8))
            if box_size == 1:      # the real size follows as a 64-bit number
                box_size = struct.unpack(">Q", video_file.read(8))[0]
            elif box_size == 0:    # the box runs to the end of the file
                box_size = file_size - position
            if box_size < 8:
                break              # damaged file; stop rather than loop forever
            box_types.append(box_type.decode("latin-1"))
            position += box_size
    return box_types


def _frame_rate(rate_text: str) -> float:
    numerator, _, denominator = rate_text.partition("/")
    return float(numerator) / float(denominator or 1) if float(denominator or 1) else 0.0


def check_format(video_path: Path) -> FormatCheckResult:
    """Check one MP4 against the spec. Raises FormatCheckToolError if the check cannot run."""
    video_path = Path(video_path)
    if not video_path.is_file():
        raise FormatCheckToolError(f"no video file at {video_path}")
    info = _probe(video_path)
    problems: list[FormatProblem] = []
    measured: dict[str, Any] = {}

    def problem(check: str, message: str) -> None:
        problems.append(FormatProblem(check, message))

    video_streams = [stream for stream in info.get("streams", []) if stream.get("codec_type") == "video"]
    audio_streams = [stream for stream in info.get("streams", []) if stream.get("codec_type") == "audio"]

    # --- video -----------------------------------------------------------------
    video_duration_seconds = None
    if len(video_streams) != 1:
        problem("video_stream", f"expected 1 video stream, found {len(video_streams)}")
    if video_streams:
        video = video_streams[0]
        measured.update({
            "video_codec": video.get("codec_name"), "video_profile": video.get("profile"),
            "pixel_format": video.get("pix_fmt"),
            "resolution_px": (video.get("width"), video.get("height")),
            "frame_rate": video.get("r_frame_rate"), "average_frame_rate": video.get("avg_frame_rate"),
            "color_labels": (video.get("color_space"), video.get("color_primaries"),
                             video.get("color_transfer"), video.get("color_range")),
        })
        if video.get("codec_name") != VIDEO_CODEC:
            problem("video_codec", f"video codec is {video.get('codec_name')}, expected {VIDEO_CODEC}")
        elif video.get("profile") != VIDEO_PROFILE:
            problem("video_profile", f"H.264 profile is {video.get('profile')}, expected {VIDEO_PROFILE}")
        if video.get("pix_fmt") != PIXEL_FORMAT:
            problem("pixel_format", f"pixel format is {video.get('pix_fmt')}, expected {PIXEL_FORMAT}")
        if (video.get("width"), video.get("height")) != (VIDEO_WIDTH_PX, VIDEO_HEIGHT_PX):
            problem("resolution", f"resolution is {video.get('width')}x{video.get('height')}, "
                                  f"expected {VIDEO_WIDTH_PX}x{VIDEO_HEIGHT_PX}")

        frame_rate = _frame_rate(video.get("r_frame_rate", "0/1"))
        average_frame_rate = _frame_rate(video.get("avg_frame_rate", "0/1"))
        if abs(frame_rate - FRAMES_PER_SECOND) > 0.01:
            problem("frame_rate", f"frame rate is {frame_rate:.3f} fps, expected {FRAMES_PER_SECOND}")
        elif abs(average_frame_rate - frame_rate) > 0.01:
            problem("constant_frame_rate", f"average frame rate {average_frame_rate:.3f} differs from "
                                           f"{frame_rate:.3f}: frame rate is not constant")

        expected_labels = (COLOR_STANDARD, COLOR_STANDARD, COLOR_STANDARD, COLOR_RANGE)
        if measured["color_labels"] != expected_labels:
            problem("color_labels", f"colour labels (space, primaries, transfer, range) are "
                                    f"{measured['color_labels']}, expected {expected_labels}")

        if video.get("nb_frames") and frame_rate > 0:
            video_duration_seconds = int(video["nb_frames"]) / frame_rate
        elif video.get("duration"):
            video_duration_seconds = float(video["duration"])
        measured["video_duration_seconds"] = video_duration_seconds
        if video_duration_seconds is None:
            problem("duration", "video duration could not be read")
        elif not (SHORTEST_DURATION_SECONDS - 1e-6 <= video_duration_seconds
                  <= LONGEST_DURATION_SECONDS + 1e-6):
            problem("duration", f"video is {video_duration_seconds:.2f} s long, expected "
                                f"{SHORTEST_DURATION_SECONDS:g}-{LONGEST_DURATION_SECONDS:g} s")

        video_bitrate = int(video["bit_rate"]) if video.get("bit_rate") else None
        measured["video_bitrate_bits_per_second"] = video_bitrate
        if video_bitrate is not None and video_bitrate > MAX_VIDEO_BITRATE_BITS_PER_SECOND:
            problem("video_bitrate", f"video bitrate is {video_bitrate / 1e6:.2f} Mbps, expected at most "
                                     f"{MAX_VIDEO_BITRATE_BITS_PER_SECOND / 1e6:.1f} Mbps")

    # --- audio -----------------------------------------------------------------
    if len(audio_streams) != 1:
        problem("audio_stream", f"expected 1 audio stream, found {len(audio_streams)}")
    if audio_streams:
        audio = audio_streams[0]
        audio_bitrate = int(audio["bit_rate"]) if audio.get("bit_rate") else None
        measured.update({
            "audio_codec": audio.get("codec_name"), "audio_profile": audio.get("profile"),
            "audio_sample_rate_hz": int(audio.get("sample_rate", 0)),
            "audio_channel_count": audio.get("channels"),
            "audio_bitrate_bits_per_second": audio_bitrate,
        })
        if audio.get("codec_name") != AUDIO_CODEC:
            problem("audio_codec", f"audio codec is {audio.get('codec_name')}, expected {AUDIO_CODEC}")
        elif audio.get("profile") != AUDIO_PROFILE:
            problem("audio_profile", f"AAC profile is {audio.get('profile')}, expected {AUDIO_PROFILE}")
        if measured["audio_sample_rate_hz"] != AUDIO_SAMPLE_RATE_HZ:
            problem("audio_sample_rate", f"audio sample rate is {measured['audio_sample_rate_hz']} Hz, "
                                         f"expected {AUDIO_SAMPLE_RATE_HZ}")
        if audio.get("channels") != AUDIO_CHANNEL_COUNT:
            problem("audio_channels", f"audio has {audio.get('channels')} channels, "
                                      f"expected {AUDIO_CHANNEL_COUNT} (stereo)")
        lowest_bitrate = AUDIO_BITRATE_BITS_PER_SECOND * (1 - AUDIO_BITRATE_TOLERANCE_SHARE)
        highest_bitrate = AUDIO_BITRATE_BITS_PER_SECOND * (1 + AUDIO_BITRATE_TOLERANCE_SHARE)
        if audio_bitrate is None or not lowest_bitrate <= audio_bitrate <= highest_bitrate:
            shown = "unknown" if audio_bitrate is None else f"{audio_bitrate / 1000:.0f} kbps"
            problem("audio_bitrate", f"audio bitrate is {shown}, expected "
                                     f"{AUDIO_BITRATE_BITS_PER_SECOND // 1000} kbps "
                                     f"±{AUDIO_BITRATE_TOLERANCE_SHARE:.0%}")

        audio_duration_seconds = float(audio["duration"]) if audio.get("duration") else None
        measured["audio_duration_seconds"] = audio_duration_seconds
        if video_duration_seconds is not None and audio_duration_seconds is not None:
            difference = abs(audio_duration_seconds - video_duration_seconds)
            if difference > MAX_AUDIO_VIDEO_DURATION_DIFFERENCE_SECONDS:
                problem("audio_duration", f"audio is {audio_duration_seconds:.2f} s, video is "
                                          f"{video_duration_seconds:.2f} s: they differ by more than "
                                          f"{MAX_AUDIO_VIDEO_DURATION_DIFFERENCE_SECONDS} s")

        loudness_lufs, true_peak_dbtp = _measure_loudness(video_path)
        measured["loudness_lufs"], measured["true_peak_dbtp"] = loudness_lufs, true_peak_dbtp
        if abs(loudness_lufs - TARGET_LOUDNESS_LUFS) > LOUDNESS_TOLERANCE_LU:
            problem("loudness", f"loudness is {loudness_lufs:.1f} LUFS, expected "
                                f"{TARGET_LOUDNESS_LUFS:g} ±{LOUDNESS_TOLERANCE_LU:g}")
        if true_peak_dbtp > MAX_TRUE_PEAK_DBTP:
            problem("true_peak", f"true peak is {true_peak_dbtp:.1f} dBTP, expected at most "
                                 f"{MAX_TRUE_PEAK_DBTP:g}")

    # --- container ---------------------------------------------------------------
    box_types = top_level_box_types(video_path)
    measured["top_level_boxes"] = box_types
    if "moov" not in box_types or "mdat" not in box_types:
        problem("faststart", f"file is missing its index or media data (top-level boxes: {box_types})")
    elif box_types.index("moov") > box_types.index("mdat"):
        problem("faststart", "index (moov) comes after the media data (mdat): "
                             "playback cannot start before the download ends")

    return FormatCheckResult(passed=not problems, problems=problems, measured=measured)
