# Assignment Studio Chat Message Actions (Copy & Retry-with-Rewind) Design

## 1. Goals
Bring Assignment Studio Co-Pilot chat in line with LectureScribe Notebook ([notebook-chat-message-actions-design.md](file:///home/dipes/projects/lecturescribe/docs/notebook-chat-message-actions-design.md)):
1. Every **user message** and **assistant message** exposes clean **Copy** (`Copy` / `Copied`) and **Retry** (`Rewind & retry`) action buttons.
2. Clicking **Retry** on any user message or assistant reply **rewinds** the conversation to that user turn in both UI state and Neon Postgres `chat_history`, then re-sends that prompt cleanly.
3. Extract a shared `<ChatMessageActionsBar>` component so Studio and Notebook share the same Copy/Retry UI primitives instead of duplicating button markup.

## 2. Reuse & Layer Boundaries
- **Backend (`backend/main.py` & `backend/assignment_studio_service.py`)**:
  - `StudioChatRequest` ([main.py](file:///home/dipes/projects/lecturescribe/backend/main.py#L7794-L7799)): add optional `rewind_to_index: Optional[int] = Field(default=None, ge=0)` (backward-compatible, strict `ConfigDict(extra="forbid")`).
  - `studio_chat_turn` ([assignment_studio_service.py](file:///home/dipes/projects/lecturescribe/backend/assignment_studio_service.py#L1198)): accept optional `rewind_to_index: Optional[int] = None`; when provided, slice `chat_history = chat_history[:rewind_to_index]` before appending the retried user message and persisting to DB, and return full `chat_history` (not just delta) so the UI stays 100% in sync.
- **Frontend (`frontend/src/components/common/ChatMessageActionsBar.jsx` & `AssignmentStudio.jsx`)**:
  - Create reusable presentational `ChatMessageActionsBar.jsx` (`<= 110` lines) supporting Copy + Retry (disabled while sending, explicit `aria-label`s, light/dark styling).
  - Add `handleRetryMessage(msgIdx)` in `AssignmentStudio.jsx` (mirroring `LectureScribeNotebook.jsx`'s `handleRetryAiMessage`: walks back to the nearest `user` turn, rewinds local `chatHistory`, and posts `{ message, model_name, rewind_to_index }` to `/studio/{session_id}/chat`).
  - Keep existing single debug ID per message (`request_id` on Co-Pilot replies, `message_id` on user messages).

## 3. Edge Cases & Security
- **Concurrent sends**: Retry is disabled while `sendingMessage` is `true`.
- **Out-of-bounds `rewind_to_index`**: Negative values rejected with `422` by Pydantic (`ge=0`); values larger than `len(chat_history)` safely clamp via Python slicing (`chat_history[:idx]`).
- **RBAC**: Enforced by existing `_require_studio_session_access` on `POST /studio/{session_id}/chat`.
- **Failed retry**: Rolls back UI `chatHistory` to the pre-retry state and surfaces the error alert.

## 4. Verification
- **Backend**: `py_compile` + `pytest backend/tests/test_assignment_studio.py -q` verifying `rewind_to_index` truncates DB `chat_history` and re-runs the turn, and negative `rewind_to_index` returns `422`.
- **Frontend**: `npx vitest run src/components/course/__tests__/AssignmentStudio.test.jsx` verifying Copy and Retry-with-Rewind on both user and assistant messages (sending `rewind_to_index` and replacing rewound turns in UI).
