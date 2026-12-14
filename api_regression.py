"""Compare passive series-response coordinates with explicit current-view contracts."""

import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from assessment import PAGE_ROUTES, first_party_api_observation, origin, validate_page_route


CHART_SHAPE_SCRIPT = """({chartId}) => {
    const node = document.getElementById(chartId);
    if (!node || !node.getClientRects().length || !window.echarts) return null;
    const chart = window.echarts.getInstanceByDom(node);
    if (!chart) return null;
    const option = chart.getOption();
    const series = option.series || [];
    if (!series.length || series.some(s => !Array.isArray(s.data))) return null;
    return {
        series_count: series.length,
        point_count: series.reduce((count, s) => count + s.data.length, 0),
        axes: [...(option.xAxis || []), ...(option.yAxis || [])].map(a => a.name || '')
    };
}"""


def load_cases(path):
    with path.open(encoding="utf-8") as file:
        cases = json.load(file)
    if not isinstance(cases, list) or not 1 <= len(cases) <= 50:
        raise ValueError("Cases must be a nonempty JSON list with at most 50 entries")
    names = set()
    required = {"name", "route", "path", "instructions", "chart_id", "series_count",
                "point_count", "years", "measures"}
    optional = {"entities", "entity_count", "forbidden_entities", "axis_terms", "allowed_inputs"}
    for case in cases:
        if not isinstance(case, dict) or not required <= case.keys() or case.keys() - required - optional:
            raise ValueError("Case has missing or unknown contract fields")
        for field in ("name", "route", "path", "instructions", "chart_id"):
            if not isinstance(case[field], str) or not case[field]:
                raise ValueError(f"Case {field} must be a nonempty string")
        if case["name"] in names:
            raise ValueError("Case names must be unique")
        names.add(case["name"])
        if not re.fullmatch(r"/api/persona-series/[a-z_]+", case["path"]):
            raise ValueError("Only explicit persona-series paths are supported")
        if case["route"] not in {route for _, route in PAGE_ROUTES}:
            raise ValueError("Unsupported regression page route")
        if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]*", case["chart_id"]):
            raise ValueError("Invalid chart ID")
        for field in ("series_count", "point_count"):
            if type(case[field]) is not int or not 1 <= case[field] <= 10000:
                raise ValueError(f"Invalid {field}")
        years = case["years"]
        if (not isinstance(years, list) or not years or len(years) > 200 or
                any(type(year) is not int or not 1900 <= year <= 2200 for year in years) or
                len(set(years)) != len(years)):
            raise ValueError("Invalid case years")
        measures = case["measures"]
        if not isinstance(measures, dict) or not measures or measures.keys() - {"hh", "fw"}:
            raise ValueError("Supported measure contracts are hh and fw")
        for expected_years in measures.values():
            if (not isinstance(expected_years, list) or not expected_years or
                    any(type(year) is not int or year not in years for year in expected_years) or
                    len(set(expected_years)) != len(expected_years)):
                raise ValueError("Measure years must be a unique subset of case years")
        if ("entities" in case) == ("entity_count" in case):
            raise ValueError("Specify either entities or entity_count")
        if "entity_count" in case and (
            type(case["entity_count"]) is not int or not 1 <= case["entity_count"] <= 1000
        ):
            raise ValueError("Invalid entity_count")
        for field in ("entities", "forbidden_entities", "axis_terms"):
            if field in case and (
                not isinstance(case[field], list) or not case[field] or
                any(not isinstance(value, str) or not value for value in case[field]) or
                len(set(case[field])) != len(case[field])
            ):
                raise ValueError(f"Invalid {field}")
        if set(case.get("entities", [])) & set(case.get("forbidden_entities", [])):
            raise ValueError("An entity cannot be both required and forbidden")
        allowed = case.get("allowed_inputs", [])
        if not isinstance(allowed, list) or len(allowed) > 1000:
            raise ValueError("Invalid allowed_inputs")
        if allowed and "entities" not in case:
            raise ValueError("Ancillary inputs require an exact entities contract")
        for item in allowed:
            if (not isinstance(item, dict) or set(item) != {"entity", "measure", "years", "reason"} or
                    not isinstance(item["entity"], str) or not item["entity"] or
                    item["entity"] in case.get("forbidden_entities", []) or
                    item["measure"] not in ("hh", "fw") or
                    not isinstance(item["reason"], str) or not item["reason"].strip() or
                    not isinstance(item["years"], list) or not item["years"] or
                    any(type(year) is not int or year not in years for year in item["years"]) or
                    len(set(item["years"])) != len(item["years"])):
                raise ValueError("Ancillary inputs need an entity, measure, valid years and consumer reason")
    return cases


def compare_case(case, snapshot, chart):
    result = {"name": case["name"], "path": case["path"], "status": "unverified",
              "issues": [], "chart": chart}
    if snapshot.get("truncated"):
        result["issues"].append("Response observation limit reached")
        return result
    events = snapshot.get("events", [])
    if not events:
        result["issues"].append("No fresh response after this case was armed; change a UI control")
        return result
    # Fetch-start order prevents a late older response from replacing the newest request.
    event = events[-1]
    result["http_status"] = event.get("status")
    if event.get("status") != 200 or event.get("error") or not event.get("shape"):
        result["issues"].append(event.get("error") or "Response pending, unsuccessful, or not decoded")
        return result
    if (not chart or chart["series_count"] != case["series_count"] or
            chart["point_count"] != case["point_count"] or
            any(term.lower() not in " ".join(chart["axes"]).lower()
                for term in case.get("axis_terms", []))):
        result["issues"].append("Visible chart does not match the declared view")
        return result
    shape = event["shape"]
    if shape["years"] != case["years"]:
        result["issues"].append("Response years do not match the declared view")
    cells = {tuple(cell) for cell in shape["cells"]}
    entities = set(shape["entities"])
    expected_entities = set(case.get("entities", entities))
    expected = {(entity, measure, year) for entity in expected_entities
                for measure, years in case["measures"].items() for year in years}
    allowed = {(item["entity"], item["measure"], year)
               for item in case.get("allowed_inputs", []) for year in item["years"]}
    surplus = sorted(cells - expected - allowed)
    missing = sorted(expected - cells)
    forbidden = sorted(entities & set(case.get("forbidden_entities", [])))
    additional_entities = entities - expected_entities - {cell[0] for cell in allowed}
    if "entities" in case and additional_entities:
        result["issues"].append(f"{len(additional_entities)} entities beyond the declared selection")
    if "entity_count" in case and len(entities) != case["entity_count"]:
        result["issues"].append(
            f"Expected {case['entity_count']} entities, received {len(entities)}"
        )
    if forbidden:
        result["issues"].append("Forbidden entities received: " + ", ".join(forbidden))
    if surplus:
        result["issues"].append(f"{len(surplus)} stock-value coordinates beyond the declared inputs")
    if missing:
        result["issues"].append(f"{len(missing)} required stock-value coordinates missing")
    result.update({
        "status": "mismatch" if result["issues"] else "matched",
        "received_stock_slots": len(cells),
        "received_entities": len(entities),
        "additional_entity_count": (
            len(additional_entities) if "entities" in case else
            max(0, len(entities) - case["entity_count"])
        ),
        "allowed_ancillary_slots_received": len(cells & (allowed - expected)),
        "surplus_coordinates": surplus,
        "missing_coordinates": missing,
        "identity_check": "exact" if "entities" in case else "count_and_forbidden_only",
    })
    return result


def write_report(output, cases, results):
    output.mkdir(parents=True, exist_ok=False)
    counts = dict(Counter(result["status"] for result in results))
    summary = {
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "manual_api_current_view_regression",
        "status": ("unverified" if counts.get("unverified") else
                   "mismatch" if counts.get("mismatch") else "matched_sample_contracts"),
        "counts": counts,
        "cases": [{"contract": case, "result": result} for case, result in zip(cases, results)],
        "limitations": [
            "The operator confirms the selected controls; chart counts/axes do not prove all filter identities.",
            "Count-only entity contracts do not establish which individual entities should have been returned.",
            "Extra means beyond declared current-view inputs, not unauthorized access or never read by code.",
            "Only fresh fetch responses consumed as JSON/text or linked to normal WebCrypto decryption are supported.",
            "XHR, workers, cloned responses, new response formats and cached-only states may remain unverified.",
            "No financial stock values, raw bodies, keys, credentials or URL queries are intentionally persisted.",
            "No backend inventory, numeric accuracy, cross-role/tenant, negative-path or rate-limit certification.",
        ],
    }
    (output / "assessment.json").write_text(
        json.dumps(summary, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    lines = ["# API current-view regression", "", f"Result: {summary['status']}", ""]
    for result in results:
        lines.extend([f"## {result['name']}: {result['status']}", "",
                      f"Endpoint: `{result['path']}`", ""])
        lines.extend(f"- {issue}" for issue in result["issues"])
        if "received_stock_slots" in result:
            lines.append(f"- Received stock-value slots: {result['received_stock_slots']}")
            lines.append(f"- Additional entity count: {result['additional_entity_count']}")
            breakdown = dict(Counter(
                f'{measure}/{year}' for _, measure, year in result['surplus_coordinates']
            ))
            lines.append(f"- Additional coordinate breakdown: {breakdown}")
        lines.append("")
    lines.extend(["## Limits", ""] + [f"- {text}" for text in summary["limitations"]])
    (output / "assessment.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary


def run_api_regression(args, sync_playwright, playwright_error):
    try:
        cases = load_cases(args.api_cases)
        observer = Path(__file__).with_name("api_observer.js").read_text(encoding="utf-8")
        parts = urlsplit(args.url)
        config = {"approvedOrigin": f"{parts.scheme}://{parts.netloc}",
                  "paths": sorted({case["path"] for case in cases})}
        script = f"({observer})({json.dumps(config)});"
        target_origin = origin(args.url)
        stopped = []
        results = []

        def observe(response):
            item = first_party_api_observation(response, target_origin)
            if item and item["status"] in (403, 429):
                stopped.append(item["status"])

        with sync_playwright() as playwright:
            options = {"headless": False}
            if args.browser_executable:
                options["executable_path"] = args.browser_executable
            browser = playwright.chromium.launch(**options)
            context = None
            try:
                context = browser.new_context(accept_downloads=False, service_workers="block")
                context.add_init_script(script=script)
                page = context.new_page()
                page.on("response", observe)
                page.goto(args.url, wait_until="domcontentloaded", timeout=30000)
                input("Sign in with the approved test account, then press Enter: ")
                for index, case in enumerate(cases):
                    if stopped:
                        raise RuntimeError(f"Stopped after first-party API HTTP {stopped[0]}")
                    if origin(page.url.split("#", 1)[0]) != target_origin:
                        raise RuntimeError("Return to the approved application after signing in")
                    armed = page.evaluate("""({id, path}) => {
                        if (!window.__apiRegression) return false;
                        window.__apiRegression.begin(id, path);
                        return true;
                    }""", {"id": index, "path": case["path"]})
                    if not armed:
                        raise RuntimeError("Could not install the response observer")
                    print(f"\n{case['name']} -- #{case['route']}\n{case['instructions']}")
                    input("Trigger a fresh request, wait for the chart to settle, then press Enter: ")
                    page.wait_for_timeout(250)
                    if stopped:
                        raise RuntimeError(f"Stopped after first-party API HTTP {stopped[0]}")
                    validate_page_route(page.url, target_origin, case["route"])
                    snapshot = page.evaluate("""() => window.__apiRegression
                        ? window.__apiRegression.snapshot() : {events: []}""")
                    charts = []
                    for frame in page.frames:
                        if (not frame.url.startswith("https://") or
                                origin(frame.url.split("#", 1)[0]) != target_origin):
                            continue
                        chart = frame.evaluate(CHART_SHAPE_SCRIPT, {"chartId": case["chart_id"]})
                        if chart is not None:
                            charts.append(chart)
                    result = compare_case(case, snapshot, charts[0] if len(charts) == 1 else None)
                    results.append(result)
                    print(f"{result['status']}: {'; '.join(result['issues']) or 'Sample contract matched'}")
            finally:
                try:
                    for open_page in context.pages if context is not None else []:
                        for frame in open_page.frames:
                            if frame.url.startswith("https://") and origin(
                                frame.url.split("#", 1)[0]
                            ) == target_origin:
                                frame.evaluate("""() => {
                                    if (window.__apiRegression) window.__apiRegression.restore();
                                }""")
                finally:
                    browser.close()
        summary = write_report(args.output, cases, results)
    except (ValueError, RuntimeError, OSError, EOFError, playwright_error) as exc:
        print(f"API regression incomplete: {exc}", file=sys.stderr)
        return 2
    print(f"API regression: {summary['status']}. Report: {args.output}")
    if any(result["status"] == "unverified" for result in results):
        return 2
    return 1 if any(result["status"] == "mismatch" for result in results) else 0
