import asyncio
import datetime
import logging
import ctypes
from typing import Optional, Dict, Any, Tuple

logger = logging.getLogger("NeteaseLyrics.SMTC")

# Check if winsdk is available
HAS_WINSDK = False
try:
    from winsdk.windows.media.control import (
        GlobalSystemMediaTransportControlsSessionManager as SMTCManager,
        GlobalSystemMediaTransportControlsSessionPlaybackStatus as PlaybackStatus,
        GlobalSystemMediaTransportControlsSession as SMTCSession
    )
    HAS_WINSDK = True
except ImportError:
    try:
        from winrt.windows.media.control import (
            GlobalSystemMediaTransportControlsSessionManager as SMTCManager,
            GlobalSystemMediaTransportControlsSessionPlaybackStatus as PlaybackStatus,
            GlobalSystemMediaTransportControlsSession as SMTCSession
        )
        HAS_WINSDK = True
    except ImportError:
        logger.warning("winsdk / winrt Windows.Media.Control not installed. SMTC integration will use fallback.")


class MediaPlaybackState:
    def __init__(
        self,
        app_id: str = "",
        title: str = "",
        artist: str = "",
        album: str = "",
        status: str = "stopped",  # "playing", "paused", "stopped", "closed"
        position_ms: int = 0,
        duration_ms: int = 0,
        last_updated: float = 0.0
    ):
        self.app_id = app_id
        self.title = title
        self.artist = artist
        self.album = album
        self.status = status
        self.position_ms = position_ms
        self.duration_ms = duration_ms
        self.last_updated = last_updated

    def to_dict(self) -> Dict[str, Any]:
        return {
            "app_id": self.app_id,
            "title": self.title,
            "artist": self.artist,
            "album": self.album,
            "status": self.status,
            "position_ms": self.position_ms,
            "duration_ms": self.duration_ms,
            "last_updated": self.last_updated
        }

    def is_same_track(self, other: Optional["MediaPlaybackState"]) -> bool:
        if not other:
            return False
        return (
            self.title.strip().lower() == other.title.strip().lower() and
            self.artist.strip().lower() == other.artist.strip().lower()
        )


class MediaListener:
    def __init__(
        self,
        preferred_player: str = "cloudmusic.exe",
        allow_other_players: bool = True
    ):
        self.preferred_player = preferred_player.lower()
        self.allow_other_players = allow_other_players
        self.manager: Optional[Any] = None
        self.manual_override: Optional[MediaPlaybackState] = None

    async def init(self):
        if HAS_WINSDK:
            try:
                self.manager = await SMTCManager.request_async()
                logger.info("Windows SMTC Session Manager initialized successfully.")
            except Exception as e:
                logger.error(f"Failed to initialize SMTC Manager: {e}")
                self.manager = None

    def set_manual_override(self, state: Optional[MediaPlaybackState]):
        """For testing or manual mock input."""
        self.manual_override = state

    def _get_playback_info(self, session: Any) -> Any:
        if hasattr(session, "get_playback_info"):
            return session.get_playback_info()
        elif hasattr(session, "get_current_media_playback_info"):
            return session.get_current_media_playback_info()
        return None

    def _get_window_title_fallback(self) -> Optional[Tuple[str, str]]:
        """
        Fallback when SMTC is disabled or unavailable:
        Scans desktop windows for cloudmusic.exe and extracts 'Title - Artist'.
        """
        try:
            user32 = ctypes.windll.user32
            found_titles = []

            def check_title(title: str):
                if title and title != "网易云音乐" and " - " in title:
                    # Filter out browser tabs or system windows if needed
                    found_titles.append(title)

            def enum_desk_proc(hwnd, lParam):
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buff = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buff, length + 1)
                    check_title(buff.value)
                return True

            DESKENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_int, ctypes.c_int)
            hdesk = user32.OpenInputDesktop(0, False, 0x0100)
            if hdesk:
                user32.EnumDesktopWindows(hdesk, DESKENUMPROC(enum_desk_proc), 0)
                user32.CloseDesktop(hdesk)

            if not found_titles:
                user32.EnumWindows(DESKENUMPROC(enum_desk_proc), 0)

            if found_titles:
                raw = found_titles[0]
                parts = raw.split(" - ", 1)
                if len(parts) == 2:
                    return parts[0].strip(), parts[1].strip()
        except Exception as e:
            logger.debug(f"Window title fallback error: {e}")
        return None

    async def get_current_state(self) -> MediaPlaybackState:
        """
        Polls current SMTC session and computes real-time playback position.
        """
        if self.manual_override is not None:
            return self.manual_override

        if not self.manager:
            await self.init()

        if not self.manager:
            # Fallback to window title
            win_info = self._get_window_title_fallback()
            if win_info:
                title, artist = win_info
                return MediaPlaybackState(
                    app_id="cloudmusic.exe (window)",
                    title=title,
                    artist=artist,
                    status="playing",
                    position_ms=0,
                    duration_ms=0,
                    last_updated=datetime.datetime.now().timestamp()
                )
            return MediaPlaybackState(status="stopped")

        try:
            sessions = self.manager.get_sessions()
            if not sessions:
                # Try window title fallback
                win_info = self._get_window_title_fallback()
                if win_info:
                    title, artist = win_info
                    return MediaPlaybackState(
                        app_id="cloudmusic.exe (window)",
                        title=title,
                        artist=artist,
                        status="playing",
                        position_ms=0,
                        duration_ms=0,
                        last_updated=datetime.datetime.now().timestamp()
                    )
                return MediaPlaybackState(status="stopped")

            target_session = None

            # 1. Look for preferred player (cloudmusic.exe)
            for s in sessions:
                app_id = (s.source_app_user_model_id or "").lower()
                if self.preferred_player in app_id or "cloudmusic" in app_id or "netease" in app_id:
                    target_session = s
                    break

            # 2. If not found and allow_other_players, look for any playing session or current active session
            if not target_session and self.allow_other_players:
                current_session = self.manager.get_current_session()
                if current_session:
                    target_session = current_session
                else:
                    for s in sessions:
                        info = self._get_playback_info(s)
                        if info and info.playback_status == PlaybackStatus.PLAYING:
                            target_session = s
                            break
                    if not target_session and len(sessions) > 0:
                        target_session = sessions[0]

            if not target_session:
                return MediaPlaybackState(status="stopped")

            # Extract media properties
            app_id = target_session.source_app_user_model_id or "unknown"
            media_props = await target_session.try_get_media_properties_async()
            title = media_props.title if media_props else ""
            artist = media_props.artist if media_props else ""
            album = media_props.album_title if media_props else ""

            # Extract playback info
            playback_info = self._get_playback_info(target_session)
            status_enum = playback_info.playback_status if playback_info else PlaybackStatus.STOPPED

            status_str = "stopped"
            if status_enum == PlaybackStatus.PLAYING:
                status_str = "playing"
            elif status_enum == PlaybackStatus.PAUSED:
                status_str = "paused"
            elif status_enum == PlaybackStatus.STOPPED:
                status_str = "stopped"
            elif status_enum == PlaybackStatus.CLOSED:
                status_str = "closed"
            elif status_enum == PlaybackStatus.CHANGING:
                status_str = "changing"

            # Extract timeline properties
            timeline = target_session.get_timeline_properties()
            position_ms = 0
            duration_ms = 0
            now_ts = datetime.datetime.now(datetime.timezone.utc)

            if timeline:
                duration_td = timeline.end_time - timeline.start_time
                duration_ms = max(0, int(duration_td.total_seconds() * 1000))

                base_pos_td = timeline.position
                base_pos_ms = int(base_pos_td.total_seconds() * 1000)

                if status_str == "playing" and timeline.last_updated_time:
                    # Interpolate accurate millisecond position
                    last_updated_dt = timeline.last_updated_time
                    # Ensure timezone aware
                    if last_updated_dt.tzinfo is None:
                        last_updated_dt = last_updated_dt.replace(tzinfo=datetime.timezone.utc)
                    elapsed_seconds = (now_ts - last_updated_dt).total_seconds()
                    interpolated_ms = base_pos_ms + int(elapsed_seconds * 1000)
                    if duration_ms > 0:
                        position_ms = max(0, min(duration_ms, interpolated_ms))
                    else:
                        position_ms = max(0, interpolated_ms)
                else:
                    position_ms = max(0, base_pos_ms)

            return MediaPlaybackState(
                app_id=app_id,
                title=title,
                artist=artist,
                album=album,
                status=status_str,
                position_ms=position_ms,
                duration_ms=duration_ms,
                last_updated=now_ts.timestamp()
            )

        except Exception as e:
            logger.debug(f"Error polling SMTC state: {e}")
            return MediaPlaybackState(status="stopped")
