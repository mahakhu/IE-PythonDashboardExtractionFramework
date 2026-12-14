import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import assessment
import api_regression


ROOT = Path(api_regression.__file__).parent


def chart_for(case):
    return {
        "series_count": case["series_count"],
        "point_count": case["point_count"],
        "axes": ["2025 average wealth", "2025-2035 wealth growth"],
    }


def observed(case, entities, measures=None):
    cells = [[entity, measure, year] for entity in entities
             for measure, years in (measures or case["measures"]).items() for year in years]
    return {"events": [{"status": 200, "shape": {
        "years": case["years"], "cells": cells, "entities": entities,
    }}]}


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.cases = api_regression.load_cases(ROOT / "api_cases.json")

    def test_historical_surplus_is_detected_in_every_bundled_case(self):
        for case in self.cases:
            path = case["path"]
            entities = case.get("entities", [f"CMA-{n}" for n in range(case.get("entity_count", 0))])
            measures = case["measures"]
            expected_surplus = None
            if path.endswith("_matrix"):
                measures = {"hh": [2025, 2035], "fw": [2025, 2035]}
                expected_surplus = len(entities)
            elif path.endswith("pv_trajectory"):
                entities = self.cases[0]["entities"] + ["CA"]
                measures = {"hh": case["years"], "fw": case["years"]}
                expected_surplus = 713
            elif path.endswith("pv_rank"):
                entities = entities + ["CA"]
            elif path.endswith("cm_rank"):
                entities = [f"CMA-{n}" for n in range(42)] + ["CA"]
            else:
                entities = entities + ["CA/0"]
                expected_surplus = 30
            with self.subTest(path=path):
                result = api_regression.compare_case(
                    case, observed(case, entities, measures), chart_for(case)
                )
                self.assertEqual(result["status"], "mismatch")
                if expected_surplus is not None:
                    self.assertEqual(len(result["surplus_coordinates"]), expected_surplus)
                if path.endswith("cm_rank"):
                    self.assertEqual(result["additional_entity_count"], 38)

    def test_minimized_responses_match_and_missing_inputs_fail(self):
        for case in self.cases:
            entities = case.get("entities", [f"CMA-{n}" for n in range(case.get("entity_count", 0))])
            snapshot = observed(case, entities)
            with self.subTest(path=case["path"]):
                result = api_regression.compare_case(case, snapshot, chart_for(case))
                self.assertEqual(result["status"], "matched")
                snapshot["events"][0]["shape"]["cells"].pop()
                result = api_regression.compare_case(case, snapshot, chart_for(case))
                self.assertEqual(result["status"], "mismatch")
                self.assertTrue(result["missing_coordinates"])

    def test_missing_stale_or_unsupported_evidence_is_never_matched(self):
        case = self.cases[0]
        good = observed(case, case["entities"])
        examples = [
            ({}, chart_for(case)),
            ({"truncated": True, **good}, chart_for(case)),
            ({"events": [{"status": 200}]}, chart_for(case)),
            ({"events": [{"status": 500}]}, chart_for(case)),
            ({"events": [{"status": 200, "error": "unsupported_response_shape"}]}, chart_for(case)),
            (good, None),
            (good, {**chart_for(case), "point_count": 12}),
            (good, {**chart_for(case), "axes": ["wrong window"]}),
            ({"events": good["events"] + [{"status": None}]}, chart_for(case)),
        ]
        for snapshot, chart in examples:
            with self.subTest(snapshot=snapshot, chart=chart):
                self.assertEqual(
                    api_regression.compare_case(case, snapshot, chart)["status"], "unverified"
                )

    def test_extra_years_fail_and_documented_status_inputs_are_not_false_surplus(self):
        case = self.cases[2]
        snapshot = observed(case, case["entities"])
        snapshot["events"][0]["shape"]["years"] = [2004] + case["years"]
        snapshot["events"][0]["shape"]["cells"].append(["ON", "fw", 2004])
        result = api_regression.compare_case(case, snapshot, chart_for(case))
        self.assertEqual(result["status"], "mismatch")
        self.assertIn(("ON", "fw", 2004), result["surplus_coordinates"])
        snapshot = observed(case, case["entities"])
        snapshot["events"][0]["shape"]["cells"].append(["CA", "hh", 2025])
        snapshot["events"][0]["shape"]["entities"] = case["entities"] + ["CA"]
        permitted = {**case, "allowed_inputs": [{
            "entity": "CA", "measure": "hh", "years": [2025],
            "reason": "Verified national household status calculation",
        }]}
        result = api_regression.compare_case(permitted, snapshot, chart_for(case))
        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["allowed_ancillary_slots_received"], 1)
        snapshot["events"][0]["shape"]["cells"].append(["CA", "hh", 2035])
        result = api_regression.compare_case(permitted, snapshot, chart_for(case))
        self.assertEqual(result["surplus_coordinates"], [("CA", "hh", 2035)])

    def test_extra_null_only_records_cannot_hide_behind_matching_stock_counts(self):
        for case in (self.cases[0], self.cases[4]):
            entities = case.get("entities", [f"CMA-{n}" for n in range(case.get("entity_count", 0))])
            snapshot = observed(case, entities)
            snapshot["events"][0]["shape"]["entities"] = entities + ["UNSELECTED"]
            result = api_regression.compare_case(case, snapshot, chart_for(case))
            self.assertEqual(result["status"], "mismatch")
            self.assertEqual(result["additional_entity_count"], 1)

    def test_case_contract_rejects_ambiguous_or_invalid_expectations(self):
        case = self.cases[0]
        invalid = [
            {**case, "entity_count": 13},
            {**case, "years": [2025, 2025]},
            {**case, "measures": {"hh": [2040]}},
            {**case, "measures": {"hh": [True]}},
            {**case, "path": "/api/persona-series/pv_matrix?token=secret"},
            {**case, "point_count": True},
            {**case, "unexpected": True},
            {**case, "forbidden_entities": ["ON"]},
            {**case, "allowed_inputs": [{"entity": "CA", "measure": "hh", "years": [2025], "reason": ""}]},
        ]
        with tempfile.TemporaryDirectory() as parent:
            path = Path(parent) / "cases.json"
            for value in invalid:
                path.write_text(json.dumps([value]), encoding="utf-8")
                with self.subTest(value=value), self.assertRaises(ValueError):
                    api_regression.load_cases(path)

    def test_report_saves_coordinates_and_limits_without_claiming_suite_pass(self):
        case = self.cases[0]
        result = api_regression.compare_case(
            case, observed(case, case["entities"], {"hh": case["years"], "fw": case["years"]}),
            chart_for(case),
        )
        with tempfile.TemporaryDirectory() as parent:
            output = Path(parent) / "report"
            summary = api_regression.write_report(output, [case], [result])
            saved = json.loads((output / "assessment.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["status"], "mismatch")
            self.assertEqual(saved["cases"][0]["result"]["surplus_coordinates"][0][1:], ["hh", 2035])
            self.assertIn("hh/2035", (output / "assessment.md").read_text(encoding="utf-8"))
            self.assertTrue(summary["limitations"])
            with self.assertRaises(FileExistsError):
                api_regression.write_report(output, [case], [result])

    def test_cli_routes_api_mode_and_rejects_combined_modes(self):
        with tempfile.TemporaryDirectory() as parent:
            args = ["--url", "https://example.test/", "--output", str(Path(parent) / "run"),
                    "--authorized", "--synthetic-data", "--api-regression"]
            parsed = assessment.parse_arguments(args)
            self.assertTrue(parsed.api_regression)
            with self.assertRaises(SystemExit):
                assessment.parse_arguments(args + ["--all-pages"])
            with self.assertRaises(SystemExit):
                assessment.parse_arguments(args + ["--anonymous-url", "https://example.test/api/x"])
            if importlib.util.find_spec("playwright"):
                with patch("api_regression.run_api_regression", return_value=1) as run:
                    self.assertEqual(assessment.main(args), 1)
                    run.assert_called_once()


@unittest.skipUnless(importlib.util.find_spec("playwright"), "Playwright not installed")
class ObserverBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import Error, sync_playwright

        cls.playwright = sync_playwright().start()
        try:
            cls.browser = cls.playwright.chromium.launch(headless=True)
        except Error:
            cls.playwright.stop()
            raise
        cls.observer = (ROOT / "api_observer.js").read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()

    def setUp(self):
        self.context = self.browser.new_context(service_workers="block")
        self.payload = {"years": [2025, 2035], "geos": {
            "ON": {"hh": [987654321.125, 123456789.875], "fw": [234567891.25, 345678912.5]}
        }}
        self.body = None
        self.content_type = "application/json"
        self.path = "/api/persona-series/pv_matrix"
        self.context.route("**/*", self.fulfill)
        config = json.dumps({"approvedOrigin": "https://example.test:443", "paths": [self.path]})
        self.context.add_init_script(script=f"""
            window.fixtureOriginals = [window.fetch, crypto.subtle.decrypt,
                ArrayBuffer.prototype.slice, Uint8Array.prototype.slice, Uint8Array.prototype.subarray];
            ({self.observer})({config});
        """)
        self.page = self.context.new_page()
        self.page.goto("https://example.test/")
        self.begin(0)

    def tearDown(self):
        self.context.close()

    def fulfill(self, route):
        if route.request.resource_type == "document":
            route.fulfill(body="<html><body>Synthetic test</body></html>", content_type="text/html")
        else:
            route.fulfill(body=self.body if self.body is not None else json.dumps(self.payload),
                          content_type=self.content_type)

    def begin(self, case_id):
        self.page.evaluate("([id, path]) => window.__apiRegression.begin(id, path)", [case_id, self.path])

    def snapshot(self):
        return self.page.evaluate("() => window.__apiRegression.snapshot()")

    def test_json_text_and_buffer_capture_only_coordinates_and_restore(self):
        for reader in ("json", "text", "arrayBuffer"):
            self.page.evaluate(
                "async reader => { const r = await fetch('/api/persona-series/pv_matrix'); await r[reader](); }",
                reader,
            )
        events = self.snapshot()["events"]
        self.assertEqual(len(events), 3)
        for event in events:
            self.assertEqual(event["shape"]["cells"], [
                ["ON", "hh", 2025], ["ON", "hh", 2035],
                ["ON", "fw", 2025], ["ON", "fw", 2035],
            ])
        self.assertNotIn("987654321", json.dumps(events))
        restored = self.page.evaluate("""() => {
            window.__apiRegression.restore();
            return !window.__apiRegression && window.fixtureOriginals.every((f, index) =>
                f === [window.fetch, crypto.subtle.decrypt, ArrayBuffer.prototype.slice,
                    Uint8Array.prototype.slice, Uint8Array.prototype.subarray][index]);
        }""")
        self.assertTrue(restored)

    def test_normal_decrypt_is_linked_through_buffer_and_typed_array_slices(self):
        encrypted = self.page.evaluate("""async payload => {
            window.fixtureKey = await crypto.subtle.generateKey(
                {name: 'AES-GCM', length: 128}, false, ['encrypt', 'decrypt']);
            const encrypted = await crypto.subtle.encrypt(
                {name: 'AES-GCM', iv: new Uint8Array(12)}, window.fixtureKey,
                new TextEncoder().encode(JSON.stringify(payload)));
            return Array.from(new Uint8Array(encrypted));
        }""", self.payload)
        self.body = bytes(16) + bytes(encrypted)
        self.content_type = "application/octet-stream"
        self.page.evaluate("""async () => {
            const response = await fetch('/api/persona-series/pv_matrix');
            const buffer = await response.arrayBuffer();
            const ciphertext = new Uint8Array(buffer).subarray(16).slice();
            await crypto.subtle.decrypt({name: 'AES-GCM', iv: new Uint8Array(12)},
                window.fixtureKey, ciphertext.buffer.slice(0));
        }""")
        event = self.snapshot()["events"][0]
        self.assertEqual(len(event["shape"]["cells"]), 4)
        self.assertNotIn("987654321", json.dumps(event))

    def test_sparse_year_fields_and_null_placeholders_do_not_count_as_stocks(self):
        for households in ([987654321.125, None], {"2025": 987654321.125}):
            self.payload["geos"]["ON"]["hh"] = households
            self.page.evaluate("async () => (await fetch('/api/persona-series/pv_matrix')).json()")
            event = self.snapshot()["events"][-1]
            self.assertEqual(len(event["shape"]["cells"]), 3)
            self.assertNotIn(["ON", "hh", 2035], event["shape"]["cells"])
        self.payload["geos"]["EXTRA"] = {"hh": [None, None], "fw": [None, None]}
        self.page.evaluate("async () => (await fetch('/api/persona-series/pv_matrix')).json()")
        shape = self.snapshot()["events"][-1]["shape"]
        self.assertIn("EXTRA", shape["entities"])
        self.assertEqual(len(shape["cells"]), 3)

    def test_nested_generation_coordinates_preserve_deselected_identity(self):
        self.payload = {"years": [2025, 2035], "geos": {
            "CA": {"0": {"fw": [1, 2]}, "1": {"fw": [3, 4]}}
        }}
        self.page.evaluate("async () => (await fetch('/api/persona-series/pv_matrix')).json()")
        self.assertEqual(self.snapshot()["events"][0]["shape"]["cells"], [
            ["CA/0", "fw", 2025], ["CA/0", "fw", 2035],
            ["CA/1", "fw", 2025], ["CA/1", "fw", 2035],
        ])

    def test_unaligned_unknown_and_non_numeric_shapes_are_explicit_errors(self):
        for payload in (
            {"years": [2025, 2035], "geos": {"ON": {"hh": [1]}}},
            {"years": [2025, 2035], "geos": {"ON": {"hh": [1, "invalid"]}}},
            {**self.payload, "unexpected": [123]},
            {"years": [2025, 2025], "geos": self.payload["geos"]},
        ):
            self.payload = payload
            self.page.evaluate("async () => (await fetch('/api/persona-series/pv_matrix')).json()")
            event = self.snapshot()["events"][-1]
            self.assertEqual(event["error"], "unsupported_response_shape")
            self.assertNotIn("shape", event)

    def test_unapproved_paths_and_previous_case_responses_are_not_reused(self):
        self.page.evaluate("async () => (await fetch('/api/unapproved')).json()")
        self.assertEqual(self.snapshot()["events"], [])
        self.page.evaluate("""async () => {
            window.fixtureOldResponse = await fetch('/api/persona-series/pv_matrix');
        }""")
        self.begin(1)
        self.page.evaluate("async () => window.fixtureOldResponse.json()")
        self.assertEqual(self.snapshot()["events"], [])
        self.page.evaluate("async () => (await fetch('/api/persona-series/pv_matrix')).json()")
        self.assertEqual(len(self.snapshot()["events"]), 1)

    def test_observation_limit_is_explicit(self):
        self.page.evaluate("""async () => {
            for (let i = 0; i < 201; i++) {
                await (await fetch('/api/persona-series/pv_matrix')).json();
            }
        }""")
        snapshot = self.snapshot()
        self.assertTrue(snapshot["truncated"])
        self.assertEqual(len(snapshot["events"]), 200)

    def test_full_runner_persists_results_exit_codes_and_cleans_up_on_denial(self):
        from contextlib import contextmanager
        from playwright.sync_api import Error

        base = api_regression.load_cases(ROOT / "api_cases.json")[0]
        case = {**base, "entities": ["ON"], "point_count": 1}
        html = """<html><body><div id="ch-pv-matrix" style="height:100px">Synthetic chart</div>
            <script>window.echarts = {getInstanceByDom: () => ({getOption: () => ({
                series: [{data: [[1,2,3]]}], xAxis: [{name:'2025 average wealth'}],
                yAxis: [{name:'2025-2035 wealth growth'}]
            })})};</script></body></html>"""
        for mode, expected_code, expected_status in (
            ("surplus", 1, "mismatch"), ("minimized", 0, "matched_sample_contracts"),
            ("no-request", 2, "unverified"), ("denied", 2, None),
        ):
            cleanup = []
            browsers = []

            def launch(**options):
                browser = self.playwright.chromium.launch(headless=True)
                browsers.append(browser)
                make_context = browser.new_context
                close_browser = browser.close

                def new_context(**kwargs):
                    context = make_context(**kwargs)

                    def fulfill(route):
                        if route.request.resource_type == "document":
                            route.fulfill(body=html, content_type="text/html")
                        else:
                            payload = {"years": [2025, 2035], "geos": {
                                "ON": {"hh": [1, None if mode == "minimized" else 2], "fw": [3, 4]}
                            }}
                            route.fulfill(json=payload, status=403 if mode == "denied" else 200)

                    context.route("**/*", fulfill)
                    return context

                def close():
                    cleanup.append(browser.contexts[0].pages[0].evaluate(
                        "() => !window.__apiRegression"
                    ))
                    close_browser()

                browser.new_context = new_context
                browser.close = close
                return browser

            @contextmanager
            def manager():
                yield SimpleNamespace(chromium=SimpleNamespace(launch=launch))

            def interact(prompt):
                if "Trigger" in prompt:
                    page = browsers[0].contexts[0].pages[0]
                    page.goto("https://example.test/#/dashboard/province")
                    if mode != "no-request":
                        page.evaluate("async () => (await fetch('/api/persona-series/pv_matrix')).json()")
                return ""

            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as parent:
                cases_path = Path(parent) / "cases.json"
                cases_path.write_text(json.dumps([case]), encoding="utf-8")
                output = Path(parent) / "report"
                args = SimpleNamespace(api_cases=cases_path, url="https://example.test/",
                                       browser_executable=None, output=output)
                with patch("builtins.input", side_effect=interact):
                    code = api_regression.run_api_regression(args, manager, Error)
                self.assertEqual(code, expected_code)
                self.assertEqual(cleanup, [True])
                if expected_status:
                    saved = json.loads((output / "assessment.json").read_text(encoding="utf-8"))
                    self.assertEqual(saved["status"], expected_status)
                else:
                    self.assertFalse(output.exists())
