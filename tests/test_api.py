"""Tests for the cloud client, over real HTTP and WebSocket on localhost."""

import asyncio

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer
import pytest

from custom_components.brezza.api import BrezzaClient, BrezzaError


@pytest.fixture
async def server(socket_enabled):
    calls = []
    valid = {"token": "t1"}

    async def refresh(request):
        calls.append(("refresh", (await request.json())["refreshToken"]))
        number = len(calls)
        valid["token"] = f"t{number}"
        return web.json_response(
            {"token": valid["token"], "refreshToken": f"r{number}"}
        )

    async def details(request):
        calls.append(("details", request.headers["Authorization"]))
        if request.headers["Authorization"] != valid["token"]:
            return web.Response(status=401)
        return web.json_response({"bottles": []})

    async def start(request):
        calls.append(("start", request.match_info["id"]))
        return web.Response(status=500)

    async def socket(request):
        if request.query["Authorization"] != valid["token"]:
            return web.Response(status=403)
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_str("not json")
        await ws.send_json({"subject": "other"})
        await ws.send_json({"subject": "shadow-update", "body": {"deviceId": "zzz"}})
        await ws.send_json(
            {"subject": "shadow-update", "body": {"deviceId": "abc", "n": 1}}
        )
        await ws.close(code=1001)
        return ws

    app = web.Application()
    app.router.add_post("/authentication/refresh", refresh)
    app.router.add_get("/devices/abc/details", details)
    app.router.add_put("/bottles/{id}/start", start)
    app.router.add_get("/ws", socket)
    test_server = TestServer(app)
    await test_server.start_server()
    async with aiohttp.ClientSession() as session:
        saved = []
        client = BrezzaClient(session, "r0", saved.append)
        client._api_url = str(test_server.make_url("")).rstrip("/")
        client._websocket_url = str(test_server.make_url("/ws"))
        yield client, calls, valid, saved
    await test_server.close()


async def test_token_renewal(server):
    client, calls, valid, saved = server
    await client.get_details("abc")
    valid["token"] = "changed"
    await asyncio.gather(client.get_details("abc"), client.get_details("abc"))
    assert [c for c in calls if c[0] == "refresh"] == [
        ("refresh", "r0"),
        ("refresh", "r1"),
    ]
    assert client.refresh_token == saved[-1]


async def test_start_is_sent_once(server):
    client, calls, _, _ = server
    await client.refresh()
    with pytest.raises(BrezzaError):
        await client.start_bottle(7)
    assert calls.count(("start", "7")) == 1


async def test_listen(server):
    client, _, valid, _ = server
    updates, connects = [], []
    await client.listen("abc", lambda: connects.append(1), updates.append)
    assert updates == [{"deviceId": "abc", "n": 1}]

    # An expired token is renewed, so the following attempt works.
    valid["token"] = "changed"
    with pytest.raises(BrezzaError):
        await client.listen("abc", lambda: connects.append(1), updates.append)
    await client.listen("abc", lambda: connects.append(1), updates.append)
    assert len(updates) == len(connects) == 2
