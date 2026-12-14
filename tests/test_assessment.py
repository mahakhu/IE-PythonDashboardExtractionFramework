import csv
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

import assessment


def chart(points):
    return {
        "series": [{"type": "scatter", "data": points}],
        "x_axis": ["Average Financial Wealth (2025, CAD)"],
        "y_axis": ["Financial Wealth CAGR 2025-2035 (%)"],
    }


class AssessmentTests(unittest.TestCase):
    def test_page_route_requires_exact_origin_and_route(self):
        target_origin = assessment.origin("https://example.test/")
        assessment.validate_page_route(
            "https://example.test/#/dashboard/overview?year=2025",
            target_origin,
            "/dashboard/overview",
        )
        for page_url, route in (
            ("https://other.test/#/dashboard/overview", "/dashboard/overview"),
            ("https://example.test/#/dashboard/fsa", "/dashboard/overview"),
        ):
            with self.subTest(page_url=page_url), self.assertRaises(ValueError):
                assessment.validate_page_route(page_url, target_origin, route)

    def test_all_pages_results_contain_inventory_only(self):
        pages = [{
            "name": "Overview",
            "route": "/dashboard/overview",
            "api_responses": [{
                "path": "/api/persona-series/ov_level",
                "method": "GET",
                "status": 200,
                "content_type": "application/json",
                "cache_control": None,
                "rate_header_present": False,
            }],
            "network_observations_truncated": False,
            "inventory": {
                "headings": ["Overview"],
                "controls": ["Year"],
                "tables": [{"headers": ["Region"], "row_count": 3}],
                "visible_chart_count": 2,
            },
        }]
        with tempfile.TemporaryDirectory() as parent:
            output = Path(parent) / "inventory"
            summary = assessment.write_all_pages_results(output, pages)
            saved = json.loads((output / "assessment.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["scope"], "manual_all_pages_ui_inventory")
            self.assertEqual(saved["pages"], pages)
            self.assertFalse((output / "chart-data.csv").exists())
            self.assertFalse((output / "chart-data.json").exists())
            self.assertNotIn("points", saved)

    def test_chart_requires_expected_shape_axes_and_finite_values(self):
        point = [100.0, -2.0, 1000, "A1A", "GROW"]
        self.assertEqual(assessment.validate_chart(chart([point])), [point])
        for invalid in (
            None,
            chart([]),
            chart([[100, 2, 1000, "A1A"]]),
            chart([[float("nan"), 2, 1000, "A1A", "GROW"]]),
            {**chart([point]), "x_axis": ["unexpected"]},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                assessment.validate_chart(invalid)

    def test_results_preserve_points_and_neutralize_spreadsheet_formulas(self):
        points = [[100.0, -2.0, 1000, "=FORMULA", "GROW"]]
        with tempfile.TemporaryDirectory() as parent:
            output = Path(parent) / "results"
            summary = assessment.write_results(output, points, {"Age": "All"}, [], None)
            with (output / "chart-data.csv").open(encoding="utf-8-sig", newline="") as file:
                rows = list(csv.reader(file))
            data = json.loads((output / "chart-data.json").read_text(encoding="utf-8"))
            self.assertEqual(rows[1], ["100.0", "-2.0", "1000", "'=FORMULA", "GROW"])
            self.assertEqual(data["points"], points)
            self.assertEqual(summary["checklist"]["crawler_throttling"], "not_tested")
            with self.assertRaises(FileExistsError):
                assessment.write_results(output, points, {}, [], None)

    def test_anonymous_probe_requires_same_origin_and_no_credentials(self):
        target = "https://example.test/"
        assessment.validate_anonymous_url(target, "https://example.test/api/data?age=2")
        assessment.validate_anonymous_url(target, "https://example.test:443/api/data")
        for url in (
            "https://other.test/api/data",
            "https://example.test:8443/api/data",
            "https://example.test/graphql",
            "https://example.test/api/data?token=secret",
            "https://user:pass@example.test/api/data",
            "https://example.test:0/api/data",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                assessment.validate_anonymous_url(target, url)

    def test_anonymous_probe_records_status_without_reading_body(self):
        response = Mock()
        response.status = 401
        response.headers = {"Content-Type": "application/json"}
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        opener = Mock()
        opener.open.return_value = response
        with patch("assessment.build_opener", return_value=opener):
            result = assessment.anonymous_probe("https://example.test/api/data?age=2")
        self.assertEqual(result["status"], 401)
        self.assertEqual(result["path"], "/api/data")
        self.assertFalse(result["body_inspected"])
        response.read.assert_not_called()

    def test_graphql_probe_distinguishes_schema_errors_and_non_json(self):
        examples = (
            (b'{"data":{"__schema":{"queryType":{"name":"Query"}}}}', "application/json", True, False),
            (b'{"errors":[{"message":"disabled"}]}', "application/json", False, True),
            (b"<html></html>", "text/html", None, None),
            (b"not-json", "application/json", None, None),
            (b"x" * (assessment.MAX_GRAPHQL_BYTES + 1), "application/json", None, None),
        )
        for body, content_type, exposed, errors in examples:
            response = Mock()
            response.status = 200
            response.headers = {"Content-Type": content_type}
            response.read.return_value = body
            response.__enter__ = Mock(return_value=response)
            response.__exit__ = Mock(return_value=False)
            opener = Mock()
            opener.open.return_value = response
            with self.subTest(content_type=content_type, body_length=len(body)):
                with patch("assessment.build_opener", return_value=opener):
                    result = assessment.graphql_probe("https://example.test/api/graphql")
                self.assertEqual(result["schema_exposed"], exposed)
                self.assertEqual(result["errors_present"], errors)
                self.assertNotIn("body", result)

    def test_graphql_summary_distinguishes_observation_from_inconclusive(self):
        for graphql, expected in (
            (None, "not_tested"),
            ({"skipped": "Earlier probe returned 403"}, "not_tested"),
            ({"schema_exposed": False}, "inconclusive"),
            ({"schema_exposed": True}, "schema_observed"),
        ):
            with self.subTest(graphql=graphql):
                summary = assessment.make_summary([], {}, [], None, graphql)
                self.assertEqual(summary["checklist"]["graphql_introspection"], expected)

    @unittest.skipUnless(importlib.util.find_spec("playwright"), "Playwright not installed")
    def test_main_saves_chart_and_marks_untested_controls(self):
        point = [100.0, 2.0, 1000, "A1A", "GROW"]
        frame = MagicMock()
        frame.url = "https://example.test/"
        frame.evaluate.return_value = chart([point])
        selected = frame.get_by_role.return_value.locator.return_value
        selected.count.return_value = 1
        selected.inner_text.side_effect = ["All"] * 3 + ["2025-2035 (Projected)"] * 3
        browser = MagicMock()
        page = browser.new_context.return_value.new_page.return_value
        page.frames = [frame]
        playwright = MagicMock()
        playwright.chromium.launch.return_value = browser
        manager = MagicMock()
        manager.__enter__.return_value = playwright
        with tempfile.TemporaryDirectory() as parent:
            output = Path(parent) / "run"
            args = ["--url", "https://example.test/", "--authorized", "--synthetic-data",
                    "--output", str(output), "--anonymous-url", "https://example.test/api/data",
                    "--anonymous-graphql-url", "https://example.test/api/graphql"]
            with patch("playwright.sync_api.sync_playwright", return_value=manager), \
                    patch("builtins.input", return_value=""), \
                    patch("assessment.anonymous_probe", return_value={
                        "path": "/api/data", "status": 403
                    }), \
                    patch("assessment.graphql_probe") as graphql_probe:
                result = assessment.main(args)
            self.assertEqual(result, 0)
            saved = json.loads((output / "assessment.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["point_count"], 1)
            self.assertEqual(saved["checklist"]["pagination"], "not_tested")
            self.assertEqual(saved["checklist"]["graphql_introspection"], "not_tested")
            graphql_probe.assert_not_called()
            browser.close.assert_called_once()

    @unittest.skipUnless(importlib.util.find_spec("playwright"), "Playwright not installed")
    def test_main_stops_on_first_party_denial_without_running_probes(self):
        browser = MagicMock()
        page = browser.new_context.return_value.new_page.return_value
        response = MagicMock()
        response.url = "https://example.test/api/data"
        response.status = 403
        response.headers = {}
        callbacks = {}
        page.on.side_effect = lambda name, callback: callbacks.update({name: callback})
        page.wait_for_timeout.side_effect = lambda _: callbacks["response"](response)
        playwright = MagicMock()
        playwright.chromium.launch.return_value = browser
        manager = MagicMock()
        manager.__enter__.return_value = playwright
        with tempfile.TemporaryDirectory() as parent:
            output = Path(parent) / "run"
            args = ["--url", "https://example.test/", "--authorized", "--synthetic-data",
                    "--output", str(output), "--anonymous-url", "https://example.test/api/data"]
            with patch("playwright.sync_api.sync_playwright", return_value=manager), \
                    patch("builtins.input", return_value=""), \
                    patch("assessment.anonymous_probe") as probe:
                result = assessment.main(args)
            self.assertEqual(result, 2)
            self.assertFalse(output.exists())
            probe.assert_not_called()
            browser.close.assert_called_once()

    @unittest.skipUnless(importlib.util.find_spec("playwright"), "Playwright not installed")
    def test_main_all_pages_requires_manual_visits_and_saves_inventory(self):
        browser = MagicMock()
        page = browser.new_context.return_value.new_page.return_value
        page.url = "https://example.test/"
        page.evaluate.return_value = {
            "headings": ["Page heading"],
            "controls": ["Year"],
            "tables": [{"headers": ["Region"], "row_count": 2}],
            "visible_chart_count": 1,
        }
        playwright = MagicMock()
        playwright.chromium.launch.return_value = browser
        manager = MagicMock()
        manager.__enter__.return_value = playwright
        route_iterator = iter(assessment.PAGE_ROUTES)

        def navigate_for_prompt(prompt):
            if "begin" not in prompt:
                _, route = next(route_iterator)
                page.url = f"https://example.test/#{route}"
            return ""

        with tempfile.TemporaryDirectory() as parent:
            output = Path(parent) / "run"
            args = [
                "--url", "https://example.test/", "--authorized", "--synthetic-data",
                "--all-pages", "--output", str(output),
            ]
            with patch("playwright.sync_api.sync_playwright", return_value=manager), \
                    patch("builtins.input", side_effect=navigate_for_prompt):
                result = assessment.main(args)
            self.assertEqual(result, 0)
            saved = json.loads((output / "assessment.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["page_count"], 8)
            self.assertEqual(saved["pages"][-1]["route"], "/builder")
            self.assertEqual(page.evaluate.call_count, 8)
            self.assertFalse((output / "chart-data.json").exists())
            browser.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
