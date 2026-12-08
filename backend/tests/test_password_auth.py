"""Unit tests for stdlib scrypt password auth, account linking, and FastAPI auth endpoints."""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import backend.database as db_mod
import backend.main as main_mod
import backend.password_auth as pa


def test_scrypt_hash_and_verify_roundtrip():
    hashed = pa.hash_password("MyCollegePass123!")
    assert hashed.startswith("scrypt$16384$8$1$")
    assert pa.verify_password("MyCollegePass123!", hashed) is True
    assert pa.verify_password("wrong-password", hashed) is False
    assert pa.verify_password("", hashed) is False
    assert pa.verify_password("MyCollegePass123!", "invalid$format") is False


def test_validators_reject_invalid_inputs():
    assert pa.validate_username("ab")[1] != ""
    assert pa.validate_username("bad user!")[1] != ""
    assert pa.validate_username("dipesh_01") == ("dipesh_01", "")

    assert pa.validate_email("not-an-email")[1] != ""
    assert pa.validate_email("Dipesh@Example.COM") == ("dipesh@example.com", "")

    assert pa.validate_password("short") != ""
    assert pa.validate_password("validpass123") == ""


def test_register_login_and_duplicate_checks(monkeypatch):
    monkeypatch.setattr(db_mod, "HAS_PSYCOPG2", False)
    main_mod.db_manager._users_memory_cache.clear()

    reg = main_mod.register_password_user_endpoint(
        main_mod.PasswordRegisterRequest(
            username="dipesh",
            email="dipesh@college.edu",
            password="SecurePassword123",
            name="Dipesh Singh",
        )
    )
    assert reg["status"] == "success"
    assert reg["user"]["email"] == "dipesh@college.edu"
    assert reg["user"]["username"] == "dipesh"
    assert reg["user"]["auth_provider"] == "password"

    # Login by username
    login_u = main_mod.login_password_user_endpoint(
        main_mod.PasswordLoginRequest(identifier="dipesh", password="SecurePassword123")
    )
    assert login_u["user"]["email"] == "dipesh@college.edu"

    # Login by email (case-insensitive)
    login_e = main_mod.login_password_user_endpoint(
        main_mod.PasswordLoginRequest(identifier="DIPESH@COLLEGE.EDU", password="SecurePassword123")
    )
    assert login_e["user"]["username"] == "dipesh"

    # Wrong password -> 401
    with pytest.raises(HTTPException) as exc_wrong:
        main_mod.login_password_user_endpoint(
            main_mod.PasswordLoginRequest(identifier="dipesh", password="WrongPassword!")
        )
    assert exc_wrong.value.status_code == 401

    # Duplicate email -> 409
    with pytest.raises(HTTPException) as exc_dup_email:
        main_mod.register_password_user_endpoint(
            main_mod.PasswordRegisterRequest(
                username="dipesh2",
                email="dipesh@college.edu",
                password="AnotherPassword123",
            )
        )
    assert exc_dup_email.value.status_code == 409

    # Duplicate username -> 409
    with pytest.raises(HTTPException) as exc_dup_user:
        main_mod.register_password_user_endpoint(
            main_mod.PasswordRegisterRequest(
                username="DIPESH",
                email="other@college.edu",
                password="AnotherPassword123",
            )
        )
    assert exc_dup_user.value.status_code == 409


def test_google_account_takeover_blocked_and_authenticated_set_password(monkeypatch):
    from fastapi.testclient import TestClient
    import backend.auth_dependencies as auth_deps

    monkeypatch.setattr(db_mod, "HAS_PSYCOPG2", False)
    main_mod.db_manager._users_memory_cache.clear()

    # Seed an existing Google OAuth tutor (no password_hash yet)
    main_mod.db_manager._users_memory_cache["scholar@gmail.com"] = {
        "email": "scholar@gmail.com",
        "name": "Ada Lovelace",
        "picture_url": "https://example.com/ada.png",
        "system_role": "tutor",
        "active_view_role": None,
    }

    client = TestClient(main_mod.app)

    # P0 #2: Unauthenticated /api/auth/register MUST NOT hijack an existing Google-only account
    hijack_resp = client.post(
        "/api/auth/register",
        json={
            "username": "ada",
            "email": "scholar@gmail.com",
            "password": "AttackerPassword123",
        },
    )
    assert hijack_resp.status_code == 409

    # P0 #3: Unauthenticated /api/auth/set-password MUST return 401
    unauth_set = client.post(
        "/api/auth/set-password",
        json={"username": "ada", "new_password": "AttackerPassword123"},
    )
    assert unauth_set.status_code == 401

    # P1 #4: Supplying extra/privileged fields (e.g. email or system_role) MUST return 422
    token = auth_deps.create_session_token("scholar@gmail.com")
    extra_field_resp = client.post(
        "/api/auth/set-password",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "email": "other@college.edu",
            "new_password": "InitialPassword123",
        },
    )
    assert extra_field_resp.status_code == 422

    # Authenticated Google user sets initial password -> preserves tutor role & picture
    linked = client.post(
        "/api/auth/set-password",
        headers={"Authorization": f"Bearer {token}"},
        json={"username": "ada", "new_password": "InitialPassword123"},
    )
    assert linked.status_code == 200
    linked_data = linked.json()
    assert linked_data["effective_role"] == "tutor"
    assert linked_data["user"]["picture"] == "https://example.com/ada.png"

    # Changing an existing password requires current_password
    bad_cur = client.post(
        "/api/auth/set-password",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "current_password": "WrongOldPassword",
            "new_password": "NewPassword456",
        },
    )
    assert bad_cur.status_code == 401

    updated = client.post(
        "/api/auth/set-password",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "current_password": "InitialPassword123",
            "new_password": "NewPassword456",
        },
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "success"

    # New password works
    logged_in = main_mod.login_password_user_endpoint(
        main_mod.PasswordLoginRequest(identifier="ada", password="NewPassword456")
    )
    assert logged_in["user"]["email"] == "scholar@gmail.com"


def test_auth_session_token_requires_verified_identity(monkeypatch):
    from fastapi.testclient import TestClient
    import backend.auth_dependencies as auth_deps

    monkeypatch.setattr(db_mod, "HAS_PSYCOPG2", False)
    main_mod.db_manager._users_memory_cache.clear()
    client = TestClient(main_mod.app)

    # P0 #1: Unverified email alone MUST NOT mint a session_token
    unverified = client.post(
        "/api/auth/session",
        json={"email": "prof@college.edu", "name": "Spoofed Prof"},
    )
    assert unverified.status_code == 200
    assert "session_token" not in unverified.json()

    # Invalid Google access token MUST return 401
    monkeypatch.setattr(auth_deps, "verify_google_access_token", lambda _tok: None)
    bad_google = client.post(
        "/api/auth/session",
        json={"email": "prof@college.edu", "google_access_token": "forged-token"},
    )
    assert bad_google.status_code == 401

    # Verified Google access token derives email strictly from Google, ignoring spoofed req.email
    monkeypatch.setattr(
        auth_deps,
        "verify_google_access_token",
        lambda _tok: {
            "email": "real.student@college.edu",
            "name": "Real Student",
            "picture_url": "https://example.com/pic.png",
        },
    )
    good_google = client.post(
        "/api/auth/session",
        json={"email": "prof@college.edu", "google_access_token": "valid-google-token"},
    )
    assert good_google.status_code == 200
    payload = good_google.json()
    assert payload["email"] == "real.student@college.edu"
    assert auth_deps.verify_session_token(payload["session_token"]) == "real.student@college.edu"


def test_signing_secret_never_reuses_database_url(monkeypatch):
    import backend.auth_dependencies as auth_deps

    monkeypatch.delenv("LECTURESCRIBE_SESSION_SECRET", raising=False)
    monkeypatch.delenv("SESSION_SECRET", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgres://user:supersecret@host/db")
    secret = auth_deps._get_signing_secret()
    assert b"supersecret" not in secret
    assert b"lecturescribe-local-dev-session-secret" not in secret
