"""Frame renderer entry point: turns any template's simulation result into video frames.

Each template's simulation describes its frames in its own way, so each
template has its own renderer module in this folder (for example
bouncing_balls_renderer.py). This file picks the right one from
`scene["template"]` and gives the rest of the pipeline one way to get frames:

- `render_frames` yields the frames one at a time as height x width x 3 RGB
  arrays, so the encoder (task 7) can stream them into ffmpeg without the
  whole video sitting in memory.
- `save_preview_frames` writes a few frames as PNG files, for checking the
  look by eye.
"""

from pathlib import Path
from typing import Callable, Iterator

import numpy as np
from PIL import Image

from asmr_agent.templates.template_interface import SimulationResult

from . import bouncing_balls_renderer

FrameRenderer = Callable[[SimulationResult], Iterator[np.ndarray]]

RENDERERS_BY_TEMPLATE: dict[str, FrameRenderer] = {
    "bouncing_balls": bouncing_balls_renderer.render_frames,
}


class UnknownTemplateError(ValueError):
    """No renderer exists for the simulation's template."""


def render_frames(result: SimulationResult) -> Iterator[np.ndarray]:
    """Every frame of the video in order, one at a time, as uint8 RGB arrays."""
    template_name = result.scene.get("template")
    renderer = RENDERERS_BY_TEMPLATE.get(template_name)
    if renderer is None:
        raise UnknownTemplateError(f"no frame renderer for template {template_name!r}; "
                                   f"known: {sorted(RENDERERS_BY_TEMPLATE)}")
    return renderer(result)


def save_preview_frames(result: SimulationResult, folder: Path, count: int = 6) -> list[Path]:
    """Write `count` evenly spaced frames as PNG files into `folder`. Returns their paths."""
    folder.mkdir(parents=True, exist_ok=True)
    frame_count = len(result.frames)
    wanted_indexes = {round(position * (frame_count - 1) / max(1, count - 1)) for position in range(count)}
    saved_paths = []
    for frame_index, pixels in enumerate(render_frames(result)):
        if frame_index in wanted_indexes:
            path = folder / f"frame_{frame_index:04d}.png"
            Image.fromarray(pixels, "RGB").save(path)
            saved_paths.append(path)
        if frame_index >= max(wanted_indexes):
            break
    return saved_paths
