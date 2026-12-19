# Notebook Chat Message Actions (ID, Copy, Retry-with-Rewind) Design

## 1. Goals
Bring LectureScribe Notebook Co-Pilot chat in line with Google Colab chat expectations:
1. Every **user message** displays a copyable **Message ID** (`msg_<8hex>`, falling back to `#<1-based index>` for legacy messages), a **Copy** button, and a **Retry** button (not hidden once the AI replies).
2. Clicking **Retry** on any user message (or assistant reply) **rewinds** the conversation to that user message in both UI state and DB `chat_history`, then re-sends it cleanly.
3. Every **assistant message** also exposes a **Copy** button alongside its existing `ResponseTimeBadge` (`model`, `ms`, clickable `request_id`) and `Retry` action.

## 2. Reuse
- Reuse `_new_message_id()` (`msg_<8hex>`) and `append_studio_chat_message()` in [assignment_studio_service.py](file:///home/dipes/projects/lecturescribe/backend/assignment_studio_service.py).
- Reuse `handleRetryAiMessage()` and `persistNotebookState()` in [LectureScribeNotebook.jsx](file:///home/dipes/projects/lecturescribe/frontend/src/components/course/LectureScribeNotebook.jsx).

## 3. API & Persistence Contracts
- `ColabNotebookChatRequest` & `ColabNotebookAgentRequest` ([main.py](file:///home/dipes/projects/lecturescribe/backend/main.py)):
  - Add optional `replace_history: bool = Field(default=False)` (backward-compatible).
- `colab_notebook_chat` JSON response & `stream_notebook_agent_run` SSE `done` frame:
  - Add `user_message_id: str` and `assistant_message_id: str` (additive fields).
- `append_studio_chat_message(session_id, message_obj, fallback_history=None, replace_existing=False)`:
  - Ensures `message_obj["message_id"]` is populated.
  - When `replace_existing=True`, replaces stored `chat_history` with `fallback_history + [message_obj]` so retrying an earlier turn rewinds DB history cleanly even if the user reloads mid-response.

## 4. Edge Cases
- Legacy messages in DB without `message_id` render a deterministic `#1`, `#2`, ... pill that is still clickable to copy.
- Retry is disabled while `aiSending` is true to prevent concurrent race conditions.
- Clipboard failures are caught gracefully without crashing UI state.

## 5. Verification
- Backend: `py_compile` + `pytest` verifying `message_id` persistence, `replace_history=True` DB rewind, and `user_message_id`/`assistant_message_id` response fields.
- Frontend: `vitest` verifying user message ID pill, Copy, and Retry on an earlier user message (with `replace_history: true` and rewound history).
