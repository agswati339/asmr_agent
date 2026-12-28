"""Photosensitivity check: does a finished MP4 contain flashing that could harm viewers?

The second check of the validate step (pipeline step 4, see brain/design.md).
It follows brain/spec.md (Photosensitivity Check), which is based on
ITU-R BT.1702, Ofcom and WCAG "three flashes" guidance:

- Each frame's brightness is measured per pixel as relative luminance,
  0 (black) to 1 (white).
- A change: at least 25% of the screen gets brighter, or at least 25% gets
  darker, by 0.1 or more, where the darker of the two states is below 0.8.
  Each frame is compared with the frames up to 5 back, not only the one
  before, so a flash spread over several frames is still caught. A run of
  changes in the same direction counts as one change.
- Two opposite changes make one flash. A video fails if any 1-second window
  holds 7 or more changes (more than 3 flashes, read cautiously).

It checks the encoded MP4, which is what viewers see, decoded by ffmpeg and
shrunk to 270x480 (the rule is about large areas, so averaging small blocks
barely changes it and the check runs 16x faster).

This file only checks. The generate entrypoint (task 14) records a failure as
a `failed_photosensitivity` attempt and retries with a new seed.
"""

import shutil
import subprocess
import tempfile
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import numpy as np

# The rule (spec.md#photosensitivity-check-decided-2026-12-18).
MIN_LUMINANCE_CHANGE = 0.1        # on the 0 (black) to 1 (white) scale
DARKER_STATE_BELOW = 0.8          # changes between two bright states do not count
MIN_CHANGED_SCREEN_SHARE = 0.25
MAX_FRAMES_BACK = 5               # each frame is compared with this many earlier frames
WINDOW_FRAME_COUNT = 30           # 1 second at 30 fps
FAILING_CHANGE_COUNT = 7          # changes in one window that fail the video

# How the video is measured.
MEASURE_WIDTH_PX = 270
MEASURE_HEIGHT_PX = 480
DECODE_COLOR_STANDARD = "bt709"   # the colour formula the encoder uses
ERROR_LOG_TAIL_CHARACTERS = 2000

BRIGHTER = 1
DARKER = -1


class PhotosensitivityCheckToolError(RuntimeError):
    """The check could not run (missing file, missing ffmpeg, decode failure).
    This is a broken setup, not a bad video."""


@dataclass(frozen=True)
class PhotosensitivityResult:
    passed: bool
    most_changes_in_one_second: int     # the highest change count in any 1-second window
    busiest_window_start_seconds: float | None
    largest_changed_screen_share: float # the most of the screen that changed in any one comparison
    frame_count: int
    problem: str | None                 # plain-language explanation when it fails


def _srgb_to_linear_table() -> np.ndarray:
    """Linear light for each 8-bit sRGB value (standard sRGB formula)."""
    values = np.arange(256) / 255.0
    return np.where(values <= 0.04045, values / 12.92,
                    ((values + 0.055) / 1.055) ** 2.4).astype(np.float32)


SRGB_TO_LINEAR = _srgb_to_linear_table()
LUMINANCE_WEIGHTS = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)   # red, green, blue


def relative_luminance(pixels: np.ndarray) -> np.ndarray:
    """Per-pixel relative luminance (0..1) of an RGB uint8 image."""
    return SRGB_TO_LINEAR[pixels] @ LUMINANCE_WEIGHTS


def _changed_shares(current: np.ndarray, earlier: np.ndarray) -> tuple[float, float]:
    """Share of the screen that got brighter, and that got darker, by enough to count."""
    difference = current - earlier
    darker_state_is_dark = np.minimum(current, earlier) < DARKER_STATE_BELOW
    brighter_share = float(np.mean((difference >= MIN_LUMINANCE_CHANGE) & darker_state_is_dark))
    darker_share = float(np.mean((difference <= -MIN_LUMINANCE_CHANGE) & darker_state_is_dark))
    return brighter_share, darker_share


def find_changes(luminance_frames) -> tuple[list[int], float, int]:
    """Frame indexes where a change starts (same-direction runs merged), the largest
    changed share seen, and the number of frames read."""
    earlier_frames: deque[np.ndarray] = deque(maxlen=MAX_FRAMES_BACK)   # newest first
    change_frame_indexes: list[int] = []
    last_direction = 0
    largest_share = 0.0
    frame_count = 0
    for frame_index, current in enumerate(luminance_frames):
        frame_count += 1
        direction = 0
        for earlier in earlier_frames:   # 1 frame back first: the most recent change decides
            brighter_share, darker_share = _changed_shares(current, earlier)
            largest_share = max(largest_share, brighter_share, darker_share)
            if direction == 0:
                if brighter_share >= MIN_CHANGED_SCREEN_SHARE:
                    direction = BRIGHTER
                elif darker_share >= MIN_CHANGED_SCREEN_SHARE:
                    direction = DARKER
        if direction != 0 and direction != last_direction:
            change_frame_indexes.append(frame_index)
            last_direction = direction
        earlier_frames.appendleft(current)
    return change_frame_indexes, largest_share, frame_count


def busiest_window(change_frame_indexes: list[int]) -> tuple[int, int | None]:
    """The most changes in any WINDOW_FRAME_COUNT-frame window, and the frame where it starts."""
    most_changes, busiest_start = 0, None
    window_start = 0
    for window_end, frame_index in enumerate(change_frame_indexes):
        while frame_index - change_frame_indexes[window_start] >= WINDOW_FRAME_COUNT:
            window_start += 1
        count = window_end - window_start + 1
        if count > most_changes:
            most_changes, busiest_start = count, change_frame_indexes[window_start]
    return most_changes, busiest_start


def _decoded_luminance_frames(video_path: Path, log_path: Path):
    """Decode the video with ffmpeg and yield each frame's luminance at measuring size."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise PhotosensitivityCheckToolError("ffmpeg not found on PATH; install it with `brew install ffmpeg`")
    scale_filter = (f"scale={MEASURE_WIDTH_PX}:{MEASURE_HEIGHT_PX}:flags=area:"
                    f"in_color_matrix={DECODE_COLOR_STANDARD}:in_range=tv,format=rgb24")
    frame_bytes = MEASURE_WIDTH_PX * MEASURE_HEIGHT_PX * 3
    with open(log_path, "wb") as log_file:
        process = subprocess.Popen(
            [ffmpeg, "-hide_banner", "-nostats", "-nostdin", "-i", str(video_path), "-map", "0:v:0",
             "-vf", scale_filter, "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
            stdout=subprocess.PIPE, stderr=log_file)
        try:
            while True:
                chunk = process.stdout.read(frame_bytes)
                if len(chunk) < frame_bytes:
                    break
                pixels = np.frombuffer(chunk, dtype=np.uint8).reshape(
                    MEASURE_HEIGHT_PX, MEASURE_WIDTH_PX, 3)
                yield relative_luminance(pixels)
        finally:
            process.stdout.close()
            return_code = process.wait()
    if return_code != 0:
        log_tail = log_path.read_text(errors="replace")[-ERROR_LOG_TAIL_CHARACTERS:]
        raise PhotosensitivityCheckToolError(f"ffmpeg could not decode {video_path}:\n{log_tail}")


def check_photosensitivity(video_path: Path, frames_per_second: float = 30.0) -> PhotosensitivityResult:
    """Check one MP4 for harmful flashing. Raises PhotosensitivityCheckToolError if it cannot run."""
    video_path = Path(video_path)
    if not video_path.is_file():
        raise PhotosensitivityCheckToolError(f"no video file at {video_path}")
    with tempfile.TemporaryDirectory(prefix="asmr_photosensitivity_") as work_folder:
        frames = _decoded_luminance_frames(video_path, Path(work_folder) / "ffmpeg.log")
        change_frame_indexes, largest_share, frame_count = find_changes(frames)
    if frame_count == 0:
        raise PhotosensitivityCheckToolError(f"no frames decoded from {video_path}")

    most_changes, busiest_start_frame = busiest_window(change_frame_indexes)
    busiest_start_seconds = None if busiest_start_frame is None else busiest_start_frame / frames_per_second
    passed = most_changes < FAILING_CHANGE_COUNT
    problem = None
    if not passed:
        problem = (f"{most_changes} brightness changes (about {most_changes / 2:.1f} flashes) within one "
                   f"second starting at {busiest_start_seconds:.2f} s; the limit is fewer than "
                   f"{FAILING_CHANGE_COUNT} changes per second")
    return PhotosensitivityResult(
        passed=passed,
        most_changes_in_one_second=most_changes,
        busiest_window_start_seconds=busiest_start_seconds,
        largest_changed_screen_share=round(largest_share, 4),
        frame_count=frame_count,
        problem=problem)
