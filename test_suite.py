import asyncio
import json
import logging
import sys
import aiohttp
import websockets

from core.lyric_parser import LyricParser, LyricLine
from core.lyric_fetcher import LyricFetcher
from core.lyric_engine import LyricEngine
from core.media_listener import MediaPlaybackState
from server.web_server import WebServer

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("Test")


async def test_lyric_parser():
    print("\n--- 1. Testing LyricParser ---")
    raw_lrc = """[00:00.00]晴天 - 周杰伦
[00:04.20]词：周杰伦 曲：周杰伦
[00:29.00]故事的小黄花
[00:32.50]从出生那年就飘着
[00:36.00]童年的荡秋千
[00:39.50]随记忆一直晃到现在
[00:43.00]Re So So Si Do Si La
[00:46.50]So La Si Si Si Si La Si La So
[00:50.00]吹着前奏望着天空
[00:53.50]我想起花瓣试着掉落
"""
    raw_trans = """[00:29.00]The little yellow flower of the story
[00:32.50]Has been floating since the year I was born
[00:36.00]The swing of childhood
"""

    lines = LyricParser.parse_full_lyrics(raw_lrc, raw_trans)
    assert len(lines) >= 8, f"Expected >= 8 lines, got {len(lines)}"
    assert lines[2].text == "故事的小黄花"
    assert lines[2].translation == "The little yellow flower of the story"
    assert lines[2].duration_ms == 3500  # 32500 - 29000 = 3500

    # Test with pure lyrics starting at 29000ms
    pure_lrc = """[00:29.00]故事的小黄花
[00:32.50]从出生那年就飘着
[00:36.00]童年的荡秋千
"""
    pure_lines = LyricParser.parse_full_lyrics(pure_lrc)
    match_prelude = LyricParser.match_sentence(pure_lines, 10000)
    assert match_prelude["is_prelude"] is True
    assert match_prelude["current_line"]["text"] == "♪ 前奏 ♪"

    # Test sentence matching at 0ms on lines with [00:00.00]
    match_0 = LyricParser.match_sentence(lines, 0)
    assert match_0["current_line"]["text"] == "晴天 - 周杰伦"

    # Test sentence matching at 30000ms (inside "故事的小黄花" which is 29000 - 32500)
    match_30 = LyricParser.match_sentence(lines, 30000)
    assert match_30["current_line"]["text"] == "故事的小黄花"
    assert 0.28 < match_30["line_progress"] < 0.29  # (30000-29000)/3500 = 0.2857

    # Test sentence matching at 33000ms (inside "从出生那年就飘着")
    match_33 = LyricParser.match_sentence(lines, 33000)
    assert match_33["current_line"]["text"] == "从出生那年就飘着"

    print("LyricParser tests passed successfully!")


async def test_lyric_fetcher():
    print("\n--- 2. Testing LyricFetcher with Real NetEase API ---")
    fetcher = LyricFetcher(cache_dir="./cache", use_disk_cache=True)
    try:
        track, lines, raw_lrc = await fetcher.get_lyrics("晴天", "周杰伦")
        if track:
            print(f"Successfully fetched track: {track['title']} by {track['artist']} (ID: {track['id']})")
            print(f"Parsed {len(lines)} lyric lines from NetEase API.")
            assert len(lines) > 0
            print("First lyric line:", lines[0].text)
        else:
            print("Warning: NetEase API search returned no songs (possibly network limitation).")
    finally:
        await fetcher.close()
    print("LyricFetcher tests completed!")


async def test_full_server_and_websocket():
    print("\n--- 3. Testing Engine, Server, REST & WebSocket Push ---")
    engine = LyricEngine(update_interval_ms=50, offset_ms=0, cache_lyrics=False)
    server = WebServer(engine=engine, host="127.0.0.1", port=21869, web_dir="./web")

    await engine.start()
    await server.start()

    try:
        # Inject mock song into engine
        engine.media_listener.set_manual_override(MediaPlaybackState(
            app_id="cloudmusic.exe",
            title="晴天",
            artist="周杰伦",
            album="叶惠美",
            status="playing",
            position_ms=30000,
            duration_ms=269000,
            last_updated=0.0
        ))

        # Give engine a moment to process track change and fetch lyrics
        await asyncio.sleep(1.5)

        # Test HTTP REST API
        async with aiohttp.ClientSession() as session:
            # 1. Health
            async with session.get("http://127.0.0.1:21869/api/health") as r:
                assert r.status == 200
                data = await r.json()
                assert data["status"] == "healthy"
                print("HTTP /api/health OK")

            # 2. Status
            async with session.get("http://127.0.0.1:21869/api/status") as r:
                assert r.status == 200
                data = await r.json()
                assert "晴天" in data["track"]["title"]
                print(f"HTTP /api/status OK: {data['track']['title']} - {data['current_line']['text'] if data.get('current_line') else 'N/A'}")

            # 3. Current Lyric
            async with session.get("http://127.0.0.1:21869/api/lyric/current") as r:
                assert r.status == 200
                data = await r.json()
                print(f"HTTP /api/lyric/current OK: {data.get('current_line')}")

            # 4. Web index.html
            async with session.get("http://127.0.0.1:21869/") as r:
                assert r.status == 200
                html_text = await r.text()
                assert "网易云音乐实时歌词推送看板" in html_text
                print("HTTP / (Web UI) OK")

        # Test WebSocket Connection & Stream
        uri = "ws://127.0.0.1:21869/ws"
        async with websockets.connect(uri) as ws:
            init_msg = await ws.recv()
            init_data = json.loads(init_msg)
            assert init_data["type"] == "init"
            print("WebSocket 'init' packet received OK!")

            # Receive 3 tick packets
            for i in range(3):
                tick_msg = await ws.recv()
                tick_data = json.loads(tick_msg)
                assert tick_data["type"] == "tick"
                print(f"WebSocket 'tick' {i+1} received: Pos={tick_data['position_ms']}ms, Line={tick_data.get('current_line', {}).get('text') if tick_data.get('current_line') else 'None'}")

        print("All WebSocket tests passed!")

    finally:
        await server.stop()
        await engine.stop()
        print("Server and Engine stopped cleanly.")


async def main():
    await test_lyric_parser()
    await test_lyric_fetcher()
    await test_full_server_and_websocket()
    print("\n=======================================================")
    print("  ALL VERIFICATION TESTS COMPLETED SUCCESSFULLY (PASS)")
    print("=======================================================\n")


if __name__ == "__main__":
    asyncio.run(main())
