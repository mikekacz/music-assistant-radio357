"""
Offline tests for the Radio 357 probe client (`scripts/r357.py`).

They cover only local logic: parsing, token expiry, redaction and private file
writes. Network calls are deliberately not tested here — the live phase in
`docs/exploration-plan.md` exercises those against the real account.
"""

from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import r357


def make_token(claims: dict[str, object]) -> str:
    """Build an unsigned JWT-shaped token with the given claims."""
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"{header}.{payload}.signature"


def test_credentials_file_parses_comments_blanks_and_equals() -> None:
    """A comment, a blank line and a value containing `=` all parse."""
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "credentials"
        path.write_text(
            "# comment\n\nR357_EMAIL=me@example.com\nR357_PASSWORD=a=b=c\n",
            encoding="utf-8",
        )
        values = r357.read_credentials_file(path)
    assert values["R357_EMAIL"] == "me@example.com"
    assert values["R357_PASSWORD"] == "a=b=c"


def test_environment_wins_over_the_file() -> None:
    """Exported variables take precedence, so a one-off run needs no file."""
    old = {key: os.environ.get(key) for key in ("R357_EMAIL", "R357_PASSWORD")}
    os.environ["R357_EMAIL"] = "env@example.com"
    os.environ["R357_PASSWORD"] = "env-secret"
    try:
        email, password = r357.load_credentials(Path("/does/not/exist"))
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    assert email == "env@example.com"
    assert password == "env-secret"


def test_missing_credentials_file_is_reported() -> None:
    """No file and no environment is a clear error, not an empty login."""
    old = {key: os.environ.pop(key, None) for key in ("R357_EMAIL", "R357_PASSWORD")}
    try:
        with pytest.raises(r357.ProbeError):
            r357.load_credentials(Path("/does/not/exist"))
    finally:
        for key, value in old.items():
            if value is not None:
                os.environ[key] = value


def test_expiry_is_read_from_claims() -> None:
    """The lifetime comes from the payload, without verifying the signature."""
    token = make_token({"exp": 1_900_000_000, "sub": "user-1"})
    assert r357.token_expiry(token) == 1_900_000_000
    assert r357.jwt_payload(token)["sub"] == "user-1"


def test_garbage_token_has_no_expiry() -> None:
    """A malformed token reads as expired rather than raising."""
    assert r357.token_expiry("not-a-jwt") == 0
    assert r357.jwt_payload("") == {}


def test_session_from_tokens_copies_expiry() -> None:
    """The session carries the access expiry and keeps the refresh token."""
    token = make_token({"exp": 1_900_000_000})
    session = r357.session_from_tokens(token, "refresh")
    assert session.access_expires_at == 1_900_000_000
    assert session.refresh_token == "refresh"


def test_masks_email() -> None:
    """Output shows two characters of the local part and nothing more."""
    assert r357.mask_email("someone@example.com") == "so***@example.com"
    assert r357.mask_email("no-domain") == "***"


def test_hides_sensitive_keys() -> None:
    """Tokens and patron hashes are masked at any depth, other fields survive."""
    value = {
        "email": "someone@example.com",
        "accessToken": "secret",
        "nested": {"patronIdHash": "abcdef0123456789"},
        "state": "patron",
    }
    cleaned = r357.redact(value)
    assert cleaned["email"] == "so***@example.com"
    assert cleaned["accessToken"] == "***"
    assert cleaned["nested"]["patronIdHash"] == "***"
    assert cleaned["state"] == "patron"


def test_explicit_state_wins() -> None:
    """An explicit `state` field is believed over the inference."""
    assert r357.infer_state({"state": "anonymous"}) == "anonymous"


def test_active_patron() -> None:
    """A future subscription end date means an active patron."""
    data = {"patronIdHash": "hash", "subscriptionEndDate": "2999-01-01T00:00:00Z"}
    assert r357.infer_state(data) == "patron"


def test_lapsed_patron() -> None:
    """A past subscription end date means a lapsed patron."""
    data = {"patronIdHash": "hash", "subscriptionEndDate": "2000-01-01T00:00:00Z"}
    assert r357.infer_state(data) == "lapsed patron"


def test_plain_user() -> None:
    """No patron hash is a registered user."""
    assert r357.infer_state({"id": 1}) == "user"


def test_bad_date_is_handled() -> None:
    """An unparsable end date still reads as a patron, without an expiry."""
    data = {"patronIdHash": "hash", "subscriptionEndDate": "not-a-date"}
    assert r357.infer_state(data) == "patron (no end date)"


def test_session_round_trips_and_is_private() -> None:
    """The session survives a write and read, and is readable only by its owner."""
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "state" / "session.json"
        session = r357.Session(
            access_token="access",
            refresh_token="refresh",
            access_expires_at=123,
            saved_at=456,
        )
        r357.save_session(path, session)
        loaded = r357.load_session(path)
        mode = path.stat().st_mode & 0o777
    assert loaded == session
    assert mode == 0o600


def test_missing_session_is_reported() -> None:
    """A missing session file asks for a login instead of failing obscurely."""
    with pytest.raises(r357.ProbeError):
        r357.load_session(Path("/does/not/exist/session.json"))


def test_likes_parses_ids() -> None:
    """`/likes` answers a bare array of id strings."""
    body = json.dumps(["44", "892", "4872"]).encode()
    assert r357.parse_liked_ids(200, body) == ["44", "892", "4872"]


def test_likes_skips_null_and_empty() -> None:
    """Nulls and empty strings are dropped, not passed on as ids."""
    body = json.dumps(["44", None, ""]).encode()
    assert r357.parse_liked_ids(200, body) == ["44"]


def test_likes_rejects_error_status() -> None:
    """An error status surfaces the API's own message."""
    body = json.dumps({"errors": [{"code": 1000, "message": "nope"}]}).encode()
    with pytest.raises(r357.ProbeError):
        r357.parse_liked_ids(401, body)


def test_likes_rejects_wrong_shape() -> None:
    """A JSON object where the array belongs is an error, not an empty list."""
    with pytest.raises(r357.ProbeError):
        r357.parse_liked_ids(200, b'{"nope": true}')


def test_options_after_subcommand() -> None:
    """Global options may follow the subcommand, as in `catalog --json`."""
    parser = r357.build_parser()
    args = parser.parse_args(["catalog", "--access", "patron", "--json"])
    assert args.access == "patron"
    assert args.json
    assert args.session == str(r357.DEFAULT_SESSION)


def test_json_before_subcommand() -> None:
    """Global options may also precede the subcommand."""
    parser = r357.build_parser()
    args = parser.parse_args(["--json", "account"])
    assert args.json
