import asyncio
import logging
import time
from typing import Optional, Dict, Any, List, Callable, Awaitable
from .media_listener import MediaListener, MediaPlaybackState
from .lyric_fetcher import LyricFetcher
from .lyric_parser import LyricLine, LyricParser

logger = logging.getLogger("NeteaseLyrics.Engine")


class LyricEngine:
    def __init__(
        self,
        update_interval_ms: int = 50,
        offset_ms: int = 0,
        preferred_player: str = "cloudmusic.exe",
        allow_other_players: bool = True,
        cache_lyrics: bool = True
    ):
        self.update_interval_ms = update_interval_ms
        self.offset_ms = offset_ms
        self.media_listener = MediaListener(
            preferred_player=preferred_player,
            allow_other_players=allow_other_players
        )
        self.lyric_fetcher = LyricFetcher(use_disk_cache=cache_lyrics)

        # Internal state
        self.current_media_state: Optional[MediaPlaybackState] = None
        self.current_track_info: Optional[Dict[str, Any]] = None
        self.current_lyrics: List[LyricLine] = []
        self.current_raw_lrc: str = ""
        self.last_matched_sentence: Optional[Dict[str, Any]] = None
        self.is_running = False
        self._loop_task: Optional[asyncio.Task] = None

        # Self-driven precision clock for players without SMTC timeline (e.g. NetEase Cloud Music)
        self._clock_base_ms: int = 0
        self._clock_start_perf: float = time.perf_counter()
        self._last_playback_status: str = "stopped"
        self._smtc_has_valid_timeline: bool = False

        # Listeners / callbacks for broadcasting
        self.callbacks: List[Callable[[Dict[str, Any]], Awaitable[None]]] = []

    def add_listener(self, callback: Callable[[Dict[str, Any]], Awaitable[None]]):
        if callback not in self.callbacks:
            self.callbacks.append(callback)

    def remove_listener(self, callback: Callable[[Dict[str, Any]], Awaitable[None]]):
        if callback in self.callbacks:
            self.callbacks.remove(callback)

    def set_offset(self, offset_ms: int):
        self.offset_ms = offset_ms
        logger.info(f"Lyric offset adjusted to {offset_ms}ms")

    def seek(self, position_ms: int):
        """Manually seeks the current playback position."""
        target_pos = max(0, position_ms)
        self._clock_base_ms = target_pos
        self._clock_start_perf = time.perf_counter()
        if self.current_media_state:
            self.current_media_state.position_ms = target_pos
        logger.info(f"Playback position seeked to {target_pos}ms")

    def seek_delta(self, delta_ms: int):
        """Relative seek (e.g. +3000ms or -3000ms)."""
        current = self.current_media_state.position_ms if self.current_media_state else self._clock_base_ms
        self.seek(current + delta_ms)

    async def start(self):
        if self.is_running:
            return
        self.is_running = True
        await self.media_listener.init()
        self._loop_task = asyncio.create_task(self._main_loop())
        logger.info(f"LyricEngine started with {self.update_interval_ms}ms refresh rate.")

    async def stop(self):
        self.is_running = False
        if self._loop_task:
            self._loop_task.cancel()
            try:
                await self._loop_task
            except asyncio.CancelledError:
                pass
        await self.lyric_fetcher.close()
        logger.info("LyricEngine stopped.")

    async def _handle_track_change(self, new_media: MediaPlaybackState):
        logger.info(f"Track changed: '{new_media.title}' by '{new_media.artist}'")
        self.current_lyrics = []
        self.current_raw_lrc = ""
        self.current_track_info = None

        # Reset self-driven clock on track switch
        self._clock_base_ms = 0
        self._clock_start_perf = time.perf_counter()
        self._last_playback_status = new_media.status
        self._smtc_has_valid_timeline = False

        if not new_media.title:
            return

        track_info, parsed_lines, raw_lrc = await self.lyric_fetcher.get_lyrics(
            new_media.title,
            new_media.artist
        )

        if track_info:
            self.current_track_info = {
                **track_info,
                "album": track_info.get("album") or new_media.album,
                "duration_ms": track_info.get("duration_ms", 0) or new_media.duration_ms
            }
        else:
            self.current_track_info = {
                "id": 0,
                "title": new_media.title,
                "artist": new_media.artist,
                "album": new_media.album,
                "cover_url": "",
                "duration_ms": new_media.duration_ms
            }

        self.current_lyrics = parsed_lines
        self.current_raw_lrc = raw_lrc
        logger.info(f"Loaded {len(parsed_lines)} lyric lines for '{new_media.title}'")

        # Broadcast track_change event
        change_payload = {
            "type": "track_change",
            "track": self.current_track_info,
            "lyrics_count": len(parsed_lines)
        }
        await self._broadcast(change_payload)

    async def _main_loop(self):
        prev_state: Optional[MediaPlaybackState] = None

        while self.is_running:
            try:
                media_state = await self.media_listener.get_current_state()

                # Check if song changed
                if prev_state is None or not media_state.is_same_track(prev_state):
                    if media_state.title:
                        await self._handle_track_change(media_state)
                    else:
                        self.current_track_info = None
                        self.current_lyrics = []
                        self.current_raw_lrc = ""

                prev_state = media_state

                # Resolve duration
                track_duration = 0
                if self.current_track_info:
                    track_duration = self.current_track_info.get("duration_ms", 0)
                if not track_duration and media_state.duration_ms > 0:
                    track_duration = media_state.duration_ms

                # Check if SMTC has a working timeline
                if media_state.duration_ms > 0 and media_state.position_ms > 0:
                    self._smtc_has_valid_timeline = True

                # Self-driven precision timeline clock (solves NetEase SMTC missing timeline issue)
                if not self._smtc_has_valid_timeline:
                    if media_state.status == "playing":
                        if self._last_playback_status != "playing":
                            # Resumed or started playing
                            self._clock_start_perf = time.perf_counter()
                        elapsed_ms = int((time.perf_counter() - self._clock_start_perf) * 1000)
                        pos = self._clock_base_ms + elapsed_ms
                        if track_duration > 0:
                            pos = min(track_duration, pos)
                        media_state.position_ms = max(0, pos)
                        media_state.duration_ms = track_duration
                    elif media_state.status == "paused":
                        if self._last_playback_status == "playing":
                            # Just transitioned to paused -> freeze elapsed
                            elapsed_ms = int((time.perf_counter() - self._clock_start_perf) * 1000)
                            self._clock_base_ms = self._clock_base_ms + elapsed_ms
                            if track_duration > 0:
                                self._clock_base_ms = min(track_duration, self._clock_base_ms)
                        media_state.position_ms = max(0, self._clock_base_ms)
                        media_state.duration_ms = track_duration
                    elif media_state.status == "stopped":
                        self._clock_base_ms = 0
                        self._clock_start_perf = time.perf_counter()
                        media_state.position_ms = 0
                        media_state.duration_ms = track_duration

                self._last_playback_status = media_state.status
                self.current_media_state = media_state

                # Match sentence with offset
                adjusted_position_ms = max(0, media_state.position_ms + self.offset_ms)
                matched = LyricParser.match_sentence(
                    self.current_lyrics,
                    adjusted_position_ms,
                    prev_count=2,
                    next_count=3
                )
                self.last_matched_sentence = matched

                # Build full tick snapshot
                tick_payload = self.get_full_state()

                # Broadcast tick
                await self._broadcast(tick_payload)

            except Exception as e:
                logger.error(f"Error in LyricEngine main loop: {e}", exc_info=True)

            await asyncio.sleep(self.update_interval_ms / 1000.0)

    async def _broadcast(self, payload: Dict[str, Any]):
        for callback in list(self.callbacks):
            try:
                await callback(payload)
            except Exception as e:
                logger.debug(f"Broadcast callback error: {e}")

    def get_full_state(self) -> Dict[str, Any]:
        """
        Returns a complete state snapshot suitable for REST API and initial WebSocket handshake.
        """
        media = self.current_media_state or MediaPlaybackState()
        matched = self.last_matched_sentence or {
            "index": -1,
            "current_line": None,
            "line_progress": 0.0,
            "prev_lines": [],
            "next_lines": [],
            "is_prelude": True,
            "is_ended": False
        }

        progress = 0.0
        if media.duration_ms > 0:
            progress = min(1.0, max(0.0, media.position_ms / media.duration_ms))

        return {
            "type": "tick",
            "status": media.status,
            "app_id": media.app_id,
            "track": self.current_track_info or {
                "id": 0,
                "title": media.title,
                "artist": media.artist,
                "album": media.album,
                "cover_url": "",
                "duration_ms": media.duration_ms
            },
            "position_ms": media.position_ms,
            "offset_ms": self.offset_ms,
            "adjusted_position_ms": max(0, media.position_ms + self.offset_ms),
            "duration_ms": media.duration_ms,
            "progress": round(progress, 4),
            "current_line": matched.get("current_line"),
            "prev_lines": matched.get("prev_lines", []),
            "next_lines": matched.get("next_lines", []),
            "is_prelude": matched.get("is_prelude", False),
            "is_ended": matched.get("is_ended", False),
            "has_lyrics": len(self.current_lyrics) > 0
        }

    def get_all_lyrics_data(self) -> Dict[str, Any]:
        return {
            "track": self.current_track_info,
            "total_lines": len(self.current_lyrics),
            "lines": [line.to_dict() for line in self.current_lyrics],
            "raw_lrc": self.current_raw_lrc
        }
