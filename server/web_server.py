import asyncio
import json
import logging
import os
from typing import Set
from aiohttp import web, WSMsgType

from core.lyric_engine import LyricEngine
from core.media_listener import MediaPlaybackState

logger = logging.getLogger("NeteaseLyrics.Server")


class WebServer:
    def __init__(self, engine: LyricEngine, host: str = "0.0.0.0", port: int = 21863, web_dir: str = "./web"):
        self.engine = engine
        self.host = host
        self.port = port
        self.web_dir = os.path.abspath(web_dir)
        self.app = web.Application()
        self.runner: web.AppRunner = None
        self.site: web.TCPSite = None
        self.active_websockets: Set[web.WebSocketResponse] = set()

        self._setup_routes()
        self.engine.add_listener(self._broadcast_to_websockets)

    def _setup_routes(self):
        # API routes
        self.app.router.add_get("/api/status", self.handle_get_status)
        self.app.router.add_get("/api/lyric/current", self.handle_get_current_lyric)
        self.app.router.add_get("/api/lyric/all", self.handle_get_all_lyrics)
        self.app.router.add_get("/api/lyric/lrc", self.handle_get_lrc)
        self.app.router.add_get("/api/health", self.handle_get_health)
        self.app.router.add_post("/api/offset", self.handle_set_offset)
        self.app.router.add_post("/api/seek", self.handle_seek)
        self.app.router.add_post("/api/manual_track", self.handle_set_manual_track)

        # WebSocket route
        self.app.router.add_get("/ws", self.handle_websocket)

        # Static files & Web UI
        if os.path.exists(self.web_dir):
            self.app.router.add_static("/static/", path=self.web_dir, name="static")
            self.app.router.add_get("/", self.handle_index)
            self.app.router.add_get("/index.html", self.handle_index)
            self.app.router.add_get("/style.css", self.handle_css)
            self.app.router.add_get("/app.js", self.handle_js)

    # --- CORS Helper ---
    def _json_response(self, data: dict, status: int = 200) -> web.Response:
        return web.json_response(
            data,
            status=status,
            headers={
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
                "Access-Control-Allow-Headers": "Content-Type"
            }
        )

    # --- HTTP Handlers ---
    async def handle_index(self, request: web.Request) -> web.FileResponse:
        index_file = os.path.join(self.web_dir, "index.html")
        if os.path.exists(index_file):
            return web.FileResponse(index_file)
        return web.Response(text="Web interface not found.", status=404)

    async def handle_css(self, request: web.Request) -> web.FileResponse:
        file_path = os.path.join(self.web_dir, "style.css")
        if os.path.exists(file_path):
            return web.FileResponse(file_path, headers={"Content-Type": "text/css; charset=utf-8"})
        return web.Response(text="/* not found */", status=404)

    async def handle_js(self, request: web.Request) -> web.FileResponse:
        file_path = os.path.join(self.web_dir, "app.js")
        if os.path.exists(file_path):
            return web.FileResponse(file_path, headers={"Content-Type": "application/javascript; charset=utf-8"})
        return web.Response(text="// not found", status=404)

    async def handle_get_status(self, request: web.Request) -> web.Response:
        state = self.engine.get_full_state()
        return self._json_response(state)

    async def handle_get_current_lyric(self, request: web.Request) -> web.Response:
        state = self.engine.get_full_state()
        return self._json_response({
            "status": state.get("status"),
            "track": state.get("track"),
            "position_ms": state.get("position_ms"),
            "current_line": state.get("current_line"),
            "is_prelude": state.get("is_prelude"),
            "is_ended": state.get("is_ended")
        })

    async def handle_get_all_lyrics(self, request: web.Request) -> web.Response:
        lyrics_data = self.engine.get_all_lyrics_data()
        return self._json_response(lyrics_data)

    async def handle_get_lrc(self, request: web.Request) -> web.Response:
        lyrics_data = self.engine.get_all_lyrics_data()
        raw_lrc = lyrics_data.get("raw_lrc", "")
        return web.Response(
            text=raw_lrc,
            content_type="text/plain",
            charset="utf-8",
            headers={"Access-Control-Allow-Origin": "*"}
        )

    async def handle_get_health(self, request: web.Request) -> web.Response:
        return self._json_response({
            "status": "healthy",
            "active_websockets": len(self.active_websockets),
            "engine_running": self.engine.is_running
        })

    async def handle_set_offset(self, request: web.Request) -> web.Response:
        try:
            data = await request.json()
            offset_ms = int(data.get("offset_ms", 0))
            self.engine.set_offset(offset_ms)
            return self._json_response({"success": True, "offset_ms": offset_ms})
        except Exception as e:
            return self._json_response({"success": False, "error": str(e)}, status=400)

    async def handle_seek(self, request: web.Request) -> web.Response:
        try:
            data = await request.json()
            if "position_ms" in data:
                pos = int(data["position_ms"])
                self.engine.seek(pos)
                return self._json_response({"success": True, "position_ms": pos})
            elif "delta_ms" in data:
                delta = int(data["delta_ms"])
                self.engine.seek_delta(delta)
                return self._json_response({"success": True, "delta_ms": delta})
            return self._json_response({"success": False, "error": "Missing position_ms or delta_ms"}, status=400)
        except Exception as e:
            return self._json_response({"success": False, "error": str(e)}, status=400)

    async def handle_set_manual_track(self, request: web.Request) -> web.Response:
        try:
            data = await request.json()
            if not data or data.get("clear"):
                self.engine.media_listener.set_manual_override(None)
                return self._json_response({"success": True, "message": "Manual override cleared"})

            state = MediaPlaybackState(
                app_id="manual",
                title=data.get("title", "测试歌曲"),
                artist=data.get("artist", "测试歌手"),
                album=data.get("album", "测试专辑"),
                status=data.get("status", "playing"),
                position_ms=int(data.get("position_ms", 0)),
                duration_ms=int(data.get("duration_ms", 200000)),
                last_updated=data.get("last_updated", 0.0)
            )
            self.engine.media_listener.set_manual_override(state)
            return self._json_response({"success": True, "track": state.to_dict()})
        except Exception as e:
            return self._json_response({"success": False, "error": str(e)}, status=400)

    # --- WebSocket Handler ---
    async def handle_websocket(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=15.0)
        await ws.prepare(request)

        self.active_websockets.add(ws)
        logger.info(f"WebSocket client connected (Total active: {len(self.active_websockets)})")

        try:
            # Send initial full state and full lyrics to newly connected client
            init_state = self.engine.get_full_state()
            all_lyrics = self.engine.get_all_lyrics_data()

            await ws.send_str(json.dumps({
                "type": "init",
                "state": init_state,
                "lyrics": all_lyrics
            }, ensure_ascii=False))

            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    try:
                        data = json.loads(msg.data)
                        action = data.get("action")
                        if action == "set_offset":
                            offset = int(data.get("offset_ms", 0))
                            self.engine.set_offset(offset)
                            await ws.send_str(json.dumps({"type": "offset_ack", "offset_ms": offset}))
                        elif action == "seek":
                            pos = int(data.get("position_ms", 0))
                            self.engine.seek(pos)
                        elif action == "seek_delta":
                            delta = int(data.get("delta_ms", 0))
                            self.engine.seek_delta(delta)
                        elif action == "get_lyrics":
                            await ws.send_str(json.dumps({
                                "type": "lyrics_data",
                                "data": self.engine.get_all_lyrics_data()
                            }, ensure_ascii=False))
                    except Exception as e:
                        logger.debug(f"Error handling client WS message: {e}")
                elif msg.type == WSMsgType.ERROR:
                    logger.debug(f"WebSocket connection closed with exception {ws.exception()}")

        finally:
            self.active_websockets.discard(ws)
            logger.info(f"WebSocket client disconnected (Total active: {len(self.active_websockets)})")

        return ws

    async def _broadcast_to_websockets(self, payload: dict):
        if not self.active_websockets:
            return

        msg_str = json.dumps(payload, ensure_ascii=False)
        closed_sockets = set()

        for ws in self.active_websockets:
            try:
                if not ws.closed:
                    await ws.send_str(msg_str)
                else:
                    closed_sockets.add(ws)
            except Exception:
                closed_sockets.add(ws)

        for ws in closed_sockets:
            self.active_websockets.discard(ws)

    async def start(self):
        self.runner = web.AppRunner(self.app)
        await self.runner.setup()
        self.site = web.TCPSite(self.runner, self.host, self.port)
        await self.site.start()
        logger.info(f"HTTP & WebSocket Server running at http://{self.host}:{self.port} (WebSocket: ws://{self.host}:{self.port}/ws)")

    async def stop(self):
        # Close all active websockets
        for ws in list(self.active_websockets):
            await ws.close()
        self.active_websockets.clear()

        if self.runner:
            await self.runner.cleanup()
        logger.info("Server stopped.")
