"""
Minimal async client for the Radio 357 account and podcast API.

The client only reads metadata and resolves stream URLs. It never downloads or
stores audio. Credentials are handled by the caller: this class holds the access
token it is given and asks the owner to refresh it when it expires.
"""

from __future__ import annotations

import base64
import json
import time
from typing import TYPE_CHECKING, Any

import aiohttp

if TYPE_CHECKING:
    import logging

    from music_assistant.mass import MusicAssistant

AUTH_BASE = "https://auth.r357.eu/api"
GATEWAY_BASE = "https://gateway.r357.eu/api"
STATIC_BASE = "https://static.radio357.pl/api"
CATALOGUE_URL = f"{STATIC_BASE}/content/v1/podcasts/"
USER_AGENT = "MusicAssistant-Radio357/0.1 (personal account)"

PAGE_SIZE = 250
REQUEST_TIMEOUT = 30


class Radio357Error(Exception):
    """A Radio 357 request failed."""

    def __init__(self, message: str, status: int = 0, code: int | None = None) -> None:
        """
        Store the message and the API's own status/code for the caller.

        :param message: Human-readable description of the failure.
        :param status: HTTP status, 0 when the request never completed.
        :param code: The API's numeric error code when it sent one.
        """
        super().__init__(message)
        self.status = status
        self.code = code


class Radio357AuthError(Radio357Error):
    """The access token is missing, expired or rejected."""


class Radio357AccessError(Radio357Error):
    """The account exists but may not open this resource (e.g. a patron episode)."""


def jwt_expiry(token: str) -> int:
    """Return the JWT `exp` claim as epoch seconds, or 0 when it is not a JWT."""
    parts = token.split(".")
    if len(parts) < 2:
        return 0
    payload = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        decoded = json.loads(base64.urlsafe_b64decode(payload.encode("ascii")))
        exp = decoded.get("exp")
    # fmt: skip is on this line because ruff format (≤0.17.6) rewrites the tuple to
    # the invalid `except ValueError, TypeError:` form; see docs/development.md.
    except (ValueError, TypeError):  # fmt: skip
        return 0
    return int(exp) if isinstance(exp, (int, float)) else 0


def _error_from_body(status: int, body: bytes) -> Radio357Error:
    """Turn an error response into the most specific exception we can."""
    message = ""
    code: int | None = None
    try:
        parsed = json.loads(body)
    except ValueError:
        parsed = None
    if isinstance(parsed, dict):
        errors = parsed.get("errors")
        if isinstance(errors, list) and errors and isinstance(errors[0], dict):
            first = errors[0]
            message = str(first.get("message") or "")
            raw_code = first.get("code")
            code = int(raw_code) if isinstance(raw_code, (int, float)) else None
        elif parsed.get("errorMessage"):
            message = str(parsed["errorMessage"])
    if not message:
        message = body[:160].decode("utf-8", "replace").replace("\n", " ") or "empty response"
    if status == 401:
        return Radio357AuthError(message, status=status, code=code)
    if status == 403:
        return Radio357AccessError(message, status=status, code=code)
    return Radio357Error(message, status=status, code=code)


class Radio357Api:
    """Talks to the three Radio 357 hosts used by the web player."""

    def __init__(self, mass: MusicAssistant, logger: logging.Logger) -> None:
        """
        Keep the shared http session and a logger.

        :param mass: The Music Assistant instance providing the http session.
        :param logger: Logger used for the rare diagnostics that are not errors.
        """
        self.mass = mass
        self.logger = logger
        self.http: aiohttp.ClientSession = mass.http_session

    async def _request(
        self,
        method: str,
        url: str,
        *,
        token: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> tuple[Any, dict[str, str]]:
        """Perform a request and return (parsed JSON, headers)."""
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            async with self.http.request(
                method,
                url,
                json=payload,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
            ) as response:
                body = await response.read()
                if response.status >= 400:
                    raise _error_from_body(response.status, body)
                if not body:
                    return None, dict(response.headers)
                try:
                    return json.loads(body), dict(response.headers)
                except ValueError:
                    return body, dict(response.headers)
        except TimeoutError as err:
            raise Radio357Error(f"{method} {url} timed out") from err
        except aiohttp.ClientError as err:
            raise Radio357Error(f"{method} {url} failed: {err}") from err

    async def login(self, email: str, password: str) -> tuple[str, str]:
        """Exchange a password for an access/refresh token pair (used at setup only)."""
        data, _ = await self._request(
            "POST",
            f"{AUTH_BASE}/auth/login",
            payload={"email": email, "password": password},
        )
        if not isinstance(data, dict) or not data.get("accessToken"):
            raise Radio357AuthError("login answered without tokens")
        return str(data["accessToken"]), str(data["refreshToken"] or "")

    async def refresh(self, refresh_token: str) -> tuple[str, str]:
        """Rotate the token pair; the newest refresh token is the one worth keeping."""
        data, _ = await self._request(
            "POST", f"{AUTH_BASE}/auth/refresh", payload={"refreshToken": refresh_token}
        )
        if not isinstance(data, dict) or not data.get("accessToken"):
            raise Radio357AuthError("refresh answered without tokens")
        return str(data["accessToken"]), str(data["refreshToken"] or refresh_token)

    async def account(self, token: str) -> dict[str, Any]:
        """Return the account profile."""
        data, _ = await self._request("GET", f"{AUTH_BASE}/account", token=token)
        if not isinstance(data, dict):
            raise Radio357Error("account answered with an unexpected body")
        return data

    async def liked_program_ids(self, token: str) -> list[str]:
        """
        Return the ids of the programmes the account has liked.

        Favourites themselves are patron-gated: the gateway answers `403` with an
        empty body for a non-patron account. That is "no favourites", not an
        error, so it is returned as an empty list.

        The API sends a bare array of id strings. Accept an object with an `id`
        too, so a small format change is tolerated instead of producing strings
        like "{'id': 44}".
        """
        try:
            data, _ = await self._request(
                "GET", f"{GATEWAY_BASE}/likes?resource=Program", token=token
            )
        except Radio357AccessError:
            return []
        if not isinstance(data, list):
            raise Radio357Error("likes answered with an unexpected body")
        ids: list[str] = []
        for item in data:
            value = item.get("id") if isinstance(item, dict) else item
            if isinstance(value, (str, int)) and str(value):
                ids.append(str(value))
        return ids

    async def like_program(self, program_id: str, token: str) -> None:
        """Add a programme to the account's favourites."""
        await self._request(
            "POST",
            f"{GATEWAY_BASE}/likes",
            token=token,
            payload={"idResource": program_id, "resource": "Program"},
        )

    async def unlike_program(self, program_id: str, token: str) -> None:
        """Remove a programme from the account's favourites."""
        await self._request(
            "DELETE",
            f"{GATEWAY_BASE}/likes",
            token=token,
            payload={"idResource": program_id, "resource": "Program"},
        )

    async def program(self, program_id: str) -> dict[str, Any]:
        """Return one programme by id or slug (public, no token needed)."""
        data, _ = await self._request("GET", f"{STATIC_BASE}/content/v1/programs/{program_id}")
        if not isinstance(data, dict):
            raise Radio357Error(f"programme {program_id} answered with an unexpected body")
        return data

    async def programs(self) -> list[dict[str, Any]]:
        """
        Return every programme, paginated 500 at a time by the public API.

        The collection endpoint needs the trailing slash (`programs/`) and is
        0-based; without the slash it answers 404.
        """
        programs: list[dict[str, Any]] = []
        page = 0
        while True:
            data, _ = await self._request("GET", f"{STATIC_BASE}/content/v1/programs/?page={page}")
            if not isinstance(data, dict):
                raise Radio357Error("the programme collection answered unexpectedly")
            embedded = data.get("_embedded")
            batch = embedded.get("programs") if isinstance(embedded, dict) else None
            batch = batch if isinstance(batch, list) else []
            programs.extend(item for item in batch if isinstance(item, dict) and item.get("id"))
            total = data.get("total")
            if not batch:
                break
            if isinstance(total, (int, float)) and len(programs) >= total:
                break
            page += 1
        return programs

    async def latest_episodes(self, page: int = 0) -> dict[str, Any]:
        """Return one page of the newest episodes across all programmes."""
        data, _ = await self._request("GET", f"{CATALOGUE_URL}?page={page}")
        if not isinstance(data, dict):
            raise Radio357Error("nearest episodes answered unexpectedly")
        return data

    async def program_episodes(self, program_id: str, page: int) -> dict[str, Any]:
        """Return one page of a programme's episodes, newest first."""
        data, _ = await self._request(
            "GET",
            f"{STATIC_BASE}/content/v1/programs/{program_id}/podcasts?page={page}",
        )
        if not isinstance(data, dict):
            raise Radio357Error(f"episodes of {program_id} answered unexpectedly")
        return data

    async def episode(self, episode_id: str) -> dict[str, Any]:
        """Return one episode's metadata (public, no token needed)."""
        data, _ = await self._request("GET", f"{STATIC_BASE}/content/v1/podcasts/{episode_id}")
        if not isinstance(data, dict):
            raise Radio357Error(f"episode {episode_id} answered unexpectedly")
        return data

    async def resolve_stream(self, episode_id: str, token: str) -> str:
        """Resolve the playable URL for an episode through the authenticated gateway."""
        data, _ = await self._request(
            "GET", f"{GATEWAY_BASE}/content/podcast/{episode_id}/url", token=token
        )
        if not isinstance(data, dict) or not data.get("url"):
            raise Radio357Error(f"episode {episode_id} resolved without a URL")
        return str(data["url"])


def token_is_fresh(access_token: str, margin: int = 300) -> bool:
    """Return whether the access token has more than `margin` seconds left."""
    expiry = jwt_expiry(access_token)
    return bool(expiry) and expiry - margin > time.time()
