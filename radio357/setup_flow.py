"""
Interactive setup for the Radio 357 provider.

The password is used once to obtain a refresh token and is never stored. Only the
refresh token (encrypted by the server) is kept, and it is rotated on every
refresh, so a re-setup is needed only if Radio 357 revokes it.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import TYPE_CHECKING

from music_assistant_models.config_entries import ConfigEntry
from music_assistant_models.enums import ConfigEntryType

from music_assistant.models.setup_flow import SetupFlowError
from music_assistant.providers.radio357 import (
    CONF_EMAIL,
    CONF_PASSWORD,
    CONF_REFRESH_TOKEN,
)
from music_assistant.providers.radio357.api import (
    Radio357Api,
    Radio357AuthError,
    Radio357Error,
)

if TYPE_CHECKING:
    from music_assistant.models.setup_flow import SetupSession

LOGGER = logging.getLogger(__name__)


async def run_setup(session: SetupSession) -> None:
    """
    Ask for an e-mail and password, exchange them for a refresh token, then finish.

    :param session: The setup flow session used to interact with the user.
    """
    errors: dict[str, str | SetupFlowError] | None = None
    setup_data = dict(session.context.setup_data)
    while True:
        entries = [
            ConfigEntry(
                key=CONF_EMAIL,
                type=ConfigEntryType.STRING,
                required=True,
                value=setup_data.get(CONF_EMAIL),
            ),
            ConfigEntry(
                key=CONF_PASSWORD,
                type=ConfigEntryType.SECURE_STRING,
                required=not setup_data.get(CONF_REFRESH_TOKEN),
            ),
        ]
        submitted = await session.form(
            [replace(entry, value=setup_data.get(entry.key, entry.value)) for entry in entries],
            step_id="user",
            errors=errors,
            last_step=True,
        )
        email = str(submitted.get(CONF_EMAIL) or setup_data.get(CONF_EMAIL) or "").strip()
        password = str(submitted.get(CONF_PASSWORD) or "").strip()
        if not email:
            errors = {CONF_EMAIL: "required"}
            continue

        refresh, error = await session.progress_until(
            _authenticate(session, email, password, setup_data),
            step_id="signing_in",
            text="signing_in",
            expires_in=60,
        )
        if error:
            errors = {"base": error}
            continue

        setup_data[CONF_EMAIL] = email
        setup_data[CONF_REFRESH_TOKEN] = refresh
        try:
            await session.finish(setup_data)
        except SetupFlowError as err:
            errors = {"base": err}
        else:
            return


async def _authenticate(
    session: SetupSession,
    email: str,
    password: str,
    setup_data: dict[str, object],
) -> tuple[str | None, str | None]:
    """
    Exchange the password (or the stored token) for a refresh token.

    Returns the refresh token and an error slug, so the caller can render a
    localized message instead of letting an exception abort the flow.

    :param session: The setup session, for the shared http session.
    :param email: The account e-mail address.
    :param password: The password when the user entered one, else an empty string.
    :param setup_data: Values collected so far, holding any stored refresh token.
    """
    api = Radio357Api(session.mass, LOGGER)
    stored = str(setup_data.get(CONF_REFRESH_TOKEN) or "")
    if not password and not stored:
        return None, "credentials_required"
    try:
        if password:
            _, refresh = await api.login(email, password)
        else:
            _, refresh = await api.refresh(stored)
    except Radio357AuthError:
        return None, "invalid_credentials" if password else "session_expired"
    except Radio357Error:
        LOGGER.warning("Radio 357 unreachable during setup", exc_info=True)
        return None, "cannot_connect"
    return refresh, None
