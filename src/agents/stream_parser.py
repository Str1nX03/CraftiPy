"""Stateful `<<<FILE:path>>>` stream parser for CraftiPy.

Consumes LLM token chunks and emits structured SSE-style events, handling
marker tags that are split arbitrarily across token boundaries.

The parser holds back text starting from the last `<<<` sequence if it could
be the beginning of an incomplete marker, so raw marker text never leaks into
`file_chunk` events.
"""

from dataclasses import dataclass
from typing import Literal


StreamEventType = Literal[
    "file_start", "file_chunk", "file_end", "status", "error", "done"
]


@dataclass
class StreamEvent:
    """A single streaming event."""

    event: StreamEventType
    data: dict


START_MARKER = "<<<FILE:"
END_MARKER = "<<<END_FILE>>>"

TRIPLE = "<<<"


@dataclass
class _Marker:
    start: int
    end: int
    kind: str  # "start" or "end"
    path: str | None


class FileStreamParser:
    """Stateful parser that consumes token chunks and emits StreamEvents.

    Markers (`<<<FILE:path>>>` and `<<<END_FILE>>>`) can be split across
    arbitrary chunk boundaries. The parser holds back text starting from the
    last `<<<` if it could be the beginning of an incomplete marker.
    """

    def __init__(self) -> None:
        self._buffer: str = ""
        self._current_file: str | None = None
        self.files: dict[str, str] = {}

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _find_markers(self, text: str) -> list[_Marker]:
        """Find all complete markers in `text`."""
        markers: list[_Marker] = []
        i = 0
        while i < len(text):
            if text.startswith(START_MARKER, i):
                end = text.find(">>>", i + len(START_MARKER))
                if end != -1:
                    path = text[i + len(START_MARKER) : end]
                    markers.append(
                        _Marker(i, end + 3, "start", path)
                    )
                    i = end + 3
                    continue
            if text.startswith(END_MARKER, i):
                markers.append(
                    _Marker(i, i + len(END_MARKER), "end", None)
                )
                i += len(END_MARKER)
                continue
            i += 1
        return markers

    @staticmethod
    def _strip_code_fences(content: str) -> str:
        """Strip leading/trailing markdown code fences from file content."""
        lines = content.split("\n")
        # Remove leading empty lines
        while lines and lines[0].strip() == "":
            lines.pop(0)
        # Strip opening fence line
        if lines and lines[0].strip().startswith("```"):
            lines.pop(0)
        # Remove trailing empty lines
        while lines and lines[-1].strip() == "":
            lines.pop()
        # Strip closing fence line
        if lines and lines[-1].strip().endswith("```"):
            lines.pop()
        return "\n".join(lines)

    def _emit_content(
        self, events: list[StreamEvent], content: str
    ) -> None:
        """Emit content as a file_chunk if we're inside a file."""
        if not content:
            return
        if self._current_file is None:
            return
        cleaned = self._strip_code_fences(content)
        if not cleaned:
            return
        self.files[self._current_file] = (
            self.files.get(self._current_file, "") + cleaned
        )
        events.append(
            StreamEvent(
                event="file_chunk",
                data={"path": self._current_file, "chunk": cleaned},
            )
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def feed(self, token_chunk: str) -> list[StreamEvent]:
        """Consume a token chunk and return a list of StreamEvents."""
        events: list[StreamEvent] = []

        combined = self._buffer + token_chunk
        self._buffer = ""

        markers = self._find_markers(combined)

        pos = 0
        for marker in markers:
            # Content before this marker
            if marker.start > pos:
                self._emit_content(events, combined[pos : marker.start])

            if marker.kind == "start":
                self._current_file = marker.path
                self.files[marker.path] = ""
                events.append(
                    StreamEvent(event="file_start", data={"path": marker.path})
                )
            else:  # "end"
                if self._current_file is not None:
                    events.append(
                        StreamEvent(
                            event="file_end", data={"path": self._current_file}
                        )
                    )
                self._current_file = None

            pos = marker.end

        # Remaining text after the last marker
        if pos < len(combined):
            remaining = combined[pos:]
            self._handle_remaining(events, remaining)

        return events

    def _handle_remaining(
        self, events: list[StreamEvent], remaining: str
    ) -> None:
        """Decide whether to emit `remaining` as content or hold it back.

        Finds the earliest position in `remaining` from which a marker
        (`<<<FILE:` or `<<<END_FILE>>>`) could start. Holds back from that
        position onward; emits everything before it as content.
        """
        hold_from: int | None = None

        # Scan for `<` positions and check if text from there could start a marker
        search_from = 0
        while True:
            lt_pos = remaining.find("<", search_from)
            if lt_pos == -1:
                break
            potential = remaining[lt_pos:]
            if self._could_start_marker(potential):
                hold_from = lt_pos
                break
            search_from = lt_pos + 1

        if hold_from is not None:
            if hold_from > 0:
                self._emit_content(events, remaining[:hold_from])
            self._buffer = remaining[hold_from:]
        else:
            self._emit_content(events, remaining)

    @staticmethod
    def _could_start_marker(text: str) -> bool:
        """Return True if `text` could be the start of an incomplete marker."""
        return (
            text.startswith(START_MARKER)
            or text.startswith(END_MARKER)
            or START_MARKER.startswith(text)
            or END_MARKER.startswith(text)
        )

    def finalize(self) -> list[StreamEvent]:
        """Flush any remaining buffer and close an open file cleanly."""
        events: list[StreamEvent] = []

        # Flush remaining buffer as content for the current file
        if self._buffer and self._current_file is not None:
            cleaned = self._strip_code_fences(self._buffer)
            if cleaned:
                self.files[self._current_file] = (
                    self.files.get(self._current_file, "") + cleaned
                )
                events.append(
                    StreamEvent(
                        event="file_chunk",
                        data={"path": self._current_file, "chunk": cleaned},
                    )
                )
        self._buffer = ""

        # Close an open file if the stream was truncated
        if self._current_file is not None:
            events.append(
                StreamEvent(event="file_end", data={"path": self._current_file})
            )
            self._current_file = None

        events.append(StreamEvent(event="done", data={}))
        return events
