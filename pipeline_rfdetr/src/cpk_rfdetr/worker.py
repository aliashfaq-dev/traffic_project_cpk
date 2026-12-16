"""RTSP worker: sample frames (drop, never queue), detect/track, collect
best crops + plate reads per track, emit ONE deduped event per track.

Run:  python -m cpk_rfdetr.worker            (env-configured, see .env.example)
Camera source: CPK_CAMERA_RTSP_URL, else cameras.rtsp_url from DATABASE_URL
for CPK_CAMERA_ID.  Inference runs here (worker host), never on Vercel.
"""
from __future__ import annotations

import logging
import signal
import time
import uuid
from datetime import datetime, timezone

from .classifier import TimmClassifier, combine_votes
from .config import Config, mask_url
from .detectors import ByteTracker, PlateDetector, PlateOCR, VehicleDetector
from .events import TrackState, build_event, finalize_plate
from .storage import EventWriter, SnapshotStore

log = logging.getLogger("cpk_rfdetr.worker")


def resolve_rtsp_url(cfg: Config) -> str:
    if cfg.rtsp_url:
        return cfg.rtsp_url
    import psycopg
    with psycopg.connect(cfg.database_url) as conn, conn.cursor() as cur:
        cur.execute("SELECT rtsp_url FROM cameras WHERE camera_id=%s AND enabled",
                    (cfg.camera_id,))
        row = cur.fetchone()
    if not row or not row[0]:
        raise SystemExit(f"camera {cfg.camera_id} not found/enabled in DB and "
                         "CPK_CAMERA_RTSP_URL is not set")
    return row[0]


class Worker:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.stop = False
        self.detector = VehicleDetector(cfg.vehicle_checkpoint, cfg.vehicle_conf)
        self.plate_detector = PlateDetector(cfg.plate_checkpoint, cfg.plate_conf)
        self.ocr = PlateOCR(cfg.plate_ocr_model, cfg.plate_ocr_onnx,
                            cfg.plate_ocr_config, cfg.device)
        self.classifier = TimmClassifier(cfg.classifier_checkpoint, cfg.device) \
            if cfg.classifier_checkpoint else None
        if not self.detector.fine_tuned:
            log.warning("vehicle detector: COCO fallback (no rickshaw/pickup/van "
                        "classes) — fine-tune for Karachi accuracy")
        if not self.plate_detector.fine_tuned:
            log.warning("plate detector: no fine-tuned checkpoint — plate reads "
                        "will be poor/none until CPK_PLATE_CHECKPOINT is set")
        if self.classifier is None:
            log.warning("classifier: no checkpoint — make/model/colour left "
                        "pending for pipeline_2")
        self.tracker = ByteTracker(cfg.lost_track_buffer, cfg.vehicle_conf)
        self.store = SnapshotStore(cfg.snapshot_dir, cfg.s3_bucket,
                                   cfg.s3_endpoint_url, cfg.s3_region)
        self.writer = EventWriter(cfg.database_url, cfg.dry_run)
        self.run_id = uuid.uuid4().hex[:16]
        self.tracks: dict[int, TrackState] = {}
        self.frames = self.events = 0

    # -- per-frame ---------------------------------------------------------
    def process_frame(self, frame_rgb, now: datetime) -> None:
        cfg = self.cfg
        detections = self.detector.predict(frame_rgb)
        tracked = self.tracker.update(detections, now.timestamp())
        if getattr(self, "on_tracked", None):
            self.on_tracked(frame_rgb, tracked)
        for track_id, det in tracked:
            if track_id < 0:
                continue
            track = self.tracks.get(track_id)
            if track is None:
                track = TrackState(cfg.camera_id, track_id, now, now)
                self.tracks[track_id] = track
            x1, y1, x2, y2 = (int(v) for v in det.box)
            fh, fw = frame_rgb.shape[:2]
            x1, y1 = max(0, x1), max(0, y1)
            x2, y2 = min(fw, x2), min(fh, y2)
            if x2 - x1 < 24 or y2 - y1 < 24:
                continue
            crop = frame_rgb[y1:y2, x1:x2]
            brightness = float(crop.mean())
            obs = track.observe(now, det.fine_type, det.confidence,
                                (x1, y1, x2, y2), frame_rgb.shape, crop=crop,
                                brightness=brightness,
                                max_crops=cfg.max_crops_per_track)
            # Classify only good crops; voting later uses quality weights.
            if self.classifier is not None and obs.quality >= 0.25:
                try:
                    obs.classifier_probs = self.classifier.predict_crop(crop)
                except Exception as exc:
                    log.warning("classifier failed on crop: %s", exc)
            # Plate stage on the vehicle crop.
            try:
                for plate_det in self.plate_detector.predict_crop(crop):
                    track.plate_detected = True
                    px1, py1, px2, py2 = (int(v) for v in plate_det.box)
                    plate_crop = crop[max(0, py1):py2, max(0, px1):px2]
                    if plate_crop.size == 0:
                        continue
                    candidate = self.ocr.read(plate_crop, px2 - px1,
                                              plate_det.confidence)
                    if candidate:
                        track.plate_candidates.append(candidate)
                        if track.plate_snapshot is None:
                            track.plate_snapshot = plate_crop
            except Exception as exc:
                log.warning("plate stage failed: %s", exc)
        self._finalize_stale(now)

    def _finalize_stale(self, now: datetime) -> None:
        stale = [tid for tid, t in self.tracks.items()
                 if (now - t.last_seen_at).total_seconds() > self.cfg.track_timeout_s]
        for tid in stale:
            self._emit(self.tracks.pop(tid))

    def flush(self) -> None:
        for track in list(self.tracks.values()):
            self._emit(track)
        self.tracks.clear()

    def _emit(self, track: TrackState) -> None:
        cfg = self.cfg
        if track.frames < cfg.min_track_frames or track.best_snapshot is None:
            return
        plate = finalize_plate(track, cfg.plate_min_conf, cfg.min_plate_width_px)
        attributes = None
        if self.classifier is not None:
            crops = [c for c in track.crops if c.classifier_probs]
            night = bool(crops) and sum(c.brightness for c in crops) / len(crops) < 70
            attributes = combine_votes(
                [c.classifier_probs for c in crops],
                [max(c.quality, 0.05) for c in crops],
                thresholds={
                    "make": cfg.make_min_conf, "model": cfg.model_min_conf,
                    "type": cfg.type_min_conf,
                    "colour": cfg.colour_night_min_conf if night else cfg.colour_min_conf,
                },
                min_margin=cfg.min_margin,
                detector_fine_type=track.detector_fine_type)
        event_id_hint = f"{track.camera_id}_{track.track_id}"
        vehicle_name, vehicle_key = self.store.save_jpeg(
            track.best_snapshot, f"vehicle_{event_id_hint}.jpg")
        plate_name = plate_key = None
        if track.plate_snapshot is not None:
            plate_name, plate_key = self.store.save_jpeg(
                track.plate_snapshot, f"plate_{event_id_hint}.jpg")
        event = build_event(
            track, attributes, plate, vehicle_name, plate_name,
            self.store.storage_kind,
            cfg.s3_bucket if vehicle_key else None, vehicle_key, plate_key,
            self.run_id, cfg.model_version)
        # Rename snapshots to the canonical event_id for dashboard lookups.
        if self.writer.insert(event):
            self.events += 1
            log.info("event %s type=%s plate=%s make=%s model=%s colour=%s",
                     event["event_id"], event["vehicle_type"],
                     event["number_plate"],
                     event["analysis"].get("make"),
                     event["analysis"].get("model"),
                     event["analysis"].get("colour"))

    # -- main loop ---------------------------------------------------------
    def run(self) -> None:
        import cv2

        cfg = self.cfg
        url = resolve_rtsp_url(cfg)
        log.info("camera %s source %s sample_fps=%.1f model=%s",
                 cfg.camera_id, mask_url(url), cfg.sample_fps, cfg.model_version)
        self.writer.ensure_run(self.run_id, cfg.camera_id)
        interval = 1.0 / max(cfg.sample_fps, 0.1)
        last_health = time.monotonic()
        while not self.stop:
            cap = cv2.VideoCapture(url)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)  # drop stale frames, never queue
            if not cap.isOpened():
                log.warning("RTSP open failed; retry in %.0fs", cfg.reconnect_delay_s)
                time.sleep(cfg.reconnect_delay_s)
                continue
            next_at = time.monotonic()
            while not self.stop:
                ok, frame_bgr = cap.read()
                if not ok:
                    log.warning("RTSP read failed; reconnecting")
                    break
                now_mono = time.monotonic()
                if now_mono < next_at:
                    continue  # sampled out
                next_at = now_mono + interval
                self.frames += 1
                try:
                    self.process_frame(cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB),
                                       datetime.now(timezone.utc))
                except Exception:
                    log.exception("frame processing failed")
                if now_mono - last_health > 30:
                    last_health = now_mono
                    log.info("health frames=%d events=%d active_tracks=%d",
                             self.frames, self.events, len(self.tracks))
            cap.release()
            if not self.stop:
                time.sleep(cfg.reconnect_delay_s)
        self.flush()
        log.info("stopped frames=%d events=%d", self.frames, self.events)


def main() -> None:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    cfg = Config()
    problems = cfg.validate()
    if problems:
        raise SystemExit("config problems: " + "; ".join(problems))
    worker = Worker(cfg)
    signal.signal(signal.SIGTERM, lambda *_: setattr(worker, "stop", True))
    signal.signal(signal.SIGINT, lambda *_: setattr(worker, "stop", True))
    worker.run()


if __name__ == "__main__":
    main()
