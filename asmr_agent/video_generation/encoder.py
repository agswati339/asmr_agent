"""Video encoder: turns a simulation result into the final MP4 file with ffmpeg.

This is the last step of making a video. It takes the frames from
frame_renderer.py and the audio track from sound_synthesizer.py, and has
ffmpeg write one MP4 in the format set in brain/spec.md (Video Format and
Encoding). It works the same way for every template.

How it runs:

1. The audio track is written to a temporary raw file.
2. Loudness pass: ffmpeg measures the track's loudness. One fixed volume
   change is worked out that brings it to about -14 LUFS without letting the
   true peak go above -1 dBTP. A fixed change keeps the sound exactly as
   mixed; ffmpeg's live loudness adjustment would make sparse tracks pump.
3. Encode pass: frames are piped into ffmpeg one at a time (the whole video is
   never held in memory) together with the audio and its volume change.
4. ffmpeg writes to a ".partial.mp4" file, which is renamed only on success,
   so a crash never leaves a half-written file that looks finished.

ffmpeg is a system tool (installed with Homebrew), not a Python package.
Checking the finished file against the format rules is the validate step's
job (task 8), not this file's.
"""

import json
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from asmr_agent.templates.template_interface import SimulationResult

from . import frame_renderer, sound_synthesizer
from .instrument_synthesis import SAMPLE_RATE_HZ

# Video settings (spec.md#video-format).
VIDEO_CODEC = "libx264"
VIDEO_PROFILE = "high"
VIDEO_PRESET = "medium"                 # slower presets gain little on these simple scenes
VIDEO_TARGET_BITRATE = "10M"
VIDEO_MAX_BITRATE = "12M"
VIDEO_BUFFER_SIZE = "24M"               # how far the bitrate may swing around the target
KEYFRAME_INTERVAL_SECONDS = 2
PIXEL_FORMAT = "yuv420p"
COLOR_STANDARD = "bt709"                # HD colour standard; players assume it for HD video

# Audio settings (spec.md#video-format).
AUDIO_CODEC = "aac"
AUDIO_BITRATE = "192k"
AUDIO_CHANNEL_COUNT = 2
TARGET_LOUDNESS_LUFS = -14.0
TRUE_PEAK_LIMIT_DBTP = -1.0

ERROR_LOG_TAIL_CHARACTERS = 2000        # how much of ffmpeg's log goes into an error message


class EncoderNotFoundError(RuntimeError):
    """ffmpeg is not installed or not on the PATH."""


class EncodeError(RuntimeError):
    """ffmpeg failed; the message ends with the tail of ffmpeg's log."""


@dataclass(frozen=True)
class EncodeReport:
    """What the encoder did, for the pipeline and for failure alerts."""
    output_path: Path
    measured_loudness_lufs: float      # the mix as synthesized
    measured_true_peak_dbtp: float
    volume_change_db: float            # the one fixed change applied to the whole track
    expected_loudness_lufs: float      # measured loudness + volume change
    encode_seconds: float


def _ffmpeg_executable() -> str:
    executable = shutil.which("ffmpeg")
    if executable is None:
        raise EncoderNotFoundError("ffmpeg not found on PATH; install it with `brew install ffmpeg`")
    return executable


def _raw_audio_input_arguments(audio_path: Path) -> list[str]:
    return ["-f", "f32le", "-ar", str(SAMPLE_RATE_HZ), "-ac", str(AUDIO_CHANNEL_COUNT),
            "-i", str(audio_path)]


def _log_tail(log_path: Path) -> str:
    return log_path.read_text(errors="replace")[-ERROR_LOG_TAIL_CHARACTERS:]


def _measure_loudness(ffmpeg: str, audio_path: Path) -> tuple[float, float]:
    """Integrated loudness (LUFS) and true peak (dBTP) of the raw audio file."""
    completed = subprocess.run(
        [ffmpeg, "-hide_banner", "-nostats", "-nostdin", *_raw_audio_input_arguments(audio_path),
         "-af", f"loudnorm=I={TARGET_LOUDNESS_LUFS}:TP={TRUE_PEAK_LIMIT_DBTP}:print_format=json",
         "-f", "null", "-"],
        capture_output=True, text=True)
    if completed.returncode != 0:
        raise EncodeError(f"ffmpeg loudness measurement failed:\n"
                          f"{completed.stderr[-ERROR_LOG_TAIL_CHARACTERS:]}")
    json_blocks = re.findall(r"\{[^{}]*\}", completed.stderr)
    if not json_blocks:
        raise EncodeError(f"ffmpeg printed no loudness measurement:\n"
                          f"{completed.stderr[-ERROR_LOG_TAIL_CHARACTERS:]}")
    measurement = json.loads(json_blocks[-1])
    return float(measurement["input_i"]), float(measurement["input_tp"])


def volume_change_for(measured_loudness_lufs: float, measured_true_peak_dbtp: float) -> float:
    """The fixed change (dB) that reaches the target loudness, lowered if needed to respect the peak limit."""
    if not np.isfinite(measured_loudness_lufs):   # a silent track: nothing to adjust
        return 0.0
    change_db = TARGET_LOUDNESS_LUFS - measured_loudness_lufs
    if np.isfinite(measured_true_peak_dbtp):
        change_db = min(change_db, TRUE_PEAK_LIMIT_DBTP - measured_true_peak_dbtp)
    return round(change_db, 2)


def _encode_arguments(ffmpeg: str, result: SimulationResult, audio_path: Path,
                      volume_change_db: float, output_path: Path) -> list[str]:
    frames_per_second = str(result.frames_per_second)
    return [
        ffmpeg, "-hide_banner", "-nostats", "-y",
        # Input 0: raw RGB frames on stdin.
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{result.width_px}x{result.height_px}",
        "-framerate", frames_per_second, "-i", "pipe:0",
        # Input 1: the audio track.
        *_raw_audio_input_arguments(audio_path),
        "-map", "0:v", "-map", "1:a",
        # Video.
        # Convert with the HD colour formula, then label the frames with it: the
        # encoder takes the labels from the frames, not only from the flags below.
        "-vf", (f"scale=out_color_matrix={COLOR_STANDARD}:out_range=tv,format={PIXEL_FORMAT},"
                f"setparams=color_primaries={COLOR_STANDARD}:color_trc={COLOR_STANDARD}:"
                f"colorspace={COLOR_STANDARD}:range=tv"),
        "-c:v", VIDEO_CODEC, "-profile:v", VIDEO_PROFILE, "-preset", VIDEO_PRESET,
        "-b:v", VIDEO_TARGET_BITRATE, "-maxrate", VIDEO_MAX_BITRATE, "-bufsize", VIDEO_BUFFER_SIZE,
        "-g", str(KEYFRAME_INTERVAL_SECONDS * result.frames_per_second),
        "-r", frames_per_second, "-fps_mode", "cfr",
        "-color_primaries", COLOR_STANDARD, "-color_trc", COLOR_STANDARD,
        "-colorspace", COLOR_STANDARD, "-color_range", "tv",
        # Audio.
        "-af", f"volume={volume_change_db}dB",
        "-c:a", AUDIO_CODEC, "-b:a", AUDIO_BITRATE,
        "-ar", str(SAMPLE_RATE_HZ), "-ac", str(AUDIO_CHANNEL_COUNT),
        # Container: index at the front so playback starts before the download ends.
        "-movflags", "+faststart", "-f", "mp4", str(output_path),
    ]


def encode_video(result: SimulationResult, output_path: Path) -> EncodeReport:
    """Render, synthesize and encode the video into `output_path` (an .mp4 file)."""
    started_at = time.monotonic()
    ffmpeg = _ffmpeg_executable()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    partial_path = output_path.with_name(output_path.stem + ".partial.mp4")

    with tempfile.TemporaryDirectory(prefix="asmr_encode_") as work_folder:
        audio_path = Path(work_folder) / "audio.f32"
        log_path = Path(work_folder) / "ffmpeg.log"
        audio = sound_synthesizer.synthesize_audio(result)
        audio.astype("<f4").tofile(audio_path)

        measured_loudness_lufs, measured_true_peak_dbtp = _measure_loudness(ffmpeg, audio_path)
        volume_change_db = volume_change_for(measured_loudness_lufs, measured_true_peak_dbtp)

        arguments = _encode_arguments(ffmpeg, result, audio_path, volume_change_db, partial_path)
        try:
            # ffmpeg's log goes to a file, not a pipe, so it can never stall waiting to be read.
            with open(log_path, "wb") as log_file:
                process = subprocess.Popen(arguments, stdin=subprocess.PIPE,
                                           stdout=subprocess.DEVNULL, stderr=log_file)
                try:
                    for pixels in frame_renderer.render_frames(result):
                        process.stdin.write(np.ascontiguousarray(pixels, dtype=np.uint8).tobytes())
                except BrokenPipeError:
                    pass   # ffmpeg stopped early; its exit code and log say why
                finally:
                    try:
                        process.stdin.close()
                    except BrokenPipeError:
                        pass
                    return_code = process.wait()
            if return_code != 0:
                raise EncodeError(f"ffmpeg encode failed with exit code {return_code}:\n"
                                  f"{_log_tail(log_path)}")
            partial_path.replace(output_path)
        finally:
            partial_path.unlink(missing_ok=True)

    return EncodeReport(
        output_path=output_path,
        measured_loudness_lufs=measured_loudness_lufs,
        measured_true_peak_dbtp=measured_true_peak_dbtp,
        volume_change_db=volume_change_db,
        expected_loudness_lufs=round(measured_loudness_lufs + volume_change_db, 2),
        encode_seconds=round(time.monotonic() - started_at, 2))
