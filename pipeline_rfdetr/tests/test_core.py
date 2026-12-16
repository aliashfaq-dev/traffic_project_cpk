"""Unit tests: pure logic, no GPU/weights/downloads.
Run: PYTHONPATH=src python -m pytest tests -q   (or unittest discover)
"""
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cpk_rfdetr.classifier import combine_votes
from cpk_rfdetr.config import Config, mask_url
from cpk_rfdetr.events import TrackState, build_event, deterministic_event_id
from cpk_rfdetr.metrics import classification_report, plate_report
from cpk_rfdetr.plate import PlateCandidate, normalize_plate, sindh_correct, vote_plate
from cpk_rfdetr.taxonomy import (normalize_detector_label, split_make_model,
                                 to_db_vehicle_type)
from cpk_rfdetr.video import average_hash, hamming, is_duplicate, segment_split
from cpk_rfdetr.voting import crop_quality, vote


class TestTaxonomy(unittest.TestCase):
    def test_db_mapping(self):
        self.assertEqual(to_db_vehicle_type("car_hatchback"), "car")
        self.assertEqual(to_db_vehicle_type("motorcycle"), "bike")
        self.assertEqual(to_db_vehicle_type("minibus"), "van")
        self.assertEqual(to_db_vehicle_type(None), "car")

    def test_detector_labels(self):
        self.assertEqual(normalize_detector_label("car"), "car_sedan")
        self.assertEqual(normalize_detector_label("auto-rickshaw"), "rickshaw")
        self.assertIsNone(normalize_detector_label("person"))

    def test_split_make_model(self):
        self.assertEqual(split_make_model("Suzuki Wagon R"), ("Suzuki", "Wagon R"))
        self.assertEqual(split_make_model("MG HS"), ("MG", "HS"))


class TestVoting(unittest.TestCase):
    def test_accepts_clear_winner(self):
        r = vote([{"white": 0.9, "black": 0.1}, {"white": 0.8, "black": 0.2}],
                 min_conf=0.55)
        self.assertEqual(r.label, "white")

    def test_abstains_low_conf_and_margin(self):
        self.assertIsNone(vote([{"white": 0.4, "black": 0.35}]).label)
        self.assertIsNone(vote([{"white": 0.56, "black": 0.54}],
                               min_conf=0.55, min_margin=0.08).label)

    def test_quality_weights(self):
        r = vote([{"red": 0.9}, {"blue": 0.9}], weights=[0.1, 1.0], min_conf=0.5)
        self.assertEqual(r.label, "blue")
        self.assertGreater(crop_quality(400, 300, 1280, 720),
                           crop_quality(40, 30, 1280, 720))


class TestClassifierCombine(unittest.TestCase):
    def _crop(self, make, model, typ, colour):
        return {"make": make, "model": model, "type": typ, "colour": colour}

    def test_make_model_type_colour(self):
        crops = [self._crop({"Suzuki": 0.9}, {"Suzuki Mehran": 0.85},
                            {"car_hatchback": 0.95}, {"white": 0.9})] * 3
        r = combine_votes(crops, [1, 1, 1],
                          {"make": 0.6, "model": 0.55, "type": 0.6, "colour": 0.55})
        self.assertEqual((r.make, r.model, r.fine_vehicle_type, r.colour),
                         ("Suzuki", "Mehran", "car_hatchback", "white"))
        self.assertEqual(r.abstained, [])

    def test_disagreement_drops_model(self):
        crops = [self._crop({"Toyota": 0.9}, {"Suzuki Mehran": 0.85},
                            {"car_hatchback": 0.95}, {"white": 0.9})]
        r = combine_votes(crops, [1],
                          {"make": 0.6, "model": 0.55, "type": 0.6, "colour": 0.55})
        self.assertEqual(r.make, "Toyota")
        self.assertIsNone(r.model)
        self.assertIn("model", r.abstained)

    def test_abstain_preserves_detector_type(self):
        crops = [self._crop({"Suzuki": 0.3}, {"Suzuki Alto": 0.3},
                            {"car_hatchback": 0.3}, {"white": 0.3})]
        r = combine_votes(crops, [1],
                          {"make": 0.6, "model": 0.55, "type": 0.6, "colour": 0.55},
                          detector_fine_type="rickshaw")
        self.assertIsNone(r.make)
        self.assertEqual(r.fine_vehicle_type, "rickshaw")


class TestPlate(unittest.TestCase):
    def test_normalize_and_correct(self):
        self.assertEqual(normalize_plate(" abc-123 "), "ABC123")
        self.assertEqual(sindh_correct("A8C12S"), "ABC125")

    def test_vote_read(self):
        cands = [PlateCandidate("ABC123", 0.92, 140, 0.9),
                 PlateCandidate("ABC123", 0.88, 120, 0.85),
                 PlateCandidate("ABC128", 0.60, 80, 0.7)]
        v = vote_plate(cands)
        self.assertEqual(v.plate, "ABC-123")
        self.assertEqual(v.status, "read")
        self.assertEqual(len(v.candidates), 3)

    def test_unreadable_small_plate(self):
        v = vote_plate([PlateCandidate("ABC123", 0.95, 40, 0.9)],
                       plate_detected=True)
        self.assertIsNone(v.plate)
        self.assertEqual(v.status, "detected_unreadable")

    def test_no_plate(self):
        self.assertEqual(vote_plate([]).status, "no_plate_found")


class TestEvents(unittest.TestCase):
    def test_deterministic_id_format(self):
        when = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)
        eid = deterministic_event_id("CAM-1", 7, when)
        self.assertRegex(eid, r"^[0-9]{8}_[0-9A-Z]{8}$")
        self.assertEqual(eid, deterministic_event_id("CAM-1", 7, when))

    def test_build_event_dedup_and_analysis(self):
        when = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)
        track = TrackState("CAM-1", 7, when, when, detector_fine_type="rickshaw",
                           frames=10)
        plate = vote_plate([PlateCandidate("XYZ789", 0.9, 130, 0.9)])
        event = build_event(track, None, plate, "vehicle.jpg", None, "local",
                            None, None, None, "run1", "rfdetr-medium-v1")
        self.assertEqual(event["vehicle_type"], "rickshaw")
        self.assertEqual(event["number_plate"], "XYZ-789")
        self.assertEqual(event["analysis_status"], "pending")
        self.assertEqual(event["analysis"]["model_version"], "rfdetr-medium-v1")
        again = build_event(track, None, plate, "vehicle.jpg", None, "local",
                            None, None, None, "run1", "rfdetr-medium-v1")
        self.assertEqual(event["event_id"], again["event_id"])


class TestVideoAndMetrics(unittest.TestCase):
    def test_hash_dedupe(self):
        img = [[200] * 16 for _ in range(16)]
        img2 = [[200] * 16 for _ in range(16)]
        self.assertEqual(hamming(average_hash(img), average_hash(img2)), 0)
        self.assertTrue(is_duplicate(average_hash(img), [average_hash(img2)]))

    def test_segment_split_no_random_leakage(self):
        splits = [segment_split(t, 600, segment_s=60) for t in range(0, 600, 30)]
        self.assertEqual(splits[0], "train")
        self.assertEqual(splits[-1], "test")
        self.assertIn("gap", splits)
        self.assertIn("val", splits)

    def test_reports(self):
        r = classification_report(["white", "black", "white"],
                                  ["white", None, "black"])
        self.assertAlmostEqual(r["coverage"], 2 / 3, places=3)
        self.assertEqual(r["per_class"]["white"]["support"], 2)
        p = plate_report([{"true": "ABC123", "pred": "ABC123", "slice": "day"},
                          {"true": "XYZ789", "pred": None, "slice": "night"}])
        self.assertEqual(p["day"]["exact_match"], 1.0)
        self.assertEqual(p["night"]["exact_match"], 0.0)


class TestConfig(unittest.TestCase):
    def test_mask_url(self):
        self.assertNotIn("secret", mask_url("rtsp://user:secret@10.0.0.1:554/s"))

    def test_validate(self):
        cfg = Config()
        cfg.rtsp_url = ""
        cfg.database_url = ""
        self.assertTrue(cfg.validate())


if __name__ == "__main__":
    unittest.main()
