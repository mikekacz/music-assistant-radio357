#!/usr/bin/env python3
"""
Probe your own Radio 357 account and the content it can open.

The tool is intentionally dependency-free and read-only: it logs in, keeps the
refresh token in a private state file, and asks the public/authenticated APIs
which resources the account can reach. It never stores the password.

    r357.py login          # read credentials, save tokens, print account state
    r357.py account        # refresh if needed, GET /account
    r357.py catalog        # list episodes and their access tier
    r357.py likes          # list liked programmes with episode counts
    r357.py probe          # status of the known endpoints
    r357.py url <episode>  # resolve (and optionally download) gated audio
    r357.py cookie-jar F   # write a Netscape jar for curl/yt-dlp
    r357.py seed ...       # import browser tokens instead of logging in
    r357.py logout         # delete the local session
"""

from __future__ import annotations

import argparse
import base64
import datetime
import email.utils
import json
import os
import stat
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

AUTH_BASE = "https://auth.r357.eu/api"
GATEWAY_BASE = "https://gateway.r357.eu/api"
STATIC_BASE = "https://static.radio357.pl/api"
USER_AGENT = "r357-subscriber-probe/0.1 (personal account exploration)"

DEFAULT_CREDENTIALS = Path.home() / ".config" / "radio357" / "credentials"
DEFAULT_SESSION = Path.home() / ".local" / "state" / "radio357" / "session.json"

DEFAULT_PODCAST_ID = "636354"  # first patron-only episode on page 1 of the catalogue

CATALOGUE_URL = f"{STATIC_BASE}/content/v1/podcasts/"


class ProbeError(RuntimeError):
    """A request failed in a way the operator has to act on."""


@dataclass
class Session:
    """The tokens needed to talk to the API after the first login."""

    access_token: str
    refresh_token: str
    access_expires_at: int
    saved_at: int


# --------------------------------------------------------------------------- #
# credentials and session
# --------------------------------------------------------------------------- #


def read_credentials_file(path: Path) -> dict[str, str]:
    """Parse a KEY=VALUE file, ignoring comments and blank lines."""
    values: dict[str, str] = {}
    text = path.read_text(encoding="utf-8")
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip()
    return values


def load_credentials(path: Path) -> tuple[str, str]:
    """Return (email, password) from the environment or the credentials file."""
    env_email = os.environ.get("R357_EMAIL", "").strip()
    env_password = os.environ.get("R357_PASSWORD", "")
    if env_email and env_password:
        return env_email, env_password

    if not path.exists():
        raise ProbeError(
            f"no credentials: set R357_EMAIL/R357_PASSWORD or create {path} "
            "(see credentials.example)"
        )
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode & 0o077:
        print(f"warning: {path} is mode {mode:o}; it should be 600", file=sys.stderr)

    values = read_credentials_file(path)
    account = values.get("R357_EMAIL", "").strip()
    password = values.get("R357_PASSWORD", "")
    if not account or not password:
        raise ProbeError(f"{path} must define R357_EMAIL and R357_PASSWORD")
    return account, password


def jwt_payload(token: str) -> dict[str, Any]:
    """Decode a JWT payload without verifying the signature."""
    parts = token.split(".")
    if len(parts) < 2:
        return {}
    payload = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        decoded = base64.urlsafe_b64decode(payload.encode("ascii"))
        value = json.loads(decoded)
    # fmt: skip - the formatter would emit `except ValueError, TypeError` (docs/development.md)
    except (ValueError, TypeError):  # fmt: skip
        return {}
    return value if isinstance(value, dict) else {}


def token_expiry(token: str) -> int:
    """Return the JWT `exp` claim as epoch seconds, or 0 when unknown."""
    exp = jwt_payload(token).get("exp")
    return int(exp) if isinstance(exp, (int, float)) else 0


def write_private(path: Path, data: str) -> None:
    """Write a file with mode 600, replacing it atomically."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_suffix(path.suffix + ".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(data)
    temporary.replace(path)


def save_session(path: Path, session: Session) -> None:
    """Persist the tokens, nothing else."""
    write_private(path, json.dumps(asdict(session), indent=2) + "\n")


def load_session(path: Path) -> Session:
    """Load a session or explain how to create one."""
    if not path.exists():
        raise ProbeError(f"no session at {path}; run `r357.py login` first")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return Session(
            access_token=str(data["access_token"]),
            refresh_token=str(data["refresh_token"]),
            access_expires_at=int(data.get("access_expires_at", 0)),
            saved_at=int(data.get("saved_at", 0)),
        )
    except (KeyError, ValueError, TypeError) as error:
        raise ProbeError(f"{path} is not a session file: {error}") from error


def session_from_tokens(access_token: str, refresh_token: str) -> Session:
    """Build a session from tokens obtained elsewhere (e.g. a browser)."""
    return Session(
        access_token=access_token,
        refresh_token=refresh_token,
        access_expires_at=token_expiry(access_token),
        saved_at=int(time.time()),
    )


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #


def request(
    method: str,
    url: str,
    *,
    token: str | None = None,
    payload: dict[str, Any] | None = None,
    timeout: float = 30.0,
) -> tuple[int, dict[str, str], bytes]:
    """Perform a request and return (status, headers, body) for HTTP errors too."""
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json, text/plain"}
    body: bytes | None = None
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"

    # every URL this module opens is its own https endpoint, never user input
    request_object = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request_object, timeout=timeout) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers or {}), error.read()
    except urllib.error.URLError as error:
        raise ProbeError(f"{method} {url} failed: {error.reason}") from error


def decode_json(body: bytes) -> Any:
    """Return parsed JSON, or None when the body is not JSON."""
    try:
        return json.loads(body)
    # fmt: skip - the formatter would emit a Python 2 except clause (docs/development.md)
    except (ValueError, UnicodeDecodeError):  # fmt: skip
        return None


def error_message(body: bytes) -> str:
    """Render the API's error shape compactly."""
    parsed = decode_json(body)
    if isinstance(parsed, dict):
        errors = parsed.get("errors")
        if isinstance(errors, list) and errors:
            first = errors[0]
            if isinstance(first, dict):
                return f"code {first.get('code')}: {first.get('message')}"
        if parsed.get("errorMessage"):
            return str(parsed["errorMessage"])
    preview = body[:160].decode("utf-8", "replace").replace("\n", " ")
    return preview or "(empty body)"


# --------------------------------------------------------------------------- #
# authentication
# --------------------------------------------------------------------------- #


def login(email: str, password: str) -> Session:
    """Exchange the password for a token pair."""
    status, _, body = request(
        "POST",
        f"{AUTH_BASE}/auth/login",
        payload={"email": email, "password": password},
    )
    data = decode_json(body)
    if status != 200 or not isinstance(data, dict):
        raise ProbeError(f"login failed: HTTP {status}, {error_message(body)}")
    access = data.get("accessToken")
    refresh = data.get("refreshToken")
    if not access or not refresh:
        raise ProbeError("login succeeded but the response had no tokens")
    return session_from_tokens(str(access), str(refresh))


def refresh_tokens(session: Session) -> Session:
    """Rotate the token pair using the refresh token."""
    status, _, body = request(
        "POST",
        f"{AUTH_BASE}/auth/refresh",
        payload={"refreshToken": session.refresh_token},
    )
    data = decode_json(body)
    if status != 200 or not isinstance(data, dict):
        raise ProbeError(f"refresh failed: HTTP {status}, {error_message(body)}")
    access = data.get("accessToken")
    refresh = data.get("refreshToken")
    if not access or not refresh:
        raise ProbeError("refresh succeeded but the response had no tokens")
    return session_from_tokens(str(access), str(refresh))


def valid_access_token(session: Session, path: Path, *, force_refresh: bool = False) -> str:
    """Return a usable access token, refreshing and saving it when needed."""
    expires = session.access_expires_at or token_expiry(session.access_token)
    needs_refresh = force_refresh or not expires or expires - 60 <= int(time.time())
    if needs_refresh:
        session = refresh_tokens(session)
        save_session(path, session)
    return session.access_token


def authenticated_get(url: str, session: Session, path: Path) -> tuple[int, dict[str, str], bytes]:
    """GET with a token, refreshing once on 401."""
    status, headers, body = request("GET", url, token=session.access_token)
    if status == 401:
        session = refresh_tokens(session)
        save_session(path, session)
        status, headers, body = request("GET", url, token=session.access_token)
    return status, headers, body


# --------------------------------------------------------------------------- #
# commands
# --------------------------------------------------------------------------- #


def mask_email(value: str) -> str:
    """Keep the domain, hide the local part."""
    local, _, domain = value.partition("@")
    if not domain:
        return "***"
    visible = local[:2] if len(local) > 2 else local[:1]
    return f"{visible}***@{domain}"


def parse_iso(value: object) -> datetime.datetime | None:
    """Parse an ISO 8601 timestamp such as 2027-05-07T12:16:42Z."""
    if not isinstance(value, str):
        return None
    try:
        return datetime.datetime.fromisoformat(value)
    except ValueError:
        return None


def infer_state(data: dict[str, Any]) -> str:
    """
    Derive anonymous/user/patron from the profile fields.

    /account has no `state` field (the site infers it too): a non-empty
    patronIdHash with a subscription end date in the future means patron.
    """
    explicit = data.get("state") or data.get("patronState")
    if explicit:
        return str(explicit)
    if data.get("patronIdHash"):
        end = parse_iso(data.get("subscriptionEndDate"))
        if end is None:
            return "patron (no end date)"
        if end > datetime.datetime.now(datetime.UTC):
            return "patron"
        return "lapsed patron"
    return "user"


SENSITIVE_KEYS = ("token", "password", "secret", "hash", "email")


def redact(value: Any, key: str = "") -> Any:
    """Recursively hide values that look secret or personal."""
    lowered = key.lower()
    if any(marker in lowered for marker in SENSITIVE_KEYS) and isinstance(value, str):
        return mask_email(value) if "email" in lowered else "***"
    if isinstance(value, dict):
        return {item_key: redact(item_value, item_key) for item_key, item_value in value.items()}
    if isinstance(value, list):
        return [redact(item) for item in value]
    return value


def command_login(args: argparse.Namespace) -> int:
    """Log in, persist the session and show the account."""
    email, password = load_credentials(Path(args.credentials))
    session = login(email, password)
    save_session(Path(args.session), session)
    print(f"logged in as {mask_email(email)}")
    return print_account(args, session)


def print_account(args: argparse.Namespace, session: Session) -> int:
    """Fetch and show /account."""
    status, _, body = authenticated_get(f"{AUTH_BASE}/account", session, Path(args.session))
    data = decode_json(body)
    if status != 200 or not isinstance(data, dict):
        print(f"account: HTTP {status}, {error_message(body)}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(redact(data), indent=2, ensure_ascii=False))
        return 0
    print(f"state: {infer_state(data)}")
    for key in sorted(data):
        value = redact(data[key], key)
        if isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False)
        print(f"{key}: {value}")
    return 0


def command_account(args: argparse.Namespace) -> int:
    """Refresh if needed, then show the account."""
    session = load_session(Path(args.session))
    session.access_token = valid_access_token(session, Path(args.session))
    return print_account(args, session)


def command_refresh(args: argparse.Namespace) -> int:
    """Force a token rotation and report the new lifetime."""
    session = load_session(Path(args.session))
    session = refresh_tokens(session)
    save_session(Path(args.session), session)
    remaining = session.access_expires_at - int(time.time())
    print(f"refreshed; access token valid for {remaining // 60} min")
    return 0


def command_catalog(args: argparse.Namespace) -> int:
    """List catalogue pages and their access tiers."""
    wanted = args.access
    shown = 0
    counts: dict[str, int] = {}
    for page in range(args.pages):
        query = urllib.parse.urlencode({"page": page + 1 if page else 1})
        status, _, body = request("GET", f"{CATALOGUE_URL}?{query}")
        data = decode_json(body)
        if status != 200 or not isinstance(data, dict):
            print(
                f"catalogue page {page + 1}: HTTP {status}, {error_message(body)}",
                file=sys.stderr,
            )
            return 1
        embedded = data.get("_embedded") or {}
        items = embedded.get("podcasts") or []
        for item in items:
            if not isinstance(item, dict):
                continue
            access = str(item.get("access") or "unknown")
            counts[access] = counts.get(access, 0) + 1
            if wanted in ("all", access) and shown < args.limit:
                title = str(item.get("title") or "")[:70]
                duration = int(item.get("duration") or 0)
                print(f"{item.get('id')}  {access:<9} {duration // 60:>4} min  {title}")
                shown += 1
        if shown >= args.limit and wanted != "all":
            break
    print(f"access counts: {json.dumps(counts, sort_keys=True)}")
    return 0


def parse_liked_ids(status: int, body: bytes) -> list[str]:
    """
    Turn a `/likes` response into program ids, refusing anything else.

    `/likes` answers with a bare JSON array of program ids (strings), not
    objects, so the names have to be fetched separately.
    """
    if status != 200:
        raise ProbeError(f"likes failed: HTTP {status}, {error_message(body)}")
    data = decode_json(body)
    if not isinstance(data, list):
        raise ProbeError(f"likes returned an unexpected body: {body[:120]!r}")
    return [str(item) for item in data if item not in (None, "")]


def liked_program_ids(session: Session, path: Path) -> list[str]:
    """Return the ids of the programmes this account has liked."""
    token = valid_access_token(session, path)
    status, _, body = request("GET", f"{GATEWAY_BASE}/likes?resource=Program", token=token)
    return parse_liked_ids(status, body)


def program_episode_count(program_id: str) -> int | None:
    """Return how many episodes a programme has, or None when unavailable."""
    status, _, body = request(
        "GET", f"{STATIC_BASE}/content/v1/programs/{program_id}/podcasts?page=0"
    )
    data = decode_json(body)
    if status != 200 or not isinstance(data, dict):
        return None
    total = data.get("total")
    return int(total) if isinstance(total, (int, float)) else None


def command_likes(args: argparse.Namespace) -> int:
    """List the liked programmes, which is the natural library for a client."""
    session = load_session(Path(args.session))
    ids = liked_program_ids(session, Path(args.session))
    rows: list[dict[str, Any]] = []
    for program_id in ids:
        status, _, body = request("GET", f"{STATIC_BASE}/content/v1/programs/{program_id}")
        program = decode_json(body)
        if status != 200 or not isinstance(program, dict):
            print(
                f"{program_id}: HTTP {status}, {error_message(body)}",
                file=sys.stderr,
            )
            continue
        rows.append(
            {
                "id": str(program.get("id") or program_id),
                "name": program.get("name"),
                "slug": program.get("slug"),
                "exclusive": bool(program.get("isExclusive")),
                "episodes": program_episode_count(program_id),
            }
        )
        time.sleep(args.sleep)

    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
        return 0
    print(f"{'id':>9}  {'episodes':>8}  {'excl':<4}  name (slug)")
    for row in rows:
        count = "-" if row["episodes"] is None else str(row["episodes"])
        print(
            f"{row['id']:>9}  {count:>8}  {'yes' if row['exclusive'] else '':<4}  "
            f"{row['name']} ({row['slug']})"
        )
    print(f"{len(rows)} liked programmes")
    return 0


PROBES: tuple[tuple[str, str, bool], ...] = (
    ("account", f"{AUTH_BASE}/account", True),
    ("likes", f"{GATEWAY_BASE}/likes?resource=Program", True),
    ("listograf", f"{STATIC_BASE}/content/v1/listograf/me", True),
    ("notifications", f"{GATEWAY_BASE}/notifications/inbox/messages", False),
    ("chart", f"{STATIC_BASE}/content/v1/charts/lista/active", False),
    ("catalogue", f"{CATALOGUE_URL}?page=1", False),
)


def command_probe(args: argparse.Namespace) -> int:
    """Request the known endpoints and report what the account can open."""
    session = load_session(Path(args.session))
    token = valid_access_token(session, Path(args.session))
    for label, url, needs_auth in PROBES:
        status, headers, body = request("GET", url, token=token if needs_auth else None)
        content_type = headers.get("Content-Type", "?")
        detail = error_message(body) if status >= 400 else f"{len(body)} bytes, {content_type}"
        print(f"{label:<14} {status:>3}  {'auth' if needs_auth else 'anon':<4}  {detail}")
        time.sleep(args.sleep)

    podcast_id = args.podcast_id
    url = f"{GATEWAY_BASE}/content/podcast/{podcast_id}/url"
    status, _, body = request("GET", url, token=token)
    detail = "resolved"
    if status >= 400:
        detail = error_message(body)
    print(f"{'podcast-url':<14} {status:>3}  auth  {podcast_id}: {detail}")
    return 0


def command_url(args: argparse.Namespace) -> int:
    """Resolve one episode's audio URL and optionally download it."""
    session = load_session(Path(args.session))
    token = valid_access_token(session, Path(args.session))
    url = f"{GATEWAY_BASE}/content/podcast/{args.episode_id}/url"
    status, _, body = request("GET", url, token=token)
    data = decode_json(body)
    if status != 200 or not isinstance(data, dict) or not data.get("url"):
        print(f"resolve failed: HTTP {status}, {error_message(body)}", file=sys.stderr)
        return 1
    media = str(data["url"])
    if not args.download:
        print(media)
        return 0

    target = Path(args.download)
    target.parent.mkdir(parents=True, exist_ok=True)
    with (
        urllib.request.urlopen(
            # the media URL came from Radio 357's gateway, over https
            urllib.request.Request(media, headers={"User-Agent": USER_AGENT}),
            timeout=60,
        ) as source,
        target.open("wb") as sink,
    ):
        while chunk := source.read(1 << 20):
            sink.write(chunk)
    print(f"wrote {target} ({target.stat().st_size} bytes)")
    return 0


def command_cookie_jar(args: argparse.Namespace) -> int:
    """Write a Netscape cookie file for curl/yt-dlp."""
    session = load_session(Path(args.session))
    token = valid_access_token(session, Path(args.session))
    expires = session.access_expires_at or int(time.time()) + 3600
    expires_text = email.utils.formatdate(expires, usegmt=True)
    lines = [
        "# Netscape HTTP Cookie File",
        f".radio357.pl\tTRUE\t/\tFALSE\t{expires}\ttoken\t{token}",
        f".radio357.pl\tTRUE\t/\tFALSE\t{expires}\ttoken_expires\t{expires_text}",
        "",
    ]
    write_private(Path(args.path), "\n".join(lines))
    print(f"wrote {args.path}")
    return 0


def command_seed(args: argparse.Namespace) -> int:
    """Import tokens obtained from a browser session."""
    access = args.access_token or _read_optional(args.access_token_file)
    refresh = args.refresh_token or _read_optional(args.refresh_token_file)
    if not access or not refresh:
        raise ProbeError("seed needs --access-token/--refresh-token or the *_file variants")
    session = session_from_tokens(access, refresh)
    save_session(Path(args.session), session)
    print("session saved")
    return 0


def _read_optional(path: str | None) -> str:
    """Read a token file, trimmed, or return an empty string."""
    if not path:
        return ""
    return Path(path).read_text(encoding="utf-8").strip()


def command_logout(args: argparse.Namespace) -> int:
    """Delete the local session file."""
    path = Path(args.session)
    if path.exists():
        path.unlink()
        print(f"removed {path}")
    else:
        print("no session to remove")
    return 0


# --------------------------------------------------------------------------- #
# entry point
# --------------------------------------------------------------------------- #


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser."""
    parser = argparse.ArgumentParser(
        description="Explore your own Radio 357 account and its content access.",
    )
    parser.add_argument("--credentials", default=str(DEFAULT_CREDENTIALS))
    parser.add_argument("--session", default=str(DEFAULT_SESSION))
    parser.add_argument("--json", action="store_true", help="print raw JSON where supported")
    subparsers = parser.add_subparsers(dest="command", required=True)

    def add(name: str, help_text: str) -> argparse.ArgumentParser:
        """Add a subcommand that also accepts the global options after its name."""
        subparser = subparsers.add_parser(name, help=help_text)
        subparser.add_argument("--credentials", default=argparse.SUPPRESS)
        subparser.add_argument("--session", default=argparse.SUPPRESS)
        subparser.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
        return subparser

    add("login", "log in and save the session")
    add("account", "show the account profile")
    add("refresh", "force a token refresh")
    add("logout", "delete the local session")

    catalog = add("catalog", "list episodes and access tiers")
    catalog.add_argument("--pages", type=int, default=1)
    catalog.add_argument("--limit", type=int, default=25)
    catalog.add_argument("--access", choices=("all", "anonymous", "user", "patron"), default="all")

    likes = add("likes", "list liked programmes with episode counts")
    likes.add_argument("--sleep", type=float, default=0.2)

    probe = add("probe", "status of the known endpoints")
    probe.add_argument("--podcast-id", default=DEFAULT_PODCAST_ID)
    probe.add_argument("--sleep", type=float, default=0.3)

    url = add("url", "resolve an episode's audio URL")
    url.add_argument("episode_id")
    url.add_argument("--download", metavar="PATH")

    jar = add("cookie-jar", "write a cookie jar")
    jar.add_argument("path")

    seed = add("seed", "import browser tokens")
    seed.add_argument("--access-token")
    seed.add_argument("--access-token-file")
    seed.add_argument("--refresh-token")
    seed.add_argument("--refresh-token-file")

    return parser


COMMANDS = {
    "login": command_login,
    "account": command_account,
    "refresh": command_refresh,
    "logout": command_logout,
    "catalog": command_catalog,
    "likes": command_likes,
    "probe": command_probe,
    "url": command_url,
    "cookie-jar": command_cookie_jar,
    "seed": command_seed,
}


def main(argv: list[str] | None = None) -> int:
    """Run one command and translate ProbeError into a message."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return COMMANDS[args.command](args)
    except ProbeError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
