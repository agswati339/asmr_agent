"""Frame renderer for the bouncing balls template: turns simulation data into pictures.

The bouncing balls simulation (templates/bouncing_balls.py) says where the
arena wall and each ball are on every frame. This module draws those frames
as 1080x1920 RGB images, following the look rules in brain/spec.md:

- Dark background with a soft glow behind the arena, made once and identical
  on every frame, so the background can never flash.
- The arena wall, turned by the frame's arena rotation.
- Each ball as a solid disc with a faint soft glow, faded by its opacity.

Pillow draws hard, jagged edges, so each frame is drawn at twice the final
size and then shrunk, which smooths the edges.

frame_renderer.py calls this module; nothing else should need to.
"""

import math
from typing import Iterator

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from asmr_agent.templates.bouncing_balls import FrameState
from asmr_agent.templates.template_interface import SimulationResult

SUPERSAMPLE_FACTOR = 2            # draw at this many times the final size, then shrink

# Soft dark lighting: the background is a little lighter around the arena and
# darker towards the screen edges.
CENTER_GLOW_WALL_COLOR_SHARE = 0.10  # how much of the wall colour tints the glow behind the arena
EDGE_DARKENING_FACTOR = 0.65         # background brightness at the far corners, relative to its colour
GLOW_FALLOFF_DISTANCE_PX = 1100.0    # distance from the arena centre where the glow has fully faded
DITHER_LEVELS = 0.6                  # tiny fixed noise so the dark gradient shows no bands
DITHER_SEED = 0                      # same noise every frame and every video: no flicker

# Ball look.
BALL_GLOW_RADIUS_SHARE = 0.45     # glow reaches this far beyond the ball edge, as a share of the radius
BALL_GLOW_OPACITY = 0.30          # glow strength at the ball edge
SPRITE_DRAW_FACTOR = 4            # ball sprites are drawn this much larger, then shrunk, for smooth edges


Color = tuple[int, int, int]


def _hex_to_rgb(hex_color: str) -> Color:
    hex_digits = hex_color.lstrip("#")
    return (int(hex_digits[0:2], 16), int(hex_digits[2:4], 16), int(hex_digits[4:6], 16))


def _make_background(result: SimulationResult) -> Image.Image:
    """The background at drawing size: palette colour, a soft glow around the arena, dark edges."""
    width_px, height_px = result.width_px, result.height_px
    background_rgb = np.array(_hex_to_rgb(result.scene["background_color"]), dtype=np.float64)
    wall_rgb = np.array(_hex_to_rgb(result.scene["wall_color"]), dtype=np.float64)
    center_rgb = background_rgb + CENTER_GLOW_WALL_COLOR_SHARE * (wall_rgb - background_rgb)
    edge_rgb = background_rgb * EDGE_DARKENING_FACTOR

    center_x_px, center_y_px = result.scene["arena_center_px"]
    column_px, row_px = np.meshgrid(np.arange(width_px) + 0.5, np.arange(height_px) + 0.5)
    distance_share = np.clip(np.hypot(column_px - center_x_px, row_px - center_y_px)
                             / GLOW_FALLOFF_DISTANCE_PX, 0.0, 1.0)
    edge_weight = distance_share * distance_share * (3 - 2 * distance_share)   # smooth ease
    pixels = (center_rgb * (1 - edge_weight)[..., None] + edge_rgb * edge_weight[..., None])

    noise = np.random.default_rng(DITHER_SEED).uniform(-DITHER_LEVELS, DITHER_LEVELS,
                                                       size=(height_px, width_px, 1))
    pixels = np.clip(np.round(pixels + noise), 0, 255).astype(np.uint8)
    final_size = Image.fromarray(pixels, "RGB")
    return final_size.resize((width_px * SUPERSAMPLE_FACTOR, height_px * SUPERSAMPLE_FACTOR),
                             Image.Resampling.BILINEAR)


def _wall_polylines(wall_pieces: list) -> list[list[tuple[float, float]]]:
    """Join touching wall pieces into continuous lines, so corners draw without notches."""
    polylines: list[list[tuple[float, float]]] = []
    for start, end in wall_pieces:
        if polylines and math.dist(polylines[-1][-1], start) < 1e-6:
            polylines[-1].append(tuple(end))
        else:
            polylines.append([tuple(start), tuple(end)])
    # The wall goes round in a circle: the last line may continue into the first.
    if len(polylines) > 1 and math.dist(polylines[-1][-1], polylines[0][0]) < 1e-6:
        polylines[0] = polylines.pop() + polylines[0][1:]
    return polylines


def _make_ball_sprite(color: Color, radius_px: float) -> tuple[Image.Image, int]:
    """A ball with its glow, at drawing size, as RGBA. Returns the sprite and its half-width in pixels."""
    glow_radius_px = radius_px * (1 + BALL_GLOW_RADIUS_SHARE)
    half_width_px = math.ceil(glow_radius_px * SUPERSAMPLE_FACTOR) + 2
    scale = SPRITE_DRAW_FACTOR * SUPERSAMPLE_FACTOR
    big_size_px = half_width_px * 2 * SPRITE_DRAW_FACTOR
    big_center_px = big_size_px / 2

    glow = Image.new("L", (big_size_px, big_size_px), 0)
    glow_draw = ImageDraw.Draw(glow)
    glow_draw.ellipse([big_center_px - radius_px * scale, big_center_px - radius_px * scale,
                       big_center_px + radius_px * scale, big_center_px + radius_px * scale],
                      fill=round(255 * BALL_GLOW_OPACITY))
    glow = glow.filter(ImageFilter.GaussianBlur(radius_px * BALL_GLOW_RADIUS_SHARE * scale / 2))

    disc = Image.new("L", (big_size_px, big_size_px), 0)
    ImageDraw.Draw(disc).ellipse([big_center_px - radius_px * scale, big_center_px - radius_px * scale,
                                  big_center_px + radius_px * scale, big_center_px + radius_px * scale],
                                 fill=255)

    alpha = Image.fromarray(np.maximum(np.asarray(glow), np.asarray(disc)), "L")
    sprite = Image.new("RGBA", (big_size_px, big_size_px), color + (0,))
    sprite.putalpha(alpha)
    return sprite.reduce(SPRITE_DRAW_FACTOR), half_width_px


class BouncingBallsRenderer:
    """Draws every frame of one bouncing balls video. Builds the parts that never change once."""

    def __init__(self, result: SimulationResult):
        self.result = result
        self.background = _make_background(result)
        self.wall_rgb = _hex_to_rgb(result.scene["wall_color"])
        self.wall_polylines = _wall_polylines(result.scene["wall_pieces"])
        # pymunk's wall thickness is the distance from the centre line to the edge.
        self.wall_line_width_px = round(2 * result.scene["wall_thickness_px"] * SUPERSAMPLE_FACTOR)
        self.arena_center_x_px, self.arena_center_y_px = result.scene["arena_center_px"]
        self._sprites: dict[tuple[str, float], tuple[Image.Image, int]] = {}

    def _sprite_for(self, color: str, radius_px: float) -> tuple[Image.Image, int]:
        key = (color, radius_px)
        if key not in self._sprites:
            self._sprites[key] = _make_ball_sprite(_hex_to_rgb(color), radius_px)
        return self._sprites[key]

    def draw_frame(self, frame: FrameState) -> np.ndarray:
        """One frame as a height x width x 3 array of 0-255 RGB values."""
        canvas = self.background.copy()
        draw = ImageDraw.Draw(canvas)

        cos_angle = math.cos(frame.arena_rotation_radians)
        sin_angle = math.sin(frame.arena_rotation_radians)
        for polyline in self.wall_polylines:
            points = [((self.arena_center_x_px + x * cos_angle - y * sin_angle) * SUPERSAMPLE_FACTOR,
                       (self.arena_center_y_px + x * sin_angle + y * cos_angle) * SUPERSAMPLE_FACTOR)
                      for x, y in polyline]
            draw.line(points, fill=self.wall_rgb, width=self.wall_line_width_px, joint="curve")
            end_radius_px = self.wall_line_width_px / 2   # round ends at the gap
            for end_x, end_y in (points[0], points[-1]):
                draw.ellipse([end_x - end_radius_px, end_y - end_radius_px,
                              end_x + end_radius_px, end_y + end_radius_px], fill=self.wall_rgb)

        for ball in frame.balls:
            if ball.opacity <= 0:
                continue
            sprite, half_width_px = self._sprite_for(ball.color, ball.radius_px)
            mask = sprite.getchannel("A")
            if ball.opacity < 1:
                mask = mask.point(lambda alpha, opacity=ball.opacity: round(alpha * opacity))
            top_left = (round(ball.x_px * SUPERSAMPLE_FACTOR) - half_width_px,
                        round(ball.y_px * SUPERSAMPLE_FACTOR) - half_width_px)
            canvas.paste(sprite.convert("RGB"), top_left, mask)

        return np.asarray(canvas.reduce(SUPERSAMPLE_FACTOR))

    def frames(self) -> Iterator[np.ndarray]:
        for frame in self.result.frames:
            yield self.draw_frame(frame)


def render_frames(result: SimulationResult) -> Iterator[np.ndarray]:
    """Every frame of the video, one at a time, so the whole video never sits in memory."""
    return BouncingBallsRenderer(result).frames()
