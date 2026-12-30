"""Tests against a fake Baby Brezza cloud. Nothing here contacts a real machine."""

import asyncio
from copy import deepcopy
import time
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er

from custom_components.brezza.api import (
    BrezzaAuthError,
    BrezzaClient,
    BrezzaError,
    BrezzaRejectedError,
)
from custom_components.brezza.const import DOMAIN

STATUS = "sensor.brezza"


def preset(id, volume, temperature=1, water=False, **extra):
    data = {
        "id": id,
        "title": f"Bottle {id}",
        "volume": volume,
        "volumeUnit": "oz",
        "temperature": temperature,
        "powder": 5,
        "waterOnly": water,
        **extra,
    }
    if not water:
        data["formula"] = {"brand": "Acme", "type": "Gentle"}
    return data


class Cloud:
    def __init__(self):
        self.bottles = [
            preset(1, 2),
            preset(2, 4),
            preset(3, 4, temperature=2),
            preset(4, 8, water=True, temperature=0),
        ]
        self.log = [self.made(10, 1000)]
        self.reported = {
            "connected": True,
            "settings": {
                "temperature": 1,
                "powder": 5,
                "volume": 4,
                "volumeUnit": "oz",
                "makingBottle": False,
                "waterOnly": False,
            },
            "hardware": {
                "alerts": {
                    "bottleMissing": False,
                    "funnelCleaningNeeded": False,
                    "funnelOut": False,
                    "lidOpen": False,
                    "lowWater": False,
                    "tempHeating": False,
                }
            },
        }
        self.started = []
        self.start_error = None
        self.read_error = None
        self.update = None

    @staticmethod
    def made(id, when):
        return {
            "id": id,
            "volume": "4",
            "volumeUnit": "oz",
            "temperature": 1,
            "powderSetting": 5,
            "waterOnly": False,
            "completionTimestamp": str(int(when)),
        }

    async def get_devices(self):
        return [{"deviceId": "abc", "title": "Brezza"}]

    async def get_details(self, device_id):
        if self.read_error:
            raise self.read_error
        return deepcopy(
            {
                "bottles": self.bottles,
                "bottleCreationLog": self.log,
                "shadow": {"state": {"reported": self.reported}},
            }
        )

    async def start_bottle(self, bottle_id):
        self.started.append(bottle_id)
        if self.start_error:
            raise self.start_error

    async def listen(self, device_id, on_connect, on_update):
        self.update = on_update
        on_connect()
        await asyncio.Event().wait()

    def push(self, making=None, **alerts):
        if making is not None:
            self.reported["settings"]["makingBottle"] = making
        self.reported["hardware"]["alerts"].update(alerts)
        patch = {"hardware": {"alerts": alerts}}
        if making is not None:
            patch["settings"] = {"makingBottle": making}
        self.update({"deviceId": "abc", "state": {"reported": patch}})


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations):
    pass


@pytest.fixture
def cloud():
    fake = Cloud()
    with patch.multiple(
        BrezzaClient,
        get_devices=lambda self: fake.get_devices(),
        get_details=lambda self, d: fake.get_details(d),
        start_bottle=lambda self, b: fake.start_bottle(b),
        listen=lambda self, *a: fake.listen(*a),
    ):
        yield fake


@pytest.fixture
async def entry(hass, cloud):
    entry = MockConfigEntry(
        domain=DOMAIN, title="me@example.com", data={"refresh_token": "old"}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await settle(hass)
    return entry


async def settle(hass):
    await hass.async_block_till_done(wait_background_tasks=False)
    for _ in range(5):
        await asyncio.sleep(0)
    await hass.async_block_till_done(wait_background_tasks=False)


async def make(hass, action="make_bottle", **data):
    await hass.services.async_call(
        DOMAIN, action, {"entity_id": STATUS, **data}, blocking=True
    )


async def choose(hass, **choices):
    for name, option in choices.items():
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": f"select.brezza_{name}", "option": option},
            blocking=True,
        )


async def press(hass):
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.brezza_make_bottle"}, blocking=True
    )


async def test_entities(hass, cloud, entry):
    assert hass.states.get(STATUS).state == "ready"
    assert hass.states.get(STATUS).attributes["bottle_2"] == "4oz - Acme Gentle"
    assert er.async_get(hass).async_get(STATUS).unique_id == "abc"
    assert hass.states.get("sensor.brezza_temperature_setting").state == "body"
    assert hass.states.get("select.brezza_bottle_size").attributes["options"] == [
        f"{n} oz" for n in range(2, 9)
    ]
    # Not reported by this machine, so it must not claim to be off.
    assert hass.states.get("binary_sensor.brezza_cooling").state == "unknown"

    cloud.push(funnelCleaningNeeded=True, tempHeating=True)
    await settle(hass)
    assert hass.states.get("binary_sensor.brezza_funnel_cleaning_needed").state == "on"
    assert hass.states.get("binary_sensor.brezza_heating").state == "on"
    assert hass.states.get(STATUS).state == "funnel_cleaning"


async def test_selectors_and_button(hass, cloud, entry):
    with pytest.raises(ServiceValidationError):
        await press(hass)
    await choose(hass, bottle_size="4 oz", water_temperature="warm")
    assert cloud.started == []  # choosing must never start the machine
    await press(hass)
    assert cloud.started == [3]
    assert hass.states.get(STATUS).state == "requesting_bottle"


async def test_water_only(hass, cloud, entry):
    await choose(
        hass, bottle_size="8 oz", water_temperature="room", bottle_type="water"
    )
    await press(hass)
    assert cloud.started == [4]


@pytest.mark.parametrize("action", ["make_bottle", "turn_on"])
@pytest.mark.parametrize(
    ("data", "started"),
    [
        ({"bottle_id": 1}, 1),
        ({"size": 2}, 1),
        ({"size": 4, "temperature": "body"}, 2),
        ({"size": 8, "water_only": True}, 4),
    ],
)
async def test_action(hass, cloud, entry, action, data, started):
    await make(hass, action, **data)
    assert cloud.started == [started]


@pytest.mark.parametrize(
    ("data", "key"),
    [
        ({"size": 3}, "no_matching_bottle"),
        ({"size": 8}, "no_matching_bottle"),  # only saved as water
        ({"size": 4}, "several_matching_bottles"),
        ({"bottle_id": 99}, "unknown_bottle"),
        ({}, "nothing_chosen"),
    ],
)
async def test_no_exact_bottle(hass, cloud, entry, data, key):
    with pytest.raises(ServiceValidationError) as err:
        await make(hass, **data)
    assert err.value.translation_key == key
    assert cloud.started == []


@pytest.mark.parametrize(
    "alert",
    ["bottleMissing", "funnelCleaningNeeded", "funnelOut", "lidOpen", "lowWater"],
)
async def test_blocked(hass, cloud, entry, alert):
    # Only the fresh read knows about it; no update was pushed.
    cloud.reported["hardware"]["alerts"][alert] = True
    with pytest.raises(ServiceValidationError):
        await make(hass, bottle_id=1)
    assert cloud.started == []


async def test_offline_or_unreachable(hass, cloud, entry):
    cloud.reported["connected"] = False
    with pytest.raises(ServiceValidationError):
        await make(hass, bottle_id=1)
    cloud.reported["connected"] = True
    cloud.push(lidOpen=False)
    await entry.runtime_data[0].async_refresh()
    cloud.read_error = BrezzaError("down")
    with pytest.raises(HomeAssistantError):
        await make(hass, bottle_id=1)
    assert cloud.started == []


async def test_double_press(hass, cloud, entry):
    results = await asyncio.gather(
        make(hass, bottle_id=1), make(hass, bottle_id=1), return_exceptions=True
    )
    assert sum(isinstance(r, ServiceValidationError) for r in results) == 1
    assert cloud.started == [1]


async def test_failed_start(hass, cloud, entry):
    cloud.start_error = BrezzaRejectedError("HTTP 400")
    with pytest.raises(HomeAssistantError):
        await make(hass, bottle_id=1)
    assert hass.states.get(STATUS).state == "ready"

    # No answer: it may be pouring, so a second try is blocked.
    cloud.start_error = BrezzaError("timeout")
    with pytest.raises(HomeAssistantError):
        await make(hass, bottle_id=1)
    with pytest.raises(ServiceValidationError):
        await make(hass, bottle_id=1)
    assert cloud.started == [1, 1]


async def test_full_bottle_until_removed(hass, cloud, entry):
    await make(hass, bottle_id=1)
    cloud.push(making=True)
    await settle(hass)
    assert hass.states.get(STATUS).state == "making_bottle"
    cloud.push(making=False)
    await settle(hass)
    assert hass.states.get(STATUS).state == "full_bottle"

    # Still known after a reload.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await settle(hass)
    with pytest.raises(ServiceValidationError):
        await make(hass, bottle_id=1)

    cloud.push(bottleMissing=True)
    cloud.push(bottleMissing=False)
    await settle(hass)
    assert hass.states.get(STATUS).state == "ready"

    # The history entry arrives late; the new bottle is still empty.
    cloud.log.insert(0, cloud.made(11, time.time() - 30))
    await make(hass, bottle_id=1)
    assert cloud.started == [1, 1]


async def test_bottle_made_while_not_watching(hass, cloud, entry):
    cloud.log.insert(0, cloud.made(11, time.time()))
    with pytest.raises(ServiceValidationError):
        await make(hass, bottle_id=1)
    assert cloud.started == []


async def test_old_update_is_ignored(hass, cloud, entry):
    machine = entry.runtime_data[0]

    def alerts(value):
        return {"state": {"reported": {"hardware": {"alerts": {"lowWater": value}}}}}

    cloud.update({"version": 9, **alerts(True)})
    cloud.update({"version": 8, **alerts(False)})
    assert machine.alert("lowWater") is True


async def test_selection_survives_restart(hass, cloud, entry):
    await choose(hass, bottle_size="6 oz", water_temperature="body")
    assert await hass.config_entries.async_reload(entry.entry_id)
    await settle(hass)
    assert hass.states.get("select.brezza_bottle_size").state == "6 oz"


async def test_sign_in_flow(hass, cloud, aioclient_mock):
    aioclient_mock.get(
        "https://info.babybrezzacloud.com",
        json={"api": "api.test", "websockets": "wss://ws.test"},
    )
    url = "https://api.test/authentication/login"
    form = {"email": "me@example.com", "password": "x"}
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    for status, error in ((400, "invalid_auth"), (500, "cannot_connect")):
        aioclient_mock.post(url, status=status, json={"message": "no"})
        flow = await hass.config_entries.flow.async_configure(flow["flow_id"], form)
        assert flow["errors"] == {"base": error}
        aioclient_mock.clear_requests()
        aioclient_mock.get(
            "https://info.babybrezzacloud.com",
            json={"api": "api.test", "websockets": "wss://ws.test"},
        )
    aioclient_mock.post(
        url, json={"token": "t", "refreshToken": "r", "email": "me@example.com"}
    )
    flow = await hass.config_entries.flow.async_configure(flow["flow_id"], form)
    assert flow["type"] == "create_entry"
    assert flow["data"] == {"refresh_token": "r"}


async def test_expired_sign_in_asks_again(hass, cloud, aioclient_mock):
    cloud.read_error = BrezzaAuthError("HTTP 401")
    entry = MockConfigEntry(
        domain=DOMAIN, title="me@example.com", data={"refresh_token": "old"}
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    (flow,) = hass.config_entries.flow.async_progress()
    cloud.read_error = None
    aioclient_mock.get(
        "https://info.babybrezzacloud.com",
        json={"api": "api.test", "websockets": "wss://ws.test"},
    )
    aioclient_mock.post(
        "https://api.test/authentication/login",
        json={"token": "t", "refreshToken": "new", "email": "me@example.com"},
    )
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"email": "me@example.com", "password": "x"}
    )
    await settle(hass)
    assert result["reason"] == "reauth_successful"
    assert entry.data["refresh_token"] == "new"
    assert entry.state is ConfigEntryState.LOADED


async def test_first_ever_bottle_made_while_not_watching(hass, cloud):
    cloud.log = []
    entry = MockConfigEntry(domain=DOMAIN, title="me", data={"refresh_token": "old"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await settle(hass)
    assert hass.states.get(STATUS).state == "ready"
    cloud.log = [cloud.made(1, time.time())]
    with pytest.raises(ServiceValidationError):
        await make(hass, bottle_id=1)
    assert cloud.started == []


@pytest.mark.parametrize("button", ["make", "refresh"])
async def test_rejected_sign_in_while_running(hass, cloud, entry, button):
    cloud.read_error = BrezzaAuthError("HTTP 401")
    with pytest.raises(HomeAssistantError):
        if button == "make":
            await make(hass, bottle_id=1)
        else:
            await hass.services.async_call(
                "button",
                "press",
                {"entity_id": "button.brezza_refresh_saved_bottles"},
                blocking=True,
            )
    await settle(hass)
    (flow,) = hass.config_entries.flow.async_progress()
    assert flow["context"]["source"] == "reauth"
    assert cloud.started == []
