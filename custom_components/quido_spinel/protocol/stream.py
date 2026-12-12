"""Bounded Spinel format 97 stream decoder.

A TCP read is not a frame: bytes arrive in arbitrary fragments, several frames may
share one read.  The decoder never keeps more than ``MAX_FRAME_BYTES`` of unparsed
data, rejects an implausible NUM before waiting for its payload, and resynchronises
to the next ``PRE FRM`` candidate after any defect.  Content of an invalid frame is
never returned.
"""

from __future__ import annotations

from .frame import FRM, HEADER_LEN, MIN_NUM, PRE, Frame, FrameError, decode_frame

MAX_FRAME_BYTES = 1024
_MARK = bytes([PRE, FRM])


class StreamDecoder:
    def __init__(self) -> None:
        self._buf = bytearray()
        self.discarded_bytes = 0
        self.invalid_frames = 0
        self.valid_frames = 0
        self.scan_steps = 0

    @property
    def buffered(self) -> int:
        return len(self._buf)

    @property
    def has_partial(self) -> bool:
        return bool(self._buf)

    def reset(self) -> None:
        self._buf.clear()

    def feed(self, data: bytes) -> list[Frame]:
        self._buf += data
        out: list[Frame] = []
        buf = self._buf
        while buf:
            self.scan_steps += 1
            start = buf.find(_MARK)
            if start < 0:
                # keep a trailing PRE that may be the first half of the marker
                keep = 1 if buf[-1] == PRE else 0
                self.discarded_bytes += len(buf) - keep
                self.scan_steps += len(buf)
                del buf[: len(buf) - keep]
                break
            if start:
                self.discarded_bytes += start
                self.scan_steps += start
                del buf[:start]
            if len(buf) < HEADER_LEN:
                break
            total = HEADER_LEN + ((buf[2] << 8) | buf[3])
            if total < HEADER_LEN + MIN_NUM or total > MAX_FRAME_BYTES:
                self.invalid_frames += 1
                self.discarded_bytes += 1
                del buf[:1]
                continue
            if len(buf) < total:
                break
            try:
                frame = decode_frame(bytes(buf[:total]))
            except FrameError:
                self.invalid_frames += 1
                self.discarded_bytes += 1
                del buf[:1]
                continue
            del buf[:total]
            self.valid_frames += 1
            out.append(frame)
        return out
