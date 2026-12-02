"""Low-latency RTSP capture shared by inference and live preview consumers."""

from __future__ import annotations

import logging
import os
import threading
import time
from typing import Optional, Tuple

import cv2
import numpy as np


logger = logging.getLogger(__name__)


class RTSPFrameReader:
    """Continuously decodes RTSP input and exposes the newest frame to consumers."""

    _CAPTURE_OPTIONS = "rtsp_transport;tcp|fflags;nobuffer|flags;low_delay"
    _DISCARD_INITIAL_FRAMES = 10
    _STALL_TIMEOUT_SECONDS = 3.0
    _MAX_BACKOFF_SECONDS = 30.0
    _READ_TIMEOUT_MS = 1000
    _OPEN_TIMEOUT_MS = 5000

    def __init__(self, source: str, continuous: bool = False):
        if not source.startswith(("rtsp://", "rtsps://")):
            raise ValueError("RTSPFrameReader requires an rtsp:// or rtsps:// source")

        self.source = source
        self._continuous = continuous
        self._stop_event = threading.Event()
        self._condition = threading.Condition()
        self._read_lock = threading.Lock()
        self._thread = threading.Thread(
            target=self._capture_loop,
            name="rtsp-frame-reader",
            daemon=True,
        )
        self._latest_frame: Optional[np.ndarray] = None
        self._frame_sequence = 0
        self._request_sequence = 0
        self._completed_request_sequence = 0
        self._pending_request_sequence = 0
        self._last_request_valid = False
        self._last_error: Optional[str] = None
        self._metadata = {
            cv2.CAP_PROP_FRAME_WIDTH: 0.0,
            cv2.CAP_PROP_FRAME_HEIGHT: 0.0,
            cv2.CAP_PROP_FPS: 0.0,
            cv2.CAP_PROP_FRAME_COUNT: 0.0,
        }
        self._thread.start()

    @property
    def last_error(self) -> Optional[str]:
        with self._condition:
            return self._last_error

    @property
    def is_stopped(self) -> bool:
        return self._stop_event.is_set() or not self._thread.is_alive()

    def isOpened(self) -> bool:
        """Match the OpenCV capture method used by the pipeline."""
        return not self.is_stopped

    def get(self, property_id: int) -> float:
        with self._condition:
            return self._metadata.get(property_id, 0.0)

    def latest_frame(
        self,
        after_sequence: int = 0,
        timeout: float = 0.0,
    ) -> Optional[Tuple[int, np.ndarray]]:
        """Return a copy of the latest frame newer than `after_sequence`."""
        if after_sequence < 0 or timeout < 0:
            raise ValueError("sequence and timeout must be non-negative")

        deadline = time.monotonic() + timeout
        with self._condition:
            while self._frame_sequence <= after_sequence and not self.is_stopped:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._condition.wait(remaining)
            if self._latest_frame is None or self._frame_sequence <= after_sequence:
                return None
            return self._frame_sequence, self._latest_frame.copy()

    def read(self, timeout: float = 1.0) -> Tuple[bool, Optional[np.ndarray]]:
        """Return the newest grabbed frame, or fail when no new frame arrives in time."""
        if timeout < 0:
            raise ValueError("timeout must be non-negative")

        with self._read_lock:
            deadline = time.monotonic() + timeout
            with self._condition:
                if self.is_stopped:
                    return False, None

                self._request_sequence += 1
                request_id = self._request_sequence
                self._pending_request_sequence = request_id
                self._condition.notify_all()

                while self._completed_request_sequence < request_id and not self.is_stopped:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return False, None
                    self._condition.wait(remaining)

                if not self._last_request_valid or self._latest_frame is None:
                    return False, None
                return True, self._latest_frame.copy()

    def release(self) -> None:
        """Match the OpenCV capture method used by the pipeline."""
        self.stop()

    def stop(self, timeout: float = 10.0) -> None:
        """Stop the reader and let its owning thread release VideoCapture."""
        self._stop_event.set()
        with self._condition:
            self._condition.notify_all()
        if self._thread.is_alive():
            self._thread.join(timeout=max(0.0, timeout))
        if self._thread.is_alive():
            logger.warning("[RTSP] Reader thread did not stop within %.1f seconds", timeout)

    def _open_capture(self, transport: str = "tcp") -> cv2.VideoCapture:
        capture_options = self._CAPTURE_OPTIONS.replace("rtsp_transport;tcp", f"rtsp_transport;{transport}", 1)
        os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = capture_options
        params = []
        if hasattr(cv2, "CAP_PROP_OPEN_TIMEOUT_MSEC"):
            params.extend((cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, self._OPEN_TIMEOUT_MS))
        if hasattr(cv2, "CAP_PROP_READ_TIMEOUT_MSEC"):
            params.extend((cv2.CAP_PROP_READ_TIMEOUT_MSEC, self._READ_TIMEOUT_MS))

        if params:
            try:
                capture = cv2.VideoCapture(self.source, cv2.CAP_FFMPEG, params)
            except (cv2.error, TypeError):
                capture = cv2.VideoCapture(self.source, cv2.CAP_FFMPEG)
        else:
            capture = cv2.VideoCapture(self.source, cv2.CAP_FFMPEG)

        try:
            if not capture.set(cv2.CAP_PROP_BUFFERSIZE, 1):
                logger.debug("[RTSP] Capture backend did not accept CAP_PROP_BUFFERSIZE=1")
        except cv2.error:
            logger.debug("[RTSP] Capture backend rejected CAP_PROP_BUFFERSIZE=1")
        return capture

    def _capture_loop(self) -> None:
        backoff = 1.0
        transport = "tcp"
        while not self._stop_event.is_set():
            capture = None
            try:
                capture = self._open_capture(transport)
                if not capture.isOpened():
                    with self._condition:
                        self._last_error = f"RTSP {transport.upper()} connection failed"
                    logger.warning("[RTSP] %s connection failed; trying alternate transport", transport.upper())
                    self._wait_before_reconnect(backoff)
                    backoff = min(backoff * 2, self._MAX_BACKOFF_SECONDS)
                    transport = "udp" if transport == "tcp" else "tcp"
                    continue

                with self._condition:
                    self._last_error = None
                    self._metadata[cv2.CAP_PROP_FRAME_WIDTH] = capture.get(cv2.CAP_PROP_FRAME_WIDTH)
                    self._metadata[cv2.CAP_PROP_FRAME_HEIGHT] = capture.get(cv2.CAP_PROP_FRAME_HEIGHT)
                    self._metadata[cv2.CAP_PROP_FPS] = capture.get(cv2.CAP_PROP_FPS)
                    self._metadata[cv2.CAP_PROP_FRAME_COUNT] = capture.get(cv2.CAP_PROP_FRAME_COUNT)
                    self._condition.notify_all()

                connected_at = time.monotonic()
                frames_to_discard = self._DISCARD_INITIAL_FRAMES
                last_grab_at = time.monotonic()
                last_valid_frame_at = last_grab_at
                previous_position_ms = None
                timestamp_progress_at = last_grab_at
                timestamp_is_progressing = False
                reconnect = False

                while not self._stop_event.is_set():
                    if not capture.grab():
                        if time.monotonic() - last_grab_at >= self._STALL_TIMEOUT_SECONDS:
                            with self._condition:
                                self._last_error = f"No frames received over RTSP {transport.upper()}"
                            logger.warning(
                                "[RTSP] No frames received over %s for %.1f seconds; trying alternate transport",
                                transport.upper(),
                                self._STALL_TIMEOUT_SECONDS,
                            )
                            reconnect = True
                            break
                        self._stop_event.wait(0.01)
                        continue

                    now = time.monotonic()
                    last_grab_at = now
                    if now - connected_at >= 10.0:
                        backoff = 1.0
                    position_ms = capture.get(cv2.CAP_PROP_POS_MSEC)
                    if position_ms > 0:
                        if previous_position_ms is not None:
                            if position_ms > previous_position_ms:
                                timestamp_is_progressing = True
                                timestamp_progress_at = now
                            elif timestamp_is_progressing and now - timestamp_progress_at >= self._STALL_TIMEOUT_SECONDS:
                                with self._condition:
                                    self._last_error = f"RTSP {transport.upper()} stream timestamp stalled"
                                logger.warning("[RTSP] Stream timestamp stalled over %s; trying alternate transport", transport.upper())
                                reconnect = True
                                break
                        previous_position_ms = position_ms

                    if frames_to_discard:
                        frames_to_discard -= 1
                        continue

                    with self._condition:
                        request_id = self._pending_request_sequence
                        if request_id <= self._completed_request_sequence:
                            request_id = 0

                    if not self._continuous and not request_id:
                        continue

                    retrieved, frame = capture.retrieve()
                    valid_frame = (
                        retrieved
                        and frame is not None
                        and isinstance(frame, np.ndarray)
                        and frame.size > 0
                    )
                    with self._condition:
                        if valid_frame:
                            self._latest_frame = frame
                            self._frame_sequence += 1
                            self._metadata[cv2.CAP_PROP_FRAME_HEIGHT] = float(frame.shape[0])
                            self._metadata[cv2.CAP_PROP_FRAME_WIDTH] = float(frame.shape[1])
                            last_valid_frame_at = now
                            self._last_error = None
                        elif now - last_valid_frame_at >= self._STALL_TIMEOUT_SECONDS:
                            logger.warning("[RTSP] Empty frames persisted; reconnecting")
                            reconnect = True
                        request_id = self._pending_request_sequence
                        if request_id > self._completed_request_sequence:
                            self._last_request_valid = bool(valid_frame)
                            self._completed_request_sequence = request_id
                            if self._pending_request_sequence == request_id:
                                self._pending_request_sequence = 0
                        self._condition.notify_all()

                    if reconnect:
                        break
            except Exception as exc:
                with self._condition:
                    self._last_error = type(exc).__name__
                logger.warning("[RTSP] Capture failed (%s); reconnecting", type(exc).__name__)
            finally:
                if capture is not None:
                    capture.release()

            if not self._stop_event.is_set():
                transport = "udp" if transport == "tcp" else "tcp"
                self._wait_before_reconnect(backoff)
                backoff = min(backoff * 2, self._MAX_BACKOFF_SECONDS)

        with self._condition:
            self._condition.notify_all()

    def _wait_before_reconnect(self, backoff: float) -> None:
        self._stop_event.wait(backoff)
