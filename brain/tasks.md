# Task Tracker

Source: [design.md](design.md). Sorted in order of picking. Created 2026-12-14.

Status values: Not started, In progress, Done, Blocked (needs a decision from the owner).

| # | Task | Description | Status |
|---|------|-------------|--------|
| 1 | Project scaffold | Create the Python package `asmr_agent/` with the module folders from design.md (scheduler, templates, concept, video_generation, validate, approval, upload, store) and dependency list. | Done (2026-12-18) |
| 2 | Secrets handling | Load API keys and OAuth tokens from macOS Keychain or an untracked `.env`. Add `.gitignore` entries. Never commit secrets. | Done (2026-12-18) |
| 3 | Store: SQLite and state machine | Database for videos, briefs, params, seeds, fingerprints, metrics. Per-video states: generating, validated, awaiting_approval, approved, edit_requested, rejected, expired, uploading, uploaded, failed_upload, failed_generate. Per-day folder `runs/<date>/`. | Done (2026-12-18) |
| 4 | Template: bouncing balls | `sample_params(rng, history)` and the pymunk simulation returning frames and audio events. Seed saved per video. | Done (2026-12-18) |
| 5 | Frame renderer | Draw frames at 1080×1920 with safe zones, dark palette, no flashing. | Done (2026-12-18) |
| 6 | Sound synthesis | Synthesize clink, bell and piano sounds in code (licence-safe). See [spec.md](spec.md#sound-synthesis-decided-2026-12-28). | Done (2026-12-28) |
| 7 | Encode | ffmpeg encode to the format in [spec.md](spec.md#video-format). See [spec.md](spec.md#encoding-decided-2026-12-28). | Done (2026-12-28) |
| 8 | Validate: format check | ffprobe check of duration (10–15 s), resolution, fps and codecs. See [spec.md](spec.md#format-check-decided-2026-12-28). | Done (2026-12-28) |
| 9 | Validate: photosensitivity check | Frame-to-frame brightness change must stay below a threshold. Threshold value not set in design.md. Threshold decided 2026-12-18, see [spec.md](spec.md#photosensitivity-check-decided-2026-12-18). | Done (2026-12-28) |
| 10 | Concept writer | Call the Claude API once per day and return the daily brief as structured JSON that fills the chosen template's settings. Save the brief in the database. | Not started |
| 11 | Uniqueness: record keeping | Save template, parameter set, seed, brief text and a perceptual-hash fingerprint (about 10 evenly spaced frames) for every video. | Not started |
| 12 | Uniqueness: checks | Parameter distance, brief similarity and visual fingerprint checks against past videos of the same template. Up to 2 retries, then `failed_generate`. | Blocked (thresholds, which parameters count, embeddings vs LLM check are open) |
| 13 | Template selection | Choose the least recently used template, random tie-break. | Not started |
| 14 | `generate` entrypoint | Wire pipeline steps 1–5: choose template, write brief, sample params, render, validate (retry up to 2 times with a new seed). Runs at most once per date. | Not started |
| 15 | Alerts | Send a failure email and write state when any step fails. | Not started |
| 16 | Approval: email and tokens | Send email with brief, caption, hashtags, private video link and Approve / Edit / Reject links. Signed single-use tokens. | Not started |
| 17 | Approval: local video hosting | Serve the video from the laptop for the private link. Reachable only on the same network while the laptop is on. | Not started |
| 18 | `poll` entrypoint | Run about every 10 minutes. Read approval state. Handle edit requests (regenerate with notes, maximum 2 attempts, new email), rejection, and expiry at 24 hours. | Not started |
| 19 | Upload: YouTube | YouTube Data API upload as a Short with the approved caption and hashtags. Record the result. | Blocked (account, API setup, synthetic-content disclosure question are open) |
| 20 | Upload: X | X API v2 media upload with the approved caption and hashtags. Record the result. | Blocked (account and API setup are open) |
| 21 | Scheduling | launchd plists: `generate` daily at 08:00 IST, `poll` about every 10 minutes. | Not started |
| 22 | Metrics and `report` command | Counters: generated, approved, edit requested, uploaded, failed upload, failed generate, rejected, expired. `report` prints totals. | Not started |
| 23 | Rights ledger | Table of every asset with source and licence. Generated assets recorded as "generated". Fonts must be CC0 or OFL. | Not started |
| 24 | Template: blocks game | Second template with `sample_params` and simulation. Design.md gives no details of the game. | Blocked (game rules not defined) |
| 25 | Branding / watermark | Decide and implement. | Blocked (not decided in design.md) |
| 26 | Reliability review | Decide whether the laptop is reliably on at 08:00, or move to cloud. | Blocked (open question) |
| 27 | Video retention | Delete a video's MP4 30 days after it is uploaded, rejected or expired; keep its database row and fingerprint. See [spec.md](spec.md#video-retention-decided-2026-12-18). Added 2026-12-18. | Not started |
| 28 | Background music | Soft background music under the sound effects (spec.md, Rules Every Video Follows: Audio). Must be generated or licence-safe. Added 2026-12-28. | Blocked (style of the music not decided) |
