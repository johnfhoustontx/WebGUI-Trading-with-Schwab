"""The suite must not be able to open a real websocket either.

The tastytrade DXLink feed (``schwab-proxy/dxlink_feed.py``) connects with
``websockets.asyncio.client.connect``, imported at call time. Every proxy test
injects a fake ``connect``; the root conftest makes one that forgets raise
instead of opening a socket to tastytrade (or anywhere), and ``allow_network``
opens it for a test that starts its OWN local server, as for HTTP.
"""
import asyncio

import pytest

import conftest

ws_client = pytest.importorskip("websockets.asyncio.client")


def _connect(uri):
    async def go():
        ws = await ws_client.connect(uri, open_timeout=2)
        await ws.close()
        return "connected"
    return asyncio.run(go())


def test_a_websocket_connect_is_blocked():
    with pytest.raises(conftest.WebsocketBlockedInTest) as exc:
        _connect("wss://tasty-openapi-ws.dxfeed.com/realtime?token=sekrit")
    assert "allow_network" in str(exc.value)
    assert "sekrit" not in str(exc.value)


def test_the_error_is_an_os_error_the_feed_already_handles():
    assert issubclass(conftest.WebsocketBlockedInTest, OSError)


def test_the_dxlink_default_connect_is_blocked():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "schwab-proxy"))
    import dxlink_feed
    with pytest.raises(conftest.WebsocketBlockedInTest):
        asyncio.run(dxlink_feed._default_connect("wss://example.invalid/x"))


@pytest.mark.allow_network
def test_allow_network_opens_it_for_an_own_local_server():
    from websockets.asyncio.server import serve

    async def go():
        async def echo(ws):
            async for _ in ws:
                pass

        async with serve(echo, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            ws = await ws_client.connect(f"ws://127.0.0.1:{port}/", open_timeout=2)
            await ws.close()
            return "connected"

    assert asyncio.run(go()) == "connected"
