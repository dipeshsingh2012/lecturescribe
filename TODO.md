# LectureScribe Project TODOs

## Priority 1: Moodle Source URL & Cloud Storage Deep-Linking

- [x] **Extension: Auto-Save Moodle Source URL to Database**
  - In `extension/content/content.js`: When a video is detected on Moodle (`learning.iiitdwd.ac.in`), capture the current page URL (`window.location.href`) and Moodle breadcrumb course title.
  - Automatically sync this mapping to LectureScribe via a background call to `POST /api/moodle/map-video` (or during `UPLOAD_TO_GCS`).
  - Store `moodle_url` / `source_url` in the PostgreSQL database (`lecturescribe_videos` and `lecturescribe_user_library`).

- [x] **Backend: Moodle URL Mapping Endpoint**
  - Add `POST /api/moodle/map-video` in `backend/main.py`.
  - Update `lecturescribe_videos` schema/table to ensure `source_url` or `moodle_url` stores the actual Moodle page link (e.g., `https://learning.iiitdwd.ac.in/mod/page/view.php?id=3111`) rather than raw `https://video.lecturescribe.local/<id>`.

- [x] **Frontend: Deep-Link & Broken Video Indicator**
  - In `LecturePlayer.jsx`: Detect when a lecture video only has a broken external embed and is not yet in GCS.
  - Render an actionable placeholder with the linking strategy below.

### Moodle URL Linking Strategies (Implementation Options)

1. **Strategy A: Native Moodle Course Search (Immediate fallback)**
   - Link format: `https://learning.iiitdwd.ac.in/course/search.php?search={encodeURIComponent(course_name)}`
   - Lands directly on search results for the course on Moodle. Works for all existing lectures without storing Moodle IDs.
   - Include a 1-click `[📋 Copy Session Title]` button (e.g., `Live session -3`) so the user can locate the recording in seconds.

2. **Strategy B: Static Moodle Course ID Table (1-Click to Course Home)**
   - Maintain a course ID lookup dictionary in `backend/database.py` or frontend for the 8 active courses:
     - `Introduction to AI in Healthcare` -> `course/view.php?id=<id>`
     - `Machine Learning Paradigms` -> `course/view.php?id=<id>`
     - `Data Science Lab` -> `course/view.php?id=<id>`
     - etc.
   - Opens the course main page directly on Moodle where all lecture session links reside.

3. **Strategy C: Extension Smart Hash Locator (Automated Seek & Sync)**
   - Link format: `https://learning.iiitdwd.ac.in/my/#ls-locate-course={course}&session={session}&vid={video_id}`
   - Extension content script intercepts the hash on Moodle:
     - Automatically matches and clicks the course card on the user's Moodle dashboard (`/my/`).
     - Scans the course topic page for the matching session link/title.
     - Navigates directly to the sub-page (`mod/page/view.php?id=...`), captures stream tokens, and triggers GCS sync.

4. **Strategy D: Exact Page URL from Extension Capture (Permanent Resolution)**
   - Once the user visits the page or Strategy C runs once, the extension stores the exact `https://learning.iiitdwd.ac.in/mod/page/view.php?id=...` URL in PostgreSQL.
   - Future deep-links go straight to the video sub-page: `mod/page/view.php?id={id}#ls-sync=1`.

- [x] **Frontend: Native GCS Video Player**
  - In `LecturePlayer.jsx`: If `gcs_video_url` exists in the lecture payload, switch from external `<iframe>` to native HTML5 `<video>` player with WebVTT subtitle track.
  - Adapt `useLecturePlayer` to sync transcript cues using standard `video.ontimeupdate` and `video.currentTime`.

## LLM-Pulse Observability & Multi-Model Routing Rollout

- [x] **Backfill & Local Integration:** Backfilled 1,245 historical audit events to `llm-pulse` Cloud Run / Neon DB, replaced `backend/llm_audit.py` with a thin fail-open `llm-pulse` adapter, wired `resolve_llm_pulse_route` into `backend/llm_router.py`, and removed redundant `/api/llm-audit/*` routes, `database.py` audit methods, and `LLMAuditView.jsx`.
- [ ] **Production Env Vars:** Set `LLM_PULSE_CONTROL_PLANE_URL=https://llm-pulse-control-plane-436441672388.us-central1.run.app`, `LLM_PULSE_API_KEY` (from `llm-pulse/.env` `LECTURESCRIBE_PROD_API_KEY`), and `LLM_PULSE_ENV=prod` in LectureScribe's production deployment environment.
- [ ] **Optional Cloud Run Sidecar:** Attach `us-central1-docker.pkg.dev/llm-pulse-2012/llm-pulse/sidecar:latest` on `127.0.0.1:4319` (`LLM_PULSE_SIDECAR_URL=http://127.0.0.1:4319`) for `<1ms` local policy cache & SQLite spill-to-disk buffering.
- [ ] **Feedback Loop Wiring:** Emit explicit/implicit user feedback (`POST /v1/feedback`) from AI Tutor thumbs/regenerations and edited summaries/notes back to `llm-pulse` with `trace_id`.
- [ ] **Archive Table Cleanup:** Once production streaming into `llm-pulse` is verified for 1–2 weeks, manually drop the archived `lecturescribe_llm_audit_logs` table from LectureScribe's `neondb`.

## Completed
- [x] Adaptive HLS fragmented MP4 downloader & muxer via `yt-dlp` and `imageio-ffmpeg` in `backend/gcs_storage.py`.
- [x] Stream progressive MP4 & adaptive HLS directly into Google Cloud Storage bucket (`gs://lecturescribe-resources`).
- [x] Extension MV3 packaging for Chrome and Firefox in `extension/dist/`.
- [x] Cloud deployment architectural guides for Cloud Run and Cloud Functions Gen 2 (`docs/`).
- [x] GCS bucket hierarchy and direct playback architectural analysis (`docs/`).

