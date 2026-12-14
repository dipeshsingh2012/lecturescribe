---
trigger: glob
globs: "**/*.py"
description: "Idiomatic Python 3.12+ conventions, typing, naming, error handling, and docstrings"
---

# Python Style, Typing & Idioms (Python 3.12+)

## Typing & Structured Data
- **Strict typing:** Annotate all function parameters, return types, and class attributes. Avoid `Any` unless interfacing with untyped external libraries (and narrow it immediately).
- **Modern syntax:** Use built-in generics (`list[str]`, `dict[str, int]`), union operators (`X | None`), `collections.abc` (`Sequence`, `Mapping`, `Iterable`), `type` aliases (`type CourseId = UUID`), and `pathlib.Path` instead of `os.path`.
- **Structured boundaries:** Use `@dataclass(frozen=True, slots=True)` or Pydantic v2 models instead of passing untyped nested dictionaries across module boundaries.

## Naming Conventions (PEP 8 + Clarity)
- **Modules & packages:** Short, lowercase `snake_case` (`enrollment_service.py`, not `EnrollmentService.py` or `utils.py`). Avoid vague catch-all names like `helpers.py`, `misc.py`, or `manager.py`.
- **Classes & Exceptions:** `PascalCase`. Suffix custom exceptions with `Error` (`EnrollmentClosedError`, not `EnrollmentClosedException`).
- **Functions & variables:** Descriptive `snake_case` verbs for functions (`enroll_student`, `calculate_final_grade`) and nouns for variables (`student_count`, `time_limit_seconds`—include units when ambiguous).
- **Booleans:** Prefix predicates with `is_`, `has_`, `can_`, or `should_` (`is_published`, `has_completed_prerequisite`).
- **Constants & TypeVars:** `UPPER_SNAKE_CASE` for module constants (`MAX_QUIZ_ATTEMPTS = 3`); concise `PascalCase` for generics (`class Repository[T]:`).
- **Private members:** Prefix internal helpers and attributes with a single leading underscore (`_compute_weighted_score`).

## Idiomatic Python
- **Pythonic constructs:** Prefer comprehensions, generator expressions, `enumerate()`, `zip(..., strict=True)`, `itertools`, and structural pattern matching (`match`/`case`) over manual index loops and flag variables.
- **Guard clauses:** Return early on invalid inputs or edge cases to keep the happy path at low indentation.
- **Standard library first:** Prefer `pathlib`, `dataclasses`, `functools`, `itertools`, `contextlib`, `html.parser`, and `hashlib.scrypt` over extra dependencies or custom boilerplate.

## Errors, Resource Safety & Logging
- **Explicit errors:** Raise specific, descriptive exceptions. Never use bare `except:` or swallow `Exception` silently.
- **Resource safety:** Always manage files, locks, and network/DB clients with `with` or `async with`. Never call blocking I/O inside `async def` functions.
- **Logging:** Use `logger = logging.getLogger(__name__)` with structured context; never leave `print()` statements in application code.

## Documentation
- **Explain *why*, not *what*:** Write concise Google-style docstrings on all public modules, classes, and functions covering purpose, `Args`, `Returns`, and `Raises`. Do not restate the function signature in prose.
- **Self-documenting code:** Rely on clear variable names and type hints rather than noisy line-by-line comments; reserve inline comments for non-obvious invariants, workarounds, or edge cases.
