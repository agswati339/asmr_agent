# Spec

How the agent works. See [intent.md](intent.md) for what and why.

## Video Format

- Duration: 10–15 seconds.
- Resolution: 1080×1920.
- Aspect ratio: 9:16 (vertical).
- Codec / container: MP4, H.264 (High profile), yuv420p pixel format, `faststart` enabled so it starts playing before fully downloaded. Video bitrate around 8–12 Mbps, constant frame rate.
  > **Superseded 2026-12-28 (in part):** video bitrate is up to about 12 Mbps, not a fixed 8–12 Mbps. The encoder aims at 10 Mbps, but simple scenes come out lower (about 5 Mbps measured on bouncing balls, already close to lossless). Padding to reach 8 Mbps would add no quality. See [Encoding](#encoding-decided-2026-12-28). The other format rules are unchanged.
- Frame rate: 30 fps.
- Audio: AAC-LC, 48 kHz, stereo, 192 kbps. Loudness normalised to around -14 LUFS so it isn't quieter or louder than other videos in the feed.
- Safe zone: keep text and the key action out of the top ~250 px and bottom ~400 px, and away from the right edge, where YouTube Shorts and X overlay buttons and captions.

## Video Content

Theme: **physics simulations**. Every day the agent invents a new video concept within this theme and generates it. Concepts are not limited to any one setup (balls, circles, etc.). Any physics idea that makes a satisfying, watchable simulation is in scope.

> **Superseded 2026-12-11:** the paragraph above is replaced by a template-based approach, as decided in [design.md](design.md). The agent now keeps a list of templates (e.g. bouncing balls physics simulation, blocks game). Each day it chooses one template and generates a unique video within that template. The old text is kept for reference.
>
> The daily run follows the pipeline in [design.md](design.md#pipeline): wake up, choose a template, generate a video, validate uniqueness, send for approval, wait for approval, upload. Generation method: AI generated. The other open items (tools, variety, branding, hosting the video link, approve/reject/timeout handling, where it runs, time zone, failure alerts) stay TBD in design.md.

### Daily Concept

Each day, before generating anything, the agent writes a short concept brief:

- Physics idea: the concept or phenomenon being simulated (e.g. gravity, collisions, pendulums, springs, fluids, chain reactions).
- Scene: what is on screen and what happens.
- Hook: what makes the viewer keep watching (a question, a build-up, a near-miss).
- Payoff: what happens at the end that rewards watching to the end.
- Sounds: which events trigger which sounds.
- Text overlay: what it says.
- Title, caption and hashtags.

The brief is included in the approval email alongside the video.

### Uniqueness

> **Updated 2026-12-11:** uniqueness is now generated and checked among videos of the chosen template (see [design.md](design.md#uniqueness)). How to generate it is still to be brainstormed as a separate thread.

- Every concept must be different from all previous videos, not just a re-colour of an earlier one.
- The agent keeps a history of past concepts (brief + key parameters) and checks each new concept against it.
- How "different enough" is judged:

### Rules Every Video Follows

These apply to all concepts, whatever the physics idea.

**Camera**
- Close-up on the action.
- Static camera, no movement.
- One continuous shot, no cuts.

**Look**
- Soft, dark lighting.
- Plain background.
- Stylized, no humans or hands.
- Colour palette: Black / Blue / Purple etc

**Pacing**
- Starts slow, pace increases slightly over the video.
- No loop: the end does not flow back into the start.

**Audio**
- Sound effects tied to on-screen events (hits, drops, escapes), e.g. soft dab, piano notes, drop, clunk.
- Soft background music.
- Soft mix, not exaggerated.

**Text Overlay**
- Short text on screen.
- Position on screen: Depends on videos. Text should not block the video.
- When it appears: Again, it has to be judged based on the video.

### Example Concept

One example of a concept the agent could produce. It is a reference, not a template to repeat.

> **Superseded 2026-12-11 (in part):** under the template approach in [design.md](design.md), bouncing balls is one of the templates. The line above is kept for reference.

- Physics idea: bouncing collisions inside a boundary.
- Scene: a circle with a small opening in its wall. Balls drop in from above and bounce off the inner walls of the circle, trying to escape through the opening.
- Ball drops: one new ball every 4 seconds.
- Escape window: each ball has 4 seconds to escape through the opening.
- Hook: the viewer waits to see whether the ball escapes.
- Pace: slow, slightly increasing.
- Sounds: soft dab, piano, drop and clunk on collisions.


### Template: Bouncing Balls (decided 2026-12-18)

- Scene: balls drop into an arena with one gap in its wall and try to escape through it. A ball that has not escaped within its escape window fades out.
- The simulation returns per-frame object state (positions, colours, arena angle) and sound events (drop, wall hit, ball-on-ball hit, escape). It does not draw pixels; the frame renderer does.
- `sample_params` draws several candidate parameter sets and keeps the one least like past videos of this template. It has no pass/fail threshold; that is the uniqueness check's job.
- The arena sits inside the safe zone (see [Video Format](#video-format)).
- Parameter ranges:
  - Duration: 10–15 s.
  - Arena shape: circle, rounded square or hexagon; rotation 0–0.6 rad/s, either direction.
  - Gap size: 8–20% of the wall.
  - Ball spawn: interval starts at 2.5–4 s and shrinks each time (×0.85–0.95) so the pace increases.
  - Escape window: 3–5 s.
  - Gravity: 600–1400 px/s².
  - Bounciness: 0.85–0.98.
  - Ball radius: 25–50 px.
  - Colours: one dark blue/purple palette per video.
  - Sound notes: one musical scale per video.

### Frame Renderer (decided 2026-12-18)

- Each template has its own renderer, because each template's simulation describes its frames in its own way. One shared entry point picks the renderer by template name.
- Frames are produced one at a time as RGB images, so the encoder can stream them and the whole video is never held in memory.
- Frames are drawn at 2× size and shrunk, for smooth edges.
- No flashing by design: the background is built once and is identical on every frame; only small objects move or fade. A measured photosensitivity check is still needed (validate step).
- Bouncing balls look: dark palette background, lighter around the arena and darker at the screen edges; the arena wall in the palette's wall colour; each ball a solid disc with a faint soft glow, faded by its opacity.
- Text overlay is not drawn yet. It waits on the daily brief (which supplies the text) and a CC0 or OFL font recorded in the rights ledger.

### Sound Synthesis (decided 2026-12-28)

- All sounds are synthesized in code from sine waves (piano, bell, clink). No recorded samples, so nothing to license; recorded as "generated" in the rights ledger.
- Same pattern as the frame renderer: each template has its own module that decides which note each sound event plays; one shared entry point picks it by template name and mixes the notes.
- Output: one stereo track, 48 kHz, exactly as long as the video.
- Bouncing balls sounds:
  - Drop: soft piano note on the scale's root, one octave down.
  - Wall hit: piano note; each ball keeps its own note of the scale.
  - Ball-on-ball hit: clink on that ball's note, one octave up.
  - Escape: bell on the scale's highest note (the payoff sound).
  - Volume follows the event's loudness; stereo position follows the ball's position across the screen.
- The mix keeps peaks at about -3 dBFS. Normalising to about -14 LUFS (see [Video Format](#video-format)) is done at encode time with ffmpeg's `loudnorm`, not in the sound step.
- Background music (see [Audio](#rules-every-video-follows)) is not part of sound synthesis yet; it is tracked as a separate task.

### Encoding (decided 2026-12-28)

- Encoder: ffmpeg with `libx264` (not the Mac hardware encoder), so output is the same across machines. ffmpeg is a system tool installed with Homebrew, not a Python package.
- Frames are piped into ffmpeg one at a time; the whole video is never held in memory.
- Video bitrate: target 10 Mbps, cap 12 Mbps. Simple scenes come out lower; no filler padding.
- Colour: converted from RGB with the BT.709 (HD) formula and labelled BT.709, limited range, so players show the intended blues and purples.
- Keyframe every 2 seconds.
- Loudness: ffmpeg first measures the synthesized track, then one fixed volume change brings it to -14 LUFS, lowered if needed so the true peak stays at or below -1 dBTP. ffmpeg's live loudness adjustment is not used, because it makes sparse tracks pump.
- The file is written under a temporary name and renamed only when ffmpeg succeeds, so a failed encode never leaves a file that looks finished.

### Format Check (decided 2026-12-28)

Part of the validate step. Reads the finished MP4 with ffprobe (and ffmpeg for loudness) and checks every rule from [Video Format](#video-format) and [Encoding](#encoding-decided-2026-12-28) that can be read from the file.

- Video: exactly one stream; H.264 High; yuv420p; 1080×1920; 30 fps, constant; labelled BT.709, limited range.
- Duration: the video stream (frame count ÷ frame rate) is 10.0–15.0 s. The audio may differ from the video by at most 0.1 s (AAC adds a few milliseconds of padding).
- Video bitrate: at most 12.6 Mbps (the 12 Mbps cap + 5%).
- Audio: exactly one stream; AAC-LC; 48 kHz; stereo; 192 kbps ±10%.
- Loudness: -14 ±1 LUFS; true peak at most -0.5 dBTP.
- Faststart: the index (`moov`) comes before the media data (`mdat`) in the file.
- The expected values are written into the check itself, not read from the encoder's settings, so a wrong encoder setting cannot pass.
- Every broken rule is reported, not only the first. A missing file or a missing ffprobe or ffmpeg is a setup error, not a failed check.

### Photosensitivity Check (decided 2026-12-18)

Based on ITU-R BT.1702, Ofcom and WCAG "three flashes" guidance.

- Brightness is measured as relative luminance, 0 (black) to 1 (white).
- A change: between two consecutive frames, at least 25% of the screen area gets brighter, or at least 25% gets darker, by 0.1 or more, where the darker of the two states is below 0.8.
  > **Superseded 2026-12-28 (in part):** each frame is compared with each of the 5 frames before it, not only the one just before, so a flash spread over several frames (each step below 0.1) is still caught. A run of changes in the same direction counts as one change. The 25% / 0.1 / below-0.8 rule is unchanged.
- A flash: a pair of opposite changes (brighter then darker, or darker then brighter).
- A video fails if any 1-second window (30 frames) holds more than 3 flashes.
  > **Superseded 2026-12-28:** read cautiously, a video fails if any 1-second window holds 7 or more changes (more than 3 complete flashes would need 8).
- A separate red-flash rule is not checked yet; current palettes have no saturated red.
- No palette may contain saturated red (red at 80% or more of R+G+B, the ITU-R BT.1702 definition); a test enforces this while the red-flash rule is not checked. (2026-12-28)
- Measured on the encoded MP4, what viewers see: decoded by ffmpeg with the BT.709 formula and shrunk to 270×480 by averaging pixel blocks. The rule is about large areas, so the shrinking barely changes it. (2026-12-28)
- A missing file or a missing ffmpeg is a setup error, not a failed check. (2026-12-28)

## Video Retention (decided 2026-12-18)

- A video's MP4 file is deleted 30 days after the video is uploaded, rejected or expired.
- Its database row, settings, brief and frame fingerprint are kept, so the uniqueness check still works.

## Post Text

- Caption: catchy and related to the video.
- Hashtags: related to the video.
- Who writes them, and are they part of approval: AI writes, yes they are part of approval.

## Approval Flow

- Approval email address: agarwal.swati339@gmail.com


## Upload TBD

- Platforms and accounts: Youtube and X. Accounts - to be decided
- Format per platform (e.g. YouTube Shorts):  shorts, reels.
- API access and setup: to be given.

