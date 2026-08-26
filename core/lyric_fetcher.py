import asyncio
import json
import logging
import os
import urllib.parse
from typing import Optional, Dict, Any, List, Tuple
import aiohttp

from .lyric_parser import LyricParser, LyricLine

logger = logging.getLogger("NeteaseLyrics.Fetcher")

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Referer": "https://music.163.com/",
    "Origin": "https://music.163.com",
    "Cookie": "os=pc; appver=2.9.7;"
}


class LyricFetcher:
    def __init__(self, cache_dir: str = "./cache", use_disk_cache: bool = True):
        self.cache_dir = cache_dir
        self.use_disk_cache = use_disk_cache
        self.memory_cache: Dict[str, Dict[str, Any]] = {}
        self.session: Optional[aiohttp.ClientSession] = None

        if self.use_disk_cache and not os.path.exists(self.cache_dir):
            try:
                os.makedirs(self.cache_dir, exist_ok=True)
            except Exception as e:
                logger.warning(f"Failed to create cache directory: {e}")

    async def _get_session(self) -> aiohttp.ClientSession:
        if self.session is None or self.session.closed:
            timeout = aiohttp.ClientTimeout(total=8, connect=4)
            self.session = aiohttp.ClientSession(headers=DEFAULT_HEADERS, timeout=timeout)
        return self.session

    async def close(self):
        if self.session and not self.session.closed:
            await self.session.close()

    def _get_cache_key(self, title: str, artist: str) -> str:
        clean_title = "".join(c for c in title.lower() if c.isalnum())
        clean_artist = "".join(c for c in artist.lower() if c.isalnum())
        return f"{clean_title}_{clean_artist}"

    def _read_disk_cache(self, key: str) -> Optional[Dict[str, Any]]:
        if not self.use_disk_cache:
            return None
        file_path = os.path.join(self.cache_dir, f"{key}.json")
        if os.path.exists(file_path):
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                logger.debug(f"Failed to read disk cache for {key}: {e}")
        return None

    def _write_disk_cache(self, key: str, data: Dict[str, Any]):
        if not self.use_disk_cache:
            return
        file_path = os.path.join(self.cache_dir, f"{key}.json")
        try:
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.debug(f"Failed to write disk cache for {key}: {e}")

    async def search_song(self, title: str, artist: str = "") -> Optional[Dict[str, Any]]:
        """
        Searches NetEase Cloud Music for a song matching title and artist.
        Returns the best matching song dict or None.
        """
        session = await self._get_session()
        # Clean title (remove brackets / trailing info if noisy)
        query = f"{title} {artist}".strip()
        encoded_query = urllib.parse.quote(query)
        url = f"https://music.163.com/api/search/get/web?s={encoded_query}&type=1&offset=0&total=true&limit=5"

        try:
            async with session.get(url) as resp:
                if resp.status != 200:
                    logger.warning(f"Search API returned HTTP {resp.status} for query '{query}'")
                    return None
                data = await resp.json(content_type=None)
                songs = data.get("result", {}).get("songs", [])
                if not songs:
                    # Retry with title only if artist was specified
                    if artist:
                        encoded_title = urllib.parse.quote(title.strip())
                        retry_url = f"https://music.163.com/api/search/get/web?s={encoded_title}&type=1&offset=0&total=true&limit=5"
                        async with session.get(retry_url) as retry_resp:
                            if retry_resp.status == 200:
                                retry_data = await retry_resp.json(content_type=None)
                                songs = retry_data.get("result", {}).get("songs", [])

                if not songs:
                    logger.info(f"No songs found for '{query}'")
                    return None

                # Select best candidate
                best_song = songs[0]
                artists_list = [a.get("name", "") for a in best_song.get("artists", [])]
                album_info = best_song.get("album", {})

                return {
                    "id": best_song.get("id"),
                    "title": best_song.get("name", title),
                    "artist": " / ".join(artists_list) if artists_list else artist,
                    "album": album_info.get("name", ""),
                    "cover_url": album_info.get("picUrl", ""),
                    "duration_ms": best_song.get("duration", 0)
                }
        except Exception as e:
            logger.error(f"Error searching song '{query}': {e}")
            return None

    async def fetch_lyrics_by_id(self, song_id: int) -> Dict[str, Any]:
        """
        Fetches lyrics from NetEase Cloud Music lyric API.
        """
        session = await self._get_session()
        url = f"https://music.163.com/api/song/lyric?os=pc&id={song_id}&lv=-1&kv=-1&tv=-1&rv=-1&yv=1"

        try:
            async with session.get(url) as resp:
                if resp.status != 200:
                    logger.warning(f"Lyric API returned HTTP {resp.status} for song_id {song_id}")
                    return {}
                data = await resp.json(content_type=None)
                return {
                    "lrc": data.get("lrc", {}).get("lyric", ""),
                    "tlyric": data.get("tlyric", {}).get("lyric", ""),
                    "romalrc": data.get("romalrc", {}).get("lyric", ""),
                    "klyric": data.get("klyric", {}).get("lyric", ""),
                    "yrc": data.get("yrc", {}).get("lyric", "")
                }
        except Exception as e:
            logger.error(f"Error fetching lyrics for song_id {song_id}: {e}")
            return {}

    async def get_lyrics(self, title: str, artist: str = "") -> Tuple[Optional[Dict[str, Any]], List[LyricLine], str]:
        """
        High-level method to fetch and parse lyrics with multi-tier caching.
        Returns (track_info, parsed_lyric_lines, raw_lrc).
        """
        if not title:
            return None, [], ""

        cache_key = self._get_cache_key(title, artist)

        # 1. Check memory cache
        if cache_key in self.memory_cache:
            cached = self.memory_cache[cache_key]
            lines = [LyricLine(**item) for item in cached.get("lines", [])]
            return cached.get("track"), lines, cached.get("raw_lrc", "")

        # 2. Check disk cache
        disk_data = self._read_disk_cache(cache_key)
        if disk_data:
            self.memory_cache[cache_key] = disk_data
            lines = [LyricLine(**item) for item in disk_data.get("lines", [])]
            return disk_data.get("track"), lines, disk_data.get("raw_lrc", "")

        # 3. Search and Fetch
        track = await self.search_song(title, artist)
        if not track:
            return None, [], ""

        lyrics_raw = await self.fetch_lyrics_by_id(track["id"])
        lrc_text = lyrics_raw.get("lrc", "")
        tlyric_text = lyrics_raw.get("tlyric", "")
        romalrc_text = lyrics_raw.get("romalrc", "")

        parsed_lines = LyricParser.parse_full_lyrics(lrc_text, tlyric_text, romalrc_text)

        # Save to cache
        cache_payload = {
            "track": track,
            "raw_lrc": lrc_text,
            "raw_tlyric": tlyric_text,
            "raw_romalrc": romalrc_text,
            "lines": [line.to_dict() for line in parsed_lines]
        }
        self.memory_cache[cache_key] = cache_payload
        self._write_disk_cache(cache_key, cache_payload)

        return track, parsed_lines, lrc_text
