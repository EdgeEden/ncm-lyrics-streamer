import argparse
import asyncio
import json
import logging
import os
import signal
import sys

from core.lyric_engine import LyricEngine
from server.web_server import WebServer

# Configure Logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [%(name)s] %(message)s",
    datefmt="%H:%M:%S"
)
logger = logging.getLogger("NeteaseLyrics.Main")


def load_config(config_path: str = "config.json") -> dict:
    default_config = {
        "server": {
            "host": "0.0.0.0",
            "port": 21863
        },
        "engine": {
            "update_interval_ms": 50,
            "offset_ms": 0,
            "preferred_player": "cloudmusic.exe",
            "allow_other_players": True,
            "cache_lyrics": True
        }
    }
    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                user_config = json.load(f)
                default_config["server"].update(user_config.get("server", {}))
                default_config["engine"].update(user_config.get("engine", {}))
        except Exception as e:
            logger.warning(f"Failed to parse config.json, using defaults: {e}")
    return default_config


def print_banner(host: str, port: int):
    local_ip = "127.0.0.1"
    banner = f"""
========================================================================
  网易云音乐实时歌词推送服务 (NCM Real-Time Lyrics Server)
========================================================================
  [+] Web 歌词看板 & 控制台:  http://{local_ip}:{port}/
  [+] OBS 挂件透明模式:       http://{local_ip}:{port}/?obs=1
  [+] WebSocket 实时推送流:   ws://{local_ip}:{port}/ws
  [+] HTTP 当前句歌词 API:    http://{local_ip}:{port}/api/lyric/current
  [+] HTTP 全量歌词 API:      http://{local_ip}:{port}/api/lyric/all
  [+] HTTP 完整状态 API:      http://{local_ip}:{port}/api/status
------------------------------------------------------------------------
  [*] 监听模式: Windows SMTC (网易云音乐 cloudmusic.exe)
  [*] 提示: 请确保网易云音乐正在播放歌曲。若需要微调时间轴可在 Web 端调节。
========================================================================
"""
    print(banner)


async def main():
    parser = argparse.ArgumentParser(description="NetEase Cloud Music Real-Time Lyrics Server")
    parser.add_argument("--host", type=str, default=None, help="Server host (default from config: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=None, help="Server port (default from config: 21863)")
    parser.add_argument("--interval", type=int, default=None, help="Update interval in ms (default: 50)")
    parser.add_argument("--offset", type=int, default=None, help="Initial lyric offset in ms (default: 0)")
    parser.add_argument("--config", type=str, default="config.json", help="Path to config file")

    args = parser.parse_args()
    config = load_config(args.config)

    server_host = args.host or config["server"].get("host", "0.0.0.0")
    server_port = args.port or config["server"].get("port", 21863)
    interval_ms = args.interval or config["engine"].get("update_interval_ms", 50)
    offset_ms = args.offset or config["engine"].get("offset_ms", 0)
    preferred_player = config["engine"].get("preferred_player", "cloudmusic.exe")
    allow_other = config["engine"].get("allow_other_players", True)
    cache_lyrics = config["engine"].get("cache_lyrics", True)

    # Initialize Engine
    engine = LyricEngine(
        update_interval_ms=interval_ms,
        offset_ms=offset_ms,
        preferred_player=preferred_player,
        allow_other_players=allow_other,
        cache_lyrics=cache_lyrics
    )

    # Initialize Server
    script_dir = os.path.dirname(os.path.abspath(__file__))
    web_dir = os.path.join(script_dir, "web")
    server = WebServer(
        engine=engine,
        host=server_host,
        port=server_port,
        web_dir=web_dir
    )

    # Start Engine & Server
    await engine.start()
    await server.start()

    print_banner(server_host, server_port)

    # Keep running until signal / exit
    stop_event = asyncio.Event()

    def signal_handler():
        logger.info("Received termination signal. Shutting down...")
        stop_event.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, signal_handler)
        except NotImplementedError:
            # Signal handling on Windows
            pass

    try:
        await stop_event.wait()
    except (asyncio.CancelledError, KeyboardInterrupt):
        pass
    finally:
        await server.stop()
        await engine.stop()
        logger.info("Service cleanly exited.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
