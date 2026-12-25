"""Stateful `<<<FILE:path>>>` stream parser for CraftiPy.

Consumes LLM token chunks and emits structured SSE-style events, handling
marker tags that are split arbitrarily across token boundaries.

The parser tolerates small model deviations in marker syntax:
  * any number of closing ``>`` characters (``<<<FILE:path>``, ``>>>``, …),
  * optional spaces around the path / before closing brackets,
  * newline-terminated markers (``<<<FILE:path\\n`` or ``<<<END_FILE\\n``).

The parser holds back trailing text that could be an incomplete marker so raw
marker text never leaks into `file_chunk` events.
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

FILE_PREFIX = "<<<FILE:"
END_PREFIX = "<<<END_FILE"


class FileStreamParser:
    """Stateful parser that consumes token chunks and emits StreamEvents.

    Markers (`<<<FILE:path>>>` and `<<<END_FILE>>>`) can be split across
    arbitrary chunk boundaries. The parser holds back text starting from the
    last potential marker prefix until it can be classified.
    """

    def __init__(self) -> None:
        self._buffer: str = ""
        self._current_file: str | None = None
        self.files: dict[str, str] = {}

    def reset(self) -> None:
        """Reset all parser state (used before a fallback stream attempt)."""
        self._buffer = ""
        self._current_file = None
        self.files = {}

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def strip_code_fences(content: str) -> str:
        """Strip a leading/trailing markdown code fence from full file content.

        Only safe on complete content — never apply per streaming chunk, since
        that would strip whitespace/newlines and corrupt the file.
        """
        lines = content.split("\n")

        # Strip leading blank lines, then a leading fence line (```lang)
        while lines and lines[0].strip() == "":
            lines.pop(0)
        if lines and lines[0].lstrip().startswith("```"):
            lines.pop(0)
            while lines and lines[0].strip() == "":
                lines.pop(0)

        # Strip trailing blank lines, then a trailing fence line (```)
        while lines and lines[-1].strip() == "":
            lines.pop()
        if lines and lines[-1].strip().endswith("```"):
            lines.pop()
            while lines and lines[-1].strip() == "":
                lines.pop()

        return "\n".join(lines)

    def _emit_content(
        self, events: list[StreamEvent], content: str
    ) -> None:
        """Emit raw content as a file_chunk if we're inside a file."""
        if not content:
            return
        if self._current_file is None:
            return
        self.files[self._current_file] = (
            self.files.get(self._current_file, "") + content
        )
        events.append(
            StreamEvent(
                event="file_chunk",
                data={"path": self._current_file, "chunk": content},
            )
        )

    @staticmethod
    def _match_marker(rest: str, final: bool):
        """Try to match a marker at the start of ``rest``.

        Returns one of:
          * ("complete", kind, path, consumed_len) where kind is "start"/"end"
          * ("incomplete",) — need more characters (held in buffer)
          * ("text",) — not a marker; treat leading text literally
        """
        if rest.startswith(FILE_PREFIX):
            after = rest[len(FILE_PREFIX):]
            i = 0
            while i < len(after) and after[i] in " \t":
                i += 1
            path_start = i
            while i < len(after) and after[i] not in " \t\r\n<>":
                i += 1

            if i == path_start:
                # No path characters yet
                if i >= len(after) and not final:
                    return ("incomplete",)
                return ("text",)

            path = after[path_start:i]

            if i >= len(after):
                if final:
                    return ("complete", "start", path, len(FILE_PREFIX) + i)
                return ("incomplete",)

            ch = after[i]
            if ch in " \t":
                while i < len(after) and after[i] in " \t":
                    i += 1
                if i >= len(after):
                    if final:
                        return ("complete", "start", path, len(FILE_PREFIX) + i)
                    return ("incomplete",)
                ch = after[i]

            if ch == ">":
                j = i
                while j < len(after) and after[j] == ">":
                    j += 1
                if j == len(after) and not final:
                    # Could be more `>` characters in the next chunk
                    return ("incomplete",)
                return ("complete", "start", path, len(FILE_PREFIX) + j)

            if ch in "\r\n":
                j = i
                if after[j] == "\r" and j + 1 < len(after) and after[j + 1] == "\n":
                    j += 2
                else:
                    j += 1
                if j == len(after) and not final:
                    return ("incomplete",)
                return ("complete", "start", path, len(FILE_PREFIX) + j)

            return ("text",)

        if rest.startswith(END_PREFIX):
            after = rest[len(END_PREFIX):]
            i = 0
            while i < len(after) and after[i] in " \t":
                i += 1

            if i >= len(after):
                if final:
                    return ("complete", "end", None, len(END_PREFIX) + i)
                return ("incomplete",)

            ch = after[i]
            if ch == ">":
                j = i
                while j < len(after) and after[j] == ">":
                    j += 1
                if j == len(after) and not final:
                    return ("incomplete",)
                return ("complete", "end", None, len(END_PREFIX) + j)

            if ch in "\r\n":
                j = i
                if after[j] == "\r" and j + 1 < len(after) and after[j + 1] == "\n":
                    j += 2
                else:
                    j += 1
                if j == len(after) and not final:
                    return ("incomplete",)
                return ("complete", "end", None, len(END_PREFIX) + j)

            return ("text",)

        if FILE_PREFIX.startswith(rest) or END_PREFIX.startswith(rest):
            if final:
                return ("text",)
            return ("incomplete",)

        return ("text",)

    def _process_marker(
        self, events: list[StreamEvent], kind: str, path: str | None
    ) -> None:
        if kind == "start":
            assert path is not None
            self._current_file = path
            self.files[path] = ""
            events.append(
                StreamEvent(event="file_start", data={"path": path})
            )
        else:
            if self._current_file is not None:
                events.append(
                    StreamEvent(
                        event="file_end", data={"path": self._current_file}
                    )
                )
            self._current_file = None

    def _scan(
        self, events: list[StreamEvent], text: str, final: bool = False
    ) -> str:
        """Consume ``text``, emitting events. Returns unconsumed remainder."""
        pos = 0
        n = len(text)

        while pos < n:
            idx = text.find("<<<", pos)
            if idx == -1:
                if not final and text.endswith("<<"):
                    emit_end = n - 2
                    if emit_end > pos:
                        self._emit_content(events, text[pos:emit_end])
                    return text[emit_end:]
                if not final and text.endswith("<"):
                    emit_end = n - 1
                    if emit_end > pos:
                        self._emit_content(events, text[pos:emit_end])
                    return text[emit_end:]
                self._emit_content(events, text[pos:])
                return ""

            if idx > pos:
                self._emit_content(events, text[pos:idx])
            pos = idx
            rest = text[pos:]

            outcome = self._match_marker(rest, final=final)
            if outcome[0] == "incomplete":
                return rest
            if outcome[0] == "text":
                # Not a marker — emit the three leading characters literally
                self._emit_content(events, "<<<")
                pos += 3
                continue

            _, kind, path, consumed = outcome
            self._process_marker(events, kind, path)
            pos += consumed

        return ""

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def feed(self, token_chunk: str) -> list[StreamEvent]:
        """Consume a token chunk and return a list of StreamEvents."""
        events: list[StreamEvent] = []
        combined = self._buffer + token_chunk
        self._buffer = ""
        remainder = self._scan(events, combined, final=False)
        if remainder:
            self._buffer = remainder
        return events

    def finalize(self) -> list[StreamEvent]:
        """Flush any remaining buffer, close an open file, and sanitize files.

        Does NOT emit a ``done`` event — the crafter emits the single ``done``
        event after theme injection + validation.
        """
        events: list[StreamEvent] = []

        if self._buffer:
            remainder = self._scan(events, self._buffer, final=True)
            if remainder:
                # Extremely defensive: never drop leftover content
                self._emit_content(events, remainder)
            self._buffer = ""

        # Close an open file if the stream was truncated
        if self._current_file is not None:
            events.append(
                StreamEvent(event="file_end", data={"path": self._current_file})
            )
            self._current_file = None

        # Sanitize complete file contents once (strip stray markdown fences)
        for path, content in list(self.files.items()):
            self.files[path] = self.strip_code_fences(content)

        return events
