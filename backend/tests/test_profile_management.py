"""
Security, RBAC, IDOR, and functional tests for Student & Teacher Profile Management.
Covers: happy path, edge/boundary cases, and negative security cases (401/403/409/422).
"""
from __future__ import annotations

from fastapi.testclient import TestClient

import backend.auth_dependencies as auth_deps
import backend.database as db_mod
import backend.main as main_mod
import backend.profile_service as profile_svc

client = TestClient(main_mod.app)


def _seed_users(monkeypatch):
    monkeypatch.setattr(db_mod, "HAS_PSYCOPG2", False)
    main_mod.db_manager._users_memory_cache.clear()
    main_mod.db_manager._users_memory_cache["alice@college.edu"] = {
        "email": "alice@college.edu",
        "username": "alice",
        "name": "Alice Student",
        "picture_url": None,
        "system_role": "student",
        "active_view_role": None,
        "password_hash": "scrypt$16384$8$1$deadbeef$cafebabe",
        "bio": "",
        "institution": "IIIT Dharwad",
        "department": "CSE",
        "timezone": "Asia/Kolkata",
        "social_links": {},
        "student_profile": {},
        "teacher_profile": {},
    }
    main_mod.db_manager._users_memory_cache["prof@college.edu"] = {
        "email": "prof@college.edu",
        "username": "prof_ada",
        "name": "Prof. Ada",
        "picture_url": None,
        "system_role": "tutor",
        "active_view_role": None,
        "password_hash": "scrypt$16384$8$1$deadbeef$cafebabe",
        "bio": "",
        "institution": "IIIT Dharwad",
        "department": "AI",
        "timezone": "Asia/Kolkata",
        "social_links": {},
        "student_profile": {},
        "teacher_profile": {},
    }
    main_mod.db_manager._users_memory_cache["bob@college.edu"] = {
        "email": "bob@college.edu",
        "username": "bob",
        "name": "Bob Student",
        "picture_url": None,
        "system_role": "student",
        "active_view_role": None,
        "password_hash": None,
        "bio": "",
        "institution": "",
        "department": "",
        "timezone": "UTC",
        "social_links": {},
        "student_profile": {},
        "teacher_profile": {},
    }


def test_unauthenticated_and_invalid_tokens_return_401(monkeypatch):
    _seed_users(monkeypatch)
    assert client.get("/api/profile/me").status_code == 401
    assert client.get("/api/profile/me", headers={"Authorization": "Bearer invalid.token.here"}).status_code == 401
    expired = auth_deps.create_session_token("alice@college.edu", ttl_seconds=-10)
    assert client.get("/api/profile/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401


def test_student_profile_happy_path_and_cache_invalidation(monkeypatch):
    _seed_users(monkeypatch)
    invalidated = []
    monkeypatch.setattr(profile_svc.redis_cache, "invalidate_user", lambda email: invalidated.append(email) or 1)

    token = auth_deps.create_session_token("alice@college.edu")
    headers = {"Authorization": f"Bearer {token}"}

    get_res = client.get("/api/profile/me", headers=headers)
    assert get_res.status_code == 200
    profile = get_res.json()["profile"]
    assert profile["email"] == "alice@college.edu"
    assert "password_hash" not in profile

    patch_res = client.patch(
        "/api/profile/me/student",
        headers=headers,
        json={
            "name": "Alice M.Tech",
            "bio": "Studying AI in Healthcare",
            "student_id": "2026AI01",
            "program": "M.Tech AI",
            "semester": "Sem 2",
            "graduation_year": 2027,
            "learning_goals": ["Clinical AI", "PyTorch", "Clinical AI"],
            "social_links": {"github": "https://github.com/alice"},
        },
    )
    assert patch_res.status_code == 200
    updated = patch_res.json()["profile"]
    assert updated["name"] == "Alice M.Tech"
    assert updated["student_profile"]["student_id"] == "2026AI01"
    assert updated["student_profile"]["learning_goals"] == ["Clinical AI", "PyTorch"]
    assert updated["social_links"]["github"] == "https://github.com/alice"
    assert "alice@college.edu" in invalidated


def test_teacher_profile_happy_path_and_student_403_rbac(monkeypatch):
    _seed_users(monkeypatch)
    student_headers = {"Authorization": f"Bearer {auth_deps.create_session_token('alice@college.edu')}"}
    teacher_headers = {"Authorization": f"Bearer {auth_deps.create_session_token('prof@college.edu')}"}

    # Negative RBAC: student cannot update teacher profile -> 403
    forbidden_res = client.patch(
        "/api/profile/me/teacher",
        headers=student_headers,
        json={"faculty_title": "Professor"},
    )
    assert forbidden_res.status_code == 403

    # Verified teacher succeeds -> 200
    ok_res = client.patch(
        "/api/profile/me/teacher",
        headers=teacher_headers,
        json={
            "faculty_title": "Associate Professor",
            "office_hours": "Tue/Thu 3-5 PM",
            "office_location": "Room 304",
            "research_interests": ["Clinical NLP", "Medical Imaging"],
            "specializations": ["Deep Learning"],
        },
    )
    assert ok_res.status_code == 200
    tp = ok_res.json()["profile"]["teacher_profile"]
    assert tp["faculty_title"] == "Associate Professor"
    assert tp["office_hours"] == "Tue/Thu 3-5 PM"


def test_idor_prevention_and_mass_assignment_422(monkeypatch):
    _seed_users(monkeypatch)
    alice_headers = {"Authorization": f"Bearer {auth_deps.create_session_token('alice@college.edu')}"}
    prof_headers = {"Authorization": f"Bearer {auth_deps.create_session_token('prof@college.edu')}"}

    # IDOR: student Alice cannot read Bob's profile -> 403
    idor_res = client.get("/api/profile/user/bob@college.edu", headers=alice_headers)
    assert idor_res.status_code == 403

    # Verified teacher CAN read Bob's profile -> 200
    teacher_read = client.get("/api/profile/user/bob@college.edu", headers=prof_headers)
    assert teacher_read.status_code == 200
    assert teacher_read.json()["profile"]["email"] == "bob@college.edu"

    # Mass-assignment prevention: extra/privileged fields rejected with 422
    for forbidden_payload in [
        {"role": "tutor"},
        {"system_role": "tutor"},
        {"is_admin": True},
        {"password_hash": "hacked"},
        {"email": "admin@college.edu"},
    ]:
        res = client.patch("/api/profile/me/student", headers=alice_headers, json=forbidden_payload)
        assert res.status_code == 422, f"Expected 422 for {forbidden_payload}, got {res.status_code}"

    # Invalid URL rejected with 422
    bad_url = client.patch(
        "/api/profile/me/student",
        headers=alice_headers,
        json={"social_links": {"website": "javascript:alert(1)"}},
    )
    assert bad_url.status_code == 422

    # Duplicate username rejected with 409
    dup_user = client.patch(
        "/api/profile/me/student",
        headers=alice_headers,
        json={"username": "bob"},
    )
    assert dup_user.status_code == 409
