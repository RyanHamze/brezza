"""State and bottle making for one Baby Brezza machine."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .api import BrezzaAuthError, BrezzaClient, BrezzaError, BrezzaRejectedError
from .const import DOMAIN, TEMPERATURES

_LOGGER = logging.getLogger(__name__)

REQUEST_TIMEOUT = 60
MAX_RECONNECT_DELAY = 300

# Machine state -> the cloud alert behind it, most important first.
BLOCKING_ALERTS = {
    "funnel_cleaning": "funnelCleaningNeeded",
    "funnel_missing": "funnelOut",
    "lid_open": "lidOpen",
    "low_water": "lowWater",
    "no_bottle": "bottleMissing",
}


@dataclass(frozen=True)
class Preset:
    """A bottle saved in the Baby Brezza app."""

    id: int
    title: str
    volume: float | None
    unit: str
    temperature: int | None
    powder: int | None
    water_only: bool
    formula: str | None

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Preset:
        """Read a saved bottle."""
        formula = data.get("formula") or {}
        name = " ".join(str(formula[k]) for k in ("brand", "type") if formula.get(k))
        return cls(
            id=int(data["id"]),
            title=str(data.get("title") or f"Bottle {data['id']}"),
            volume=_number(data.get("volume")),
            unit=str(data.get("volumeUnit") or ""),
            temperature=_integer(data.get("temperature")),
            powder=_integer(data.get("powder")),
            water_only=data.get("waterOnly") is True,
            formula=name or None,
        )

    @property
    def summary(self) -> str:
        """Describe the saved values, which can differ from the title."""
        volume = "?" if self.volume is None else f"{self.volume:g}"
        kind = "Water only" if self.water_only else self.formula or "Formula"
        return f"{volume}{self.unit} - {kind}"


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _integer(value: Any) -> int | None:
    number = _number(value)
    return None if number is None else int(number)


def _merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = value
    return merged


class BrezzaMachine:
    """One machine, shared by all of its entities."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: BrezzaClient,
        store: Store[dict[str, Any]],
        saved: dict[str, Any],
        data: dict[str, Any],
    ) -> None:
        """Initialize."""
        self._hass = hass
        self._entry = entry
        self._client = client
        self._store = store
        self._saved = saved
        self.device_id: str = data["deviceId"]
        self.title: str = data.get("title") or "Brezza"
        self.presets: dict[int, Preset] = {}
        self.last_bottle: dict[str, Any] | None = None

        # What the size, temperature and type selectors are set to.
        self.size: int | None = None
        self.temperature: str | None = None
        self.water_only = False

        self._shadow: dict[str, Any] = {}
        self._socket_connected = False
        self._requested = False
        self._cancel_request_timer: CALLBACK_TYPE | None = None
        self._make_lock = asyncio.Lock()
        self._listeners: set[Callable[[], None]] = set()

    # State

    @property
    def _reported(self) -> dict[str, Any]:
        return (self._shadow.get("state") or {}).get("reported") or {}

    @property
    def settings(self) -> dict[str, Any]:
        """Settings the machine currently reports."""
        return self._reported.get("settings") or {}

    def alert(self, key: str) -> bool | None:
        """Return an alert, or None if the machine does not report it."""
        value = ((self._reported.get("hardware") or {}).get("alerts") or {}).get(key)
        return value if isinstance(value, bool) else None

    @property
    def available(self) -> bool:
        """Whether the cloud and the machine are both connected."""
        return self._socket_connected and self._reported.get("connected") is not False

    @property
    def requested(self) -> bool:
        """Whether a bottle was requested but has not been seen to start."""
        return self._requested

    @property
    def making(self) -> bool:
        """Whether a bottle is being made."""
        return self.settings.get("makingBottle") is True

    @property
    def state(self) -> str:
        """Return the overall machine state."""
        if self._requested:
            return "requesting_bottle"
        if self.making:
            return "making_bottle"
        if self._memory.get("full"):
            return "full_bottle"
        for state, key in BLOCKING_ALERTS.items():
            if self.alert(key):
                return state
        return "ready"

    @property
    def _memory(self) -> dict[str, Any]:
        """Facts kept across restarts so a full bottle is not filled again."""
        return self._saved.setdefault(self.device_id, {})

    @callback
    def _remember(self, **values: Any) -> None:
        if any(self._memory.get(key) != value for key, value in values.items()):
            self._memory.update(values)
            self._store.async_delay_save(lambda: self._saved, 1)

    # Updates

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> CALLBACK_TYPE:
        """Call listener on every change."""
        self._listeners.add(listener)
        return lambda: self._listeners.discard(listener)

    @callback
    def async_notify(self) -> None:
        """Tell the entities that something changed."""
        for listener in list(self._listeners):
            listener()

    async def async_refresh(self) -> None:
        """Read saved bottles, history and state from the cloud."""
        details = await self._client.get_details(self.device_id)
        try:
            self.presets = {
                preset.id: preset
                for preset in map(Preset.from_json, details.get("bottles") or [])
            }
        except (KeyError, TypeError, ValueError) as err:
            raise BrezzaError("Unexpected saved bottle") from err
        shadow = details.get("shadow")
        if not isinstance(shadow, dict):
            raise BrezzaError("Unexpected machine state")
        self._apply(shadow, details.get("bottleCreationLog") or [])

    @callback
    def _apply(
        self, shadow: dict[str, Any], log: list[dict[str, Any]] | None = None
    ) -> None:
        old, new = self._shadow.get("version"), shadow.get("version")
        if isinstance(old, int) and isinstance(new, int) and new < old:
            # An update overtook this one.
            shadow = {} if log is None else self._shadow
        was_making = self.making
        # A read contains everything, a pushed update only what changed.
        self._shadow = shadow if log is not None else _merge(self._shadow, shadow)

        if self.making:
            self._clear_request()
        elif was_making and self.alert("bottleMissing") is not True:
            self._remember(full=True)

        if log:
            newest = max(log, key=lambda item: _number(item.get("id")) or 0)
            known = self._memory.get("last_bottle")
            finished = _number(newest.get("completionTimestamp")) or 0
            if (
                known is not None
                and newest.get("id") != known
                and finished > self._memory.get("bottle_missing_at", 0)
            ):
                # Made while Home Assistant was not watching, and not taken since.
                self._remember(full=True)
            self._remember(last_bottle=newest.get("id"))
            self.last_bottle = newest

        elif log is not None and "last_bottle" not in self._memory:
            # No history yet, so the first bottle to appear is a new one.
            self._remember(last_bottle=0)

        if self.alert("bottleMissing"):
            self._remember(full=False, bottle_missing_at=dt_util.utcnow().timestamp())

        self.async_notify()
        if was_making and not self.making and log is None:
            self._entry.async_create_background_task(
                self._hass, self._async_refresh_quietly(), "brezza_refresh"
            )

    async def async_refresh_or_reauth(self) -> None:
        """Refresh, and ask to sign in again if the cloud rejects the sign-in."""
        try:
            await self.async_refresh()
        except BrezzaAuthError:
            self._entry.async_start_reauth(self._hass)
            raise

    async def _async_refresh_quietly(self) -> None:
        try:
            await self.async_refresh_or_reauth()
        except BrezzaError as err:
            _LOGGER.debug("Could not refresh %s: %s", self.title, err)

    async def async_listen(self) -> None:
        """Stay connected to the cloud until cancelled."""
        delay = 1

        @callback
        def connected() -> None:
            nonlocal delay
            delay = 1
            self._socket_connected = True
            self._shadow.pop("version", None)
            self.async_notify()
            # Catch up on anything that happened while disconnected.
            self._entry.async_create_background_task(
                self._hass, self._async_refresh_quietly(), "brezza_refresh"
            )

        while True:
            try:
                await self._client.listen(self.device_id, connected, self._apply)
            except BrezzaAuthError:
                self._entry.async_start_reauth(self._hass)
                return
            except BrezzaError as err:
                _LOGGER.debug("Connection for %s failed: %s", self.title, err)
            except Exception:
                _LOGGER.exception(
                    "Unexpected error in the connection for %s", self.title
                )
            finally:
                self._socket_connected = False
                self.async_notify()
            await asyncio.sleep(delay)
            delay = min(delay * 2, MAX_RECONNECT_DELAY)

    # Making bottles

    def find_preset(
        self, size: int, temperature: str | None, water_only: bool
    ) -> Preset:
        """Find the one saved bottle with these settings, or explain why not."""
        matches = [
            preset
            for preset in self.presets.values()
            if preset.unit.lower() == "oz"
            and preset.volume == size
            and preset.water_only == water_only
            and (
                temperature is None
                or TEMPERATURES.get(preset.temperature) == temperature
            )
        ]
        if len(matches) == 1:
            return matches[0]
        placeholders = {
            "size": str(size),
            "temperature": temperature or "any",
            "type": "water" if water_only else "formula",
        }
        if not matches:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="no_matching_bottle",
                translation_placeholders=placeholders,
            )
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="several_matching_bottles",
            translation_placeholders={
                **placeholders,
                "bottles": ", ".join(f"{p.title} ({p.id})" for p in matches),
            },
        )

    async def async_make_bottle(
        self,
        bottle_id: int | None = None,
        size: int | None = None,
        temperature: str | None = None,
        water_only: bool = False,
    ) -> None:
        """Start a saved bottle, chosen by its ID or by its settings."""
        async with self._make_lock:
            try:
                await self.async_refresh_or_reauth()
            except BrezzaError as err:
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="cannot_connect"
                ) from err

            state = self.state if self.available else "offline"
            if state != "ready":
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="not_ready",
                    translation_placeholders={"state": state.replace("_", " ")},
                )

            if bottle_id is not None:
                if bottle_id not in self.presets:
                    raise ServiceValidationError(
                        translation_domain=DOMAIN,
                        translation_key="unknown_bottle",
                        translation_placeholders={"bottle_id": str(bottle_id)},
                    )
            elif size is not None:
                bottle_id = self.find_preset(size, temperature, water_only).id
            else:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="nothing_chosen"
                )

            self._requested = True
            self._cancel_request_timer = async_call_later(
                self._hass, REQUEST_TIMEOUT, self._request_timed_out
            )
            self.async_notify()
            try:
                await self._client.start_bottle(bottle_id)
            except (BrezzaAuthError, BrezzaRejectedError) as err:
                self._clear_request()
                self.async_notify()
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="start_rejected"
                ) from err
            except BrezzaError as err:
                # It may have started, so stay blocked until the timer runs out.
                raise HomeAssistantError(
                    translation_domain=DOMAIN, translation_key="start_uncertain"
                ) from err

    @callback
    def _clear_request(self) -> None:
        self._requested = False
        if self._cancel_request_timer:
            self._cancel_request_timer()
            self._cancel_request_timer = None

    @callback
    def _request_timed_out(self, _now: datetime) -> None:
        self._cancel_request_timer = None
        self._requested = False
        _LOGGER.warning("%s did not report starting the requested bottle", self.title)
        self.async_notify()

    async def async_stop(self) -> None:
        """Drop timers and save at once, so a reload sees the latest facts."""
        self._clear_request()
        await self._store.async_save(self._saved)

    @property
    def last_bottle_time(self) -> datetime | None:
        """When the last bottle was finished."""
        timestamp = _number((self.last_bottle or {}).get("completionTimestamp"))
        return datetime.fromtimestamp(timestamp, UTC) if timestamp else None
