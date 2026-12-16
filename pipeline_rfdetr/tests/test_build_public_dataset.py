"""Offline unit tests for the patched builder (all network mocked).

Run: python -m unittest discover -s pipeline_rfdetr/tests -v
"""
import importlib.util
import io
import json
import sys
import types
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

# Stub the taxonomy so the patched file can be tested outside the repo tree.
taxonomy = types.ModuleType("cpk_rfdetr.taxonomy")
taxonomy.MAKE_MODELS = {
    "Suzuki": ["Mehran", "Alto", "Cultus", "Wagon R", "Bolan", "Ravi"],
    "Toyota": ["Corolla", "Prado"],
    "Other": ["Unknown"],
}
package = types.ModuleType("cpk_rfdetr")
package.__path__ = []
sys.modules.setdefault("cpk_rfdetr", package)
sys.modules["cpk_rfdetr.taxonomy"] = taxonomy

spec = importlib.util.spec_from_file_location(
    "build_public_dataset", Path(__file__).resolve().parents[1] / "scripts" / "build_public_dataset.py")
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


def page(pageid, title, licence="CC BY-SA 4.0", width=1200):
    return {"pageid": pageid, "title": title, "index": pageid,
            "imageinfo": [{"thumburl": f"https://example.org/{pageid}.jpg",
                           "width": width, "height": 800,
                           "descriptionurl": f"https://example.org/{pageid}",
                           "extmetadata": {
                               "LicenseShortName": {"value": licence},
                               "Artist": {"value": "<a href='#'>A. Photog</a>"},
                               "Credit": {"value": ""}}}]}


class QueryTests(unittest.TestCase):
    def test_relaxed_default_query_no_car_pakistan(self):
        self.assertEqual(builder.queries_for("Toyota", "Corolla"),
                         ["Toyota Corolla"])

    def test_alias_queries_for_scarce_models(self):
        self.assertIn("Suzuki Carry van", builder.queries_for("Suzuki", "Bolan"))
        self.assertIn("Suzuki Carry pickup", builder.queries_for("Suzuki", "Ravi"))
        self.assertIn("Maruti 800", builder.queries_for("Suzuki", "Mehran"))
        self.assertTrue(all("Cultus" in q
                            for q in builder.queries_for("Suzuki", "Cultus")))
        self.assertEqual(builder.queries_for("Toyota", "Prado"),
                         ["Toyota Land Cruiser Prado"])


class TitleFilterTests(unittest.TestCase):
    def test_place_and_wrong_model_hits_rejected(self):
        self.assertFalse(builder.title_matches(
            "File:Bolan Pass, Balochistan.jpg", "Suzuki", "Bolan",
            "Suzuki Carry van"))
        self.assertFalse(builder.title_matches(
            "File:Suzuki Swift 2018.jpg", "Suzuki", "Cultus", "Suzuki Cultus"))
        self.assertFalse(builder.title_matches(
            "File:Mahodand lake image.jpg", "Toyota", "Prado",
            "Toyota Land Cruiser Prado"))

    def test_model_and_alias_titles_accepted(self):
        self.assertTrue(builder.title_matches(
            "File:Suzuki WagonR front.jpg", "Suzuki", "Wagon R",
            "Suzuki Wagon R"))
        self.assertTrue(builder.title_matches(
            "File:Suzuki Carry van in Karachi.jpg", "Suzuki", "Bolan",
            "Suzuki Carry van"))
        self.assertTrue(builder.title_matches(
            "File:Maruti 800 DX.jpg", "Suzuki", "Mehran", "Maruti 800"))


class LicenceTests(unittest.TestCase):
    def test_licence_filter_preserved(self):
        self.assertTrue(builder.licence_ok("CC0")[0])
        self.assertTrue(builder.licence_ok("CC BY 4.0")[0])
        ok, note = builder.licence_ok("CC BY-SA 4.0")
        self.assertTrue(ok)
        self.assertIn("share-alike", note)
        self.assertFalse(builder.licence_ok("CC BY-NC 4.0")[0])
        self.assertFalse(builder.licence_ok("CC BY-ND 4.0")[0])
        self.assertFalse(builder.licence_ok("")[0])


class PaginationTests(unittest.TestCase):
    def test_paginates_beyond_50(self):
        calls = []

        def fake_api_get(params):
            calls.append(dict(params))
            offset = params.get("gsroffset", 0)
            n = params["gsrlimit"]
            pages = {str(offset + i): page(offset + i + 1,
                                           f"File:Suzuki Alto {offset + i}.jpg")
                     for i in range(n)}
            data = {"query": {"pages": pages}}
            if offset + n < 130:
                data["continue"] = {"gsroffset": offset + n}
            return data

        with mock.patch.object(builder, "api_get", fake_api_get):
            results = builder.search_images("Suzuki Alto", 120)
        self.assertEqual(len(results), 120)
        self.assertEqual([c["gsrlimit"] for c in calls], [50, 50, 20])
        self.assertEqual([c.get("gsroffset", 0) for c in calls], [0, 50, 100])

    def test_stops_without_continue_and_dedupes(self):
        def fake_api_get(params):
            return {"query": {"pages": {"1": page(1, "File:Suzuki Alto a.jpg"),
                                        "2": page(1, "File:Suzuki Alto a.jpg")}}}

        with mock.patch.object(builder, "api_get", fake_api_get):
            self.assertEqual(len(builder.search_images("Suzuki Alto", 120)), 1)


class RetryTests(unittest.TestCase):
    def _fake_urlopen(self, payloads):
        responses = iter(payloads)

        def urlopen(req, timeout=30):
            payload = next(responses)
            return io.BytesIO(json.dumps(payload).encode())

        return urlopen

    def test_busy_error_retried_then_succeeds_with_warning(self):
        busy = {"error": {"code": "cirrussearch-too-busy-error",
                          "info": "search is busy"}}
        ok = {"query": {"pages": {}}}
        stderr = io.StringIO()
        with mock.patch.object(builder.urllib.request, "urlopen",
                               self._fake_urlopen([busy, busy, ok])), \
                redirect_stderr(stderr):
            data = builder.api_get({"action": "query"}, retries=3,
                                   sleep=lambda s: None)
        self.assertEqual(data, ok)
        self.assertIn("WARNING", stderr.getvalue())
        self.assertIn("cirrussearch-too-busy-error", stderr.getvalue())

    def test_busy_error_exhaustion_raises_not_silent_zero(self):
        busy = {"error": {"code": "cirrussearch-too-busy-error", "info": "busy"}}
        stderr = io.StringIO()
        with mock.patch.object(builder.urllib.request, "urlopen",
                               self._fake_urlopen([busy] * 4)), \
                redirect_stderr(stderr):
            with self.assertRaises(builder.SearchError):
                builder.api_get({"action": "query"}, retries=3,
                                sleep=lambda s: None)
        self.assertIn("WARNING", stderr.getvalue())

    def test_failed_alias_query_warned_and_recorded(self):
        def fake_search(query, limit):
            if "Carry" in query:
                raise builder.SearchError("busy (after 3 retries)")
            return [{"title": "File:Suzuki Bolan van.jpg", "page_id": 7,
                     "url": "https://example.org/7.jpg", "width": 1000,
                     "height": 700, "licence": "CC BY 4.0", "artist": "A",
                     "credit": "", "description_url": "", "query": query}]

        stderr = io.StringIO()
        with mock.patch.object(builder, "search_images", fake_search), \
                redirect_stderr(stderr):
            candidates, failures = builder.collect_candidates(
                "Suzuki", "Bolan", 10, 640)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(len(failures), 2)  # both Carry aliases failed
        self.assertIn("WARNING", stderr.getvalue())


class DryRunTests(unittest.TestCase):
    def test_dry_run_counts_without_downloading_or_writing(self):
        def fake_search(query, limit):
            return [
                {"title": "File:Suzuki Alto 2020.jpg", "page_id": 1,
                 "url": "https://example.org/1.jpg", "width": 1200,
                 "height": 800, "licence": "CC BY-SA 4.0", "artist": "A",
                 "credit": "", "description_url": "", "query": query},
                {"title": "File:Random street.jpg", "page_id": 2,
                 "url": "https://example.org/2.jpg", "width": 1200,
                 "height": 800, "licence": "CC BY 4.0", "artist": "B",
                 "credit": "", "description_url": "", "query": query},
                {"title": "File:Suzuki Alto small.jpg", "page_id": 3,
                 "url": "https://example.org/3.jpg", "width": 320,
                 "height": 200, "licence": "CC BY-NC 4.0", "artist": "C",
                 "credit": "", "description_url": "", "query": query},
            ]

        argv = ["build_public_dataset.py", "--dry-run", "--makes", "Suzuki",
                "--models", "Alto", "--limit-per-model", "10", "--delay", "0",
                "--out", "/tmp/cpk-dry-run-must-not-exist"]
        stdout = io.StringIO()
        with mock.patch.object(builder, "search_images", fake_search), \
                mock.patch.object(builder.urllib.request, "urlopen",
                                  side_effect=AssertionError("downloaded!")), \
                mock.patch.object(sys, "argv", argv):
            import contextlib
            with contextlib.redirect_stdout(stdout):
                builder.main()
        out = stdout.getvalue()
        self.assertIn("Suzuki Alto: candidates 3, usable 1, would keep 1", out)
        self.assertIn('"dry_run": true', out)
        self.assertFalse(Path("/tmp/cpk-dry-run-must-not-exist").exists())


if __name__ == "__main__":
    unittest.main()
