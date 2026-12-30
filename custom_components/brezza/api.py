"""Small client for the Baby Brezza cloud.

The protocol comes from Jon Caruana's MIT-licensed pybabyfpa
(https://github.com/joncar/pybabyfpa). Only calls known to work are used: sign in,
read device details, listen for updates, and start a saved bottle.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any
from urllib.parse import quote, urlencode

import aiohttp

DISCOVERY_URL = "https://info.babybrezzacloud.com"
TIMEOUT = aiohttp.ClientTimeout(total=30)


class BrezzaError(Exception):
    """The cloud could not be reached or gave an unusable answer."""


class BrezzaAuthError(BrezzaError):
    """The cloud rejected the credentials."""


class BrezzaRejectedError(BrezzaError):
    """The cloud answered and refused the request."""


class BrezzaClient:
    """One signed-in Baby Brezza account."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        refresh_token: str | None = None,
        on_refresh_token: Callable[[str], None] | None = None,
    ) -> None:
        """Initialize."""
        self._session = session
        self._on_refresh_token = on_refresh_token
        self._token: str | None = None
        self._auth_lock = asyncio.Lock()
        self._api_url: str | None = None
        self._websocket_url: str | None = None
        self.refresh_token = refresh_token

    async def _request(
        self, method: str, url: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Send one request. Errors never include URLs, tokens or response text."""
        headers = {"Authorization": self._token} if self._token else {}
        try:
            async with self._session.request(
                method, url, json=payload, headers=headers, timeout=TIMEOUT
            ) as response:
                if response.status in (401, 403):
                    raise BrezzaAuthError(f"HTTP {response.status}")
                if 400 <= response.status < 500:
                    raise BrezzaRejectedError(f"HTTP {response.status}")
                if response.status != 200:
                    raise BrezzaError(f"HTTP {response.status}")
                data = await response.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise BrezzaError(type(err).__name__) from err
        if not isinstance(data, dict):
            raise BrezzaError("Unexpected response")
        return data

    async def _discover(self) -> None:
        if self._api_url:
            return
        data = await self._request("GET", DISCOVERY_URL)
        try:
            self._websocket_url = data["websockets"]
            self._api_url = f"https://{data['api']}"
        except KeyError as err:
            raise BrezzaError("Unexpected response") from err

    async def _authenticate(self, path: str, payload: dict[str, str]) -> dict[str, Any]:
        await self._discover()
        self._token = None
        try:
            data = await self._request(
                "POST", f"{self._api_url}/authentication/{path}", payload
            )
        except BrezzaRejectedError as err:
            raise BrezzaAuthError(str(err)) from err
        try:
            token, refresh_token = data["token"], data["refreshToken"]
        except KeyError as err:
            raise BrezzaError("Unexpected response") from err
        self._token = token
        if refresh_token != self.refresh_token:
            self.refresh_token = refresh_token
            if self._on_refresh_token:
                self._on_refresh_token(refresh_token)
        return data

    async def login(self, email: str, password: str) -> dict[str, Any]:
        """Sign in and return the account."""
        return await self._authenticate("login", {"email": email, "password": password})

    async def refresh(self, stale_token: str | None = None) -> None:
        """Get a new access token, once, however many callers ask for it."""
        async with self._auth_lock:
            if self._token and self._token != stale_token:
                return
            if not self.refresh_token:
                raise BrezzaAuthError("Not signed in")
            await self._authenticate("refresh", {"refreshToken": self.refresh_token})

    async def _read(self, path: str) -> dict[str, Any]:
        """Read, renewing an expired access token once."""
        if not self._token:
            await self.refresh()
        token = self._token
        try:
            return await self._request("GET", f"{self._api_url}{path}")
        except BrezzaAuthError:
            await self.refresh(token)
            return await self._request("GET", f"{self._api_url}{path}")

    async def get_devices(self) -> list[dict[str, Any]]:
        """Return the account's machines."""
        return (await self._read("/authentication/me")).get("devices") or []

    async def get_details(self, device_id: str) -> dict[str, Any]:
        """Return saved bottles, history and the reported state of a machine."""
        return await self._read(f"/devices/{quote(device_id, safe='')}/details")

    async def start_bottle(self, bottle_id: int) -> None:
        """Start a saved bottle. Never retried: a retry could pour twice."""
        await self._request("PUT", f"{self._api_url}/bottles/{int(bottle_id)}/start")

    async def listen(
        self,
        device_id: str,
        on_connect: Callable[[], None],
        on_update: Callable[[dict[str, Any]], None],
    ) -> None:
        """Pass on updates for a machine until the connection ends."""
        if not self._token:
            await self.refresh()
        token = self._token
        query = urlencode({"Authorization": token, "deviceId": device_id})
        try:
            async with asyncio.timeout(30):
                socket = await self._session.ws_connect(
                    f"{self._websocket_url}?{query}", heartbeat=300
                )
        except aiohttp.WSServerHandshakeError as err:
            # The access token has probably expired; the next attempt uses a new one.
            await self.refresh(token)
            raise BrezzaError(f"HTTP {err.status}") from None
        except (aiohttp.ClientError, TimeoutError) as err:
            raise BrezzaError(type(err).__name__) from None
        async with socket:
            on_connect()
            async for message in socket:
                if message.type is not aiohttp.WSMsgType.TEXT:
                    continue
                try:
                    data = message.json()
                except ValueError:
                    continue
                if not isinstance(data, dict) or data.get("subject") != "shadow-update":
                    continue
                body = data.get("body")
                if isinstance(body, dict) and body.get("deviceId") == device_id:
                    on_update(body)
