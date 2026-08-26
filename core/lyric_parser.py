import re
from typing import List, Dict, Any, Optional, Tuple


class LyricLine:
    def __init__(self, time_ms: int, text: str, translation: str = "", romaji: str = "", duration_ms: int = 3000):
        self.time_ms = time_ms
        self.text = text
        self.translation = translation
        self.romaji = romaji
        self.duration_ms = duration_ms

    def to_dict(self) -> Dict[str, Any]:
        return {
            "time_ms": self.time_ms,
            "text": self.text,
            "translation": self.translation,
            "romaji": self.romaji,
            "duration_ms": self.duration_ms
        }

    def __repr__(self) -> str:
        return f"<LyricLine [{self.time_ms}ms] {self.text}>"


class LyricParser:
    TIME_TAG_REGEX = re.compile(r"\[(\d{1,2}):(\d{1,2})(?:[.:](\d{1,3}))?\]")
    OFFSET_TAG_REGEX = re.compile(r"\[offset:\s*([+-]?\d+)\s*\]", re.IGNORECASE)

    @classmethod
    def parse_timestamp_ms(cls, minutes: str, seconds: str, milliseconds: Optional[str]) -> int:
        m = int(minutes)
        s = int(seconds)
        if not milliseconds:
            ms = 0
        elif len(milliseconds) == 1:
            ms = int(milliseconds) * 100
        elif len(milliseconds) == 2:
            ms = int(milliseconds) * 10
        elif len(milliseconds) >= 3:
            ms = int(milliseconds[:3])
        else:
            ms = 0
        return m * 60 * 1000 + s * 1000 + ms

    @classmethod
    def parse_raw_lrc(cls, lrc_content: str) -> Tuple[List[Dict[str, Any]], int]:
        """
        Parses raw LRC string into a list of {time_ms, text} entries and extracted offset.
        Handles multiple timestamps per line and metadata tags.
        """
        if not lrc_content:
            return [], 0

        offset_ms = 0
        lines = lrc_content.splitlines()
        parsed_entries: List[Dict[str, Any]] = []

        for line in lines:
            line = line.strip()
            if not line:
                continue

            # Check for offset tag
            offset_match = cls.OFFSET_TAG_REGEX.match(line)
            if offset_match:
                try:
                    offset_ms = int(offset_match.group(1))
                except ValueError:
                    pass
                continue

            # Find all timestamps on this line
            time_matches = list(cls.TIME_TAG_REGEX.finditer(line))
            if not time_matches:
                continue

            # The lyric text is whatever follows the last time tag
            last_match = time_matches[-1]
            text = line[last_match.end():].strip()

            for match in time_matches:
                t_ms = cls.parse_timestamp_ms(match.group(1), match.group(2), match.group(3))
                parsed_entries.append({
                    "time_ms": t_ms,
                    "text": text
                })

        # Apply offset and sort by time_ms
        for item in parsed_entries:
            item["time_ms"] = max(0, item["time_ms"] + offset_ms)

        parsed_entries.sort(key=lambda x: x["time_ms"])
        return parsed_entries, offset_ms

    @classmethod
    def parse_full_lyrics(
        cls,
        lrc_text: str,
        tlyric_text: str = "",
        romalrc_text: str = "",
        min_line_duration_ms: int = 1000,
        default_last_duration_ms: int = 4000
    ) -> List[LyricLine]:
        """
        Parses main LRC and merges translated and romaji lyrics by timestamp proximity.
        Computes accurate line durations.
        """
        main_entries, _ = cls.parse_raw_lrc(lrc_text)
        trans_entries, _ = cls.parse_raw_lrc(tlyric_text) if tlyric_text else ([], 0)
        roma_entries, _ = cls.parse_raw_lrc(romalrc_text) if romalrc_text else ([], 0)

        if not main_entries:
            return []

        # Filter out empty noise metadata lines at the beginning if text is blank
        # Keep lines that might just be instrumental breaks if surrounded by lyrics
        cleaned_main = []
        for item in main_entries:
            cleaned_main.append(item)

        if not cleaned_main:
            return []

        result_lines: List[LyricLine] = []

        # Function to find closest translation / roma line within tolerance (e.g. 500ms)
        def find_closest(entries: List[Dict[str, Any]], target_time: int, max_diff: int = 500) -> str:
            if not entries:
                return ""
            best_text = ""
            best_diff = max_diff + 1
            for e in entries:
                diff = abs(e["time_ms"] - target_time)
                if diff <= max_diff and diff < best_diff:
                    best_diff = diff
                    best_text = e["text"]
            return best_text

        for i, entry in enumerate(cleaned_main):
            t_ms = entry["time_ms"]
            text = entry["text"]

            # Calculate duration until next line
            if i < len(cleaned_main) - 1:
                next_t_ms = cleaned_main[i + 1]["time_ms"]
                duration = max(min_line_duration_ms, next_t_ms - t_ms)
            else:
                duration = default_last_duration_ms

            ttext = find_closest(trans_entries, t_ms)
            rtext = find_closest(roma_entries, t_ms)

            result_lines.append(LyricLine(
                time_ms=t_ms,
                text=text,
                translation=ttext,
                romaji=rtext,
                duration_ms=duration
            ))

        return result_lines

    @classmethod
    def match_sentence(
        cls,
        lyrics: List[LyricLine],
        current_time_ms: int,
        prev_count: int = 2,
        next_count: int = 3
    ) -> Dict[str, Any]:
        """
        Given the current playback time (in ms), finds the active sentence,
        calculates line progress (0.0 - 1.0), and extracts context sentences.
        """
        if not lyrics:
            return {
                "index": -1,
                "current_line": None,
                "line_progress": 0.0,
                "prev_lines": [],
                "next_lines": [],
                "is_prelude": True,
                "is_ended": False
            }

        total_lines = len(lyrics)

        # 1. Before the first lyric line (Prelude / Intro)
        if current_time_ms < lyrics[0].time_ms:
            first_line_time = lyrics[0].time_ms
            prelude_progress = min(1.0, max(0.0, current_time_ms / max(1, first_line_time)))
            return {
                "index": -1,
                "current_line": {
                    "index": -1,
                    "time_ms": 0,
                    "duration_ms": first_line_time,
                    "text": "♪ 前奏 ♪",
                    "translation": "",
                    "romaji": "",
                    "line_progress": prelude_progress
                },
                "line_progress": prelude_progress,
                "prev_lines": [],
                "next_lines": [
                    {**lyrics[i].to_dict(), "index": i}
                    for i in range(min(next_count, total_lines))
                ],
                "is_prelude": True,
                "is_ended": False
            }

        # 2. Binary search / scan to find active index
        # Active index is i where lyrics[i].time_ms <= current_time_ms < lyrics[i+1].time_ms
        active_idx = 0
        low = 0
        high = total_lines - 1

        while low <= high:
            mid = (low + high) // 2
            if lyrics[mid].time_ms <= current_time_ms:
                active_idx = mid
                low = mid + 1
            else:
                high = mid - 1

        current_item = lyrics[active_idx]
        elapsed_in_line = current_time_ms - current_item.time_ms
        line_progress = min(1.0, max(0.0, elapsed_in_line / max(1, current_item.duration_ms)))

        is_ended = (active_idx == total_lines - 1 and elapsed_in_line > current_item.duration_ms)

        # Context lines
        prev_start = max(0, active_idx - prev_count)
        prev_lines = [
            {**lyrics[i].to_dict(), "index": i}
            for i in range(prev_start, active_idx)
        ]

        next_end = min(total_lines, active_idx + 1 + next_count)
        next_lines = [
            {**lyrics[i].to_dict(), "index": i}
            for i in range(active_idx + 1, next_end)
        ]

        current_dict = {
            **current_item.to_dict(),
            "index": active_idx,
            "line_progress": line_progress
        }

        return {
            "index": active_idx,
            "current_line": current_dict,
            "line_progress": line_progress,
            "prev_lines": prev_lines,
            "next_lines": next_lines,
            "is_prelude": False,
            "is_ended": is_ended
        }
