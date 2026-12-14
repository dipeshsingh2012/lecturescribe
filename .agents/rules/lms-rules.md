---
trigger: model_decision
description: "Apply when working on courses, modules, lessons, enrollments, quizzes, grading, progress tracking, certificates, or student/instructor permissions"
---

# LMS Domain Rules

## Access Control & Data Exposure
- **Tenant & role isolation:** Enforce organization/course boundaries and role checks (`student`, `teacher`/`tutor`, `admin`) at the service/repository layer—never rely solely on UI hiding.
- **Protect unpublished & sensitive content:** Never serialize draft modules, unpublished lessons, or quiz answer keys / grading rubrics into student-facing response schemas. Use separate DTOs/Pydantic models for `StudentQuestionView` vs. `InstructorQuestionView`.
- **Enrollment gating:** Verify active enrollment (and prerequisite completion, if enabled) before serving lesson content, downloadable assets, or assessment endpoints.

## Assessments, Grading & Progress Integrity
- **Server-authoritative time & scoring:** Always compute quiz start/expiry windows, late-submission penalties, and scores on the server using timezone-aware UTC timestamps (`datetime.now(datetime.UTC)`). Never trust client-submitted durations or calculated grades.
- **Idempotent submissions & progress:** Design lesson-completion pings, video heartbeats, and quiz submissions to be idempotent so retries or duplicate requests do not double-award points or corrupt progress percentages.
- **Exact numeric types for grades:** Use `decimal.Decimal` (or integer basis points) for weighted grades, GPA calculations, and passing thresholds—avoid binary `float` rounding bugs at pass/fail boundaries.
- **Preserve grading auditability:** Record instructor grade overrides, regrades, and certificate issuances as immutable audit events (`actor_id`, `enrollment_id`, `old_score`, `new_score`, `reason`, `timestamp_utc`).

## Course Hierarchy & Performance
- **Prevent N+1 queries on course trees:** Eager-load or batch-fetch course -> module -> lesson hierarchies and student progress maps rather than querying per lesson inside loops.
- **Safe content & media handling:** Sanitize user-generated rich text (discussions, assignment submissions) before storage/rendering, and serve private course media via short-lived signed URLs rather than public static paths.