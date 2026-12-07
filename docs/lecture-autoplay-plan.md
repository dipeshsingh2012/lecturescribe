# Implementation Plan: "Up Next" Lecture Auto-Play

## Goal
Automatically advance to the next lecture in a course when the current lecture finishes, using a **5-second "Up Next" countdown overlay**, a **YouTube-style control-bar toggle** persisted in `localStorage` (default: **ON**), and graceful handling of browser autoplay policies (unmuted playback when allowed; stay paused with the Play button if blocked—never surprise-mute).

---

## Architecture & Component Changes

### 1. Preference Persistence (`localStorage`)
- **Storage key:** `lecturescribe_autoplay_next`
- **Default value:** `true` (when key is absent or storage is unavailable)
- **Files:** `frontend/src/components/lecture/LecturePlayer.jsx`
- Initialize `autoPlayNext` via a safe `useState` lazy initializer wrapped in `try/catch`, and persist toggles back to `localStorage`.

### 2. Player Control-Bar Auto-Play Toggle
- **Files:** `frontend/src/components/lecture/LecturePlayer.jsx` (right-side control bar)
- Add a compact, YouTube-style pill toggle switch in the right-side player control bar (next to the playback speed and subtitles controls):
  - Accessible `role="switch"`, `aria-checked={autoPlayNext}`, `aria-label="Auto-play next lecture"`.
  - MUI `Tooltip` showing `"Auto-play is on"` / `"Auto-play is off"`.
  - Turning Auto-Play **OFF** while the countdown overlay is active immediately cancels the countdown.

### 3. End-of-Video Detection (HTML5 Video + Iframe Embeds)
- **HTML5 `<video>`:** In `onEnded` (`frontend/src/components/lecture/LecturePlayer.jsx`):
  - If `autoPlayNext && nextLecture`, start the 5-second countdown (`upNextSeconds = 5`) and keep controls visible.
  - Guard against rapid re-triggers if `onEnded` fires twice.
- **Vimeo / Iframe embeds:** In `frontend/src/hooks/useLecturePlayer.js`:
  - Add an optional `onVideoEnded` callback parameter to `useLecturePlayer` (invoked inside `handleEnded` after persisting 100% completion to DB) and wire it from `frontend/src/components/views/LectureWorkspace.jsx` / `frontend/src/App.jsx` so embedded Vimeo/iframe lectures also trigger the same "Up Next" overlay.

### 4. 5-Second "Up Next" Countdown Overlay
- **Files:** Create `frontend/src/components/lecture/UpNextOverlay.jsx` rendered inside the video stage in `frontend/src/components/lecture/LecturePlayer.jsx`.
- **UI & Behavior:**
  - Centered translucent dark glass card over the video player (only shown when `upNextSeconds !== null && nextLecture`).
  - Displays:
    - Circular countdown ring + `"Up Next in {upNextSeconds}s"` label
    - Next lecture title (`getLectureTitle(nextLecture)`) and position (`Lecture {currentIndex + 2} of {totalLectures}`)
    - **"Play Now"** button (triggers immediate transition)
    - **"Cancel"** button (clears timer and dismisses overlay)
  - **Cancellation guards:**
    - Automatically cancels on: clicking **Cancel**, pressing `Escape`, seeking/replaying the current video (`onPlay` / `onSeeked`), toggling Auto-Play **OFF**, or switching lectures manually (`activeData?.videoId` change / unmount).

### 5. Cross-Lecture Auto-Play Handoff & Browser Policy Handling
- **Files:** `frontend/src/components/lecture/LecturePlayer.jsx`
- When the countdown hits `0` or the user clicks **"Play Now"**:
  1. Record the target `video_id` in a `pendingAutoPlayIdRef` (and `sessionStorage` key `lecturescribe_pending_autoplay` in case the route remounts).
  2. Call `handleNavigateLecture(nextLecture)`.
- When the target lecture's `<video>` becomes playable (`onLoadedMetadata` / `onCanPlay`):
  1. Verify the pending target matches `activeVid`, then immediately clear the handoff flag (one-shot).
  2. **Infinite-loop guard:** If the next lecture's saved resume position is already at the very end (`currentTime >= duration - 3`), reset `currentTime = 0` before calling `play()`.
  3. Call `video.play()` **unmuted** (respecting existing user volume/mute state):
     - On success: update `wantPlayRef.current = true` and `handlePlayStateChange(true)`.
     - On rejection (`NotAllowedError` / browser autoplay block): do **not** mute the video; keep `isPlaying = false` so the standard center Play button remains available.

---

## Verification Plan
Add Vitest unit tests covering:
1. **Persistence:** Toggle defaults to `true`, persists `false`/`true` to `localStorage`, and recovers cleanly if `localStorage` throws.
2. **Countdown flow:** Firing `ended` with `autoPlayNext=true` and a `nextLecture` displays the 5s overlay; advancing fake timers by 5s invokes `handleTranscribe` with `nextLecture.video_id`.
3. **Controls & cancellation:** Clicking **Play Now** navigates immediately; clicking **Cancel**, pressing `Escape`, replaying the video, or toggling Auto-Play OFF cancels navigation.
4. **Boundary cases:** No overlay when `autoPlayNext=false` or on the last lecture (`nextLecture === null`).
5. **Browser policy fallback:** When `video.play()` rejects with `NotAllowedError`, the player remains paused and unmuted with no unhandled rejection.
