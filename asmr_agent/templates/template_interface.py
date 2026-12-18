"""Template interface: what every video template must provide, and the shared types it returns.

A template is one kind of video (for example, bouncing balls). Making a video
from a template takes two steps:

1. `sample_params` picks the settings for today's video, preferring settings
   unlike past videos of the same template.
2. `simulate` runs the scene with those settings and returns a
   `SimulationResult`: where everything is on every frame, and when each sound
   happens.

A template does not draw images or make audio. video_generation/ turns the
`SimulationResult` into the final MP4.

Only things shared by every template belong in this file. Anything specific to
one template lives in that template's own module.
"""

from dataclasses import dataclass, field
from typing import Any, Iterable, Protocol

import numpy as np

# Output video format (spec.md#video-format).
VIDEO_WIDTH_PX = 1080
VIDEO_HEIGHT_PX = 1920
FRAMES_PER_SECOND = 30

# Safe zone (spec.md#video-format): platform buttons and captions cover these
# edges, so keep the key action out of them.
SAFE_MARGIN_TOP_PX = 250
SAFE_MARGIN_BOTTOM_PX = 400
SAFE_MARGIN_RIGHT_PX = 120


@dataclass(frozen=True)
class SoundEvent:
    """One sound to play at a moment in the video."""
    time_seconds: float  # from the start of the video
    kind: str            # what happened; each template names its own kinds
    object_id: int       # the object that made the sound
    loudness: float      # 0 (silent) to 1 (loudest)


@dataclass
class SimulationResult:
    """Everything the video step needs to draw and score one video."""
    frames_per_second: int
    duration_seconds: float
    width_px: int
    height_px: int
    scene: dict[str, Any]  # what stays the same in every frame; scene["template"] names the template
    frames: list[Any]      # one entry per video frame; each template defines what a frame holds
    sound_events: list[SoundEvent] = field(default_factory=list)


class Template(Protocol):
    """The two functions every template module provides."""
    name: str

    def sample_params(self, random_generator: np.random.Generator,
                      past_videos: Iterable[Any]) -> dict[str, Any]: ...

    def simulate(self, params: dict[str, Any], seed: int) -> SimulationResult: ...
