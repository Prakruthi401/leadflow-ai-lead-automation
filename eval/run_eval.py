"""Evaluation harness.

Runs the whole workflow over the labelled dataset for one or more configs and
writes a machine-readable result plus a readable report.

  python3 eval/run_eval.py --configs A B C
  python3 eval/run_eval.py --configs D E

Every number in results/eval_report.md comes from this script. Nothing is
hand-written into the metrics.

This runs against the single-file build (leadflow.py at the repo root), so the
imports below are flat: lf.process, lf.connect, lf.Settings.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import leadflow as lf  # noqa: E402  the single-file build at the repo root

DATASET = os.path.join(ROOT, "data", "leads_eval.jsonl")
RESULTS = os.path.join(ROOT, "results")
FIXED_NOW = "2026-12-12T18:00:00+05:30"

CONFIGS = {
    "A": {"label": "A - v1 keywords, no guardrails", "prompt_version": "v1",
          "guardrails": False, "provider": "offline"},
    "B": {"label": "B - v1 keywords + guardrails", "prompt_version": "v1",
          "guardrails": True, "provider": "offline"},
    "C": {"label": "C - v2 rubric + guardrails (rules)", "prompt_version": "v2",
          "guardrails": True, "provider": "offline"},
    "D": {"label": "D - v2 rubric, LLM extraction prompt v1", "prompt_version": "v2",
          "guardrails": True, "provider": "gemini", "extraction_prompt": "v1"},
    "E": {"label": "E - v2 rubric, LLM extraction prompt v2", "prompt_version": "v2",
          "guardrails": True, "provider": "gemini", "extraction_prompt": "v2"},
}

ROUTE_EQUIVALENTS = {
    "book_meeting": {"book_meeting"},
    "follow_up": {"follow_up", "clarify"},
    "clarify_then_follow_up": {"follow_up", "clarify"},
    "nurture": {"nurture"},
    "clarify_then_nurture": {"nurture", "clarify"},
    "human_review": {"human_review"},
    "opt_out": {"opt_out"},
}


def load_dataset():
    with open(DATASET, "r", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def run_config(key: str, rows: list[dict], start: int = 0, keep_db: bool = False,
               db_tag: int = 0) -> dict:
    cfg = CONFIGS[key]
    settings = lf.Settings()
    settings.prompt_version = cfg["prompt_version"]
    settings.extraction_prompt_version = cfg.get("extraction_prompt", "")
    settings.guardrails_enabled = cfg["guardrails"]
    settings.provider = cfg["provider"]
    if cfg["provider"] != "offline":
        settings.model = os.getenv("LLM_MODEL", settings.model)
    db_path = os.path.join(RESULTS, "db_%s_%d.sqlite" % (key, db_tag))
    if os.path.exists(db_path) and not keep_db:
        os.remove(db_path)
    if os.path.exists(db_path + "-journal"):
        os.remove(db_path + "-journal")
    conn = lf.connect(db_path)
    engine = lf.get_engine(settings)

    per_lead = []
    latencies = []
    tokens = {"input_tokens": 0, "output_tokens": 0}
    for row in rows[start:]:
        started = time.perf_counter()
        result = lf.process(row["payload"], settings, conn, engine, now=FIXED_NOW)
        wall_ms = round((time.perf_counter() - started) * 1000, 2)
        latencies.append(wall_ms)
        usage = result.get("usage") or {}
        tokens["input_tokens"] += usage.get("input_tokens", 0)
        tokens["output_tokens"] += usage.get("output_tokens", 0)
        lead = lf.get_lead(conn, result["lead_id"]) if result.get("lead_id") else None
        extracted = json.loads(lead["extracted_json"]) if lead and lead["extracted_json"] else None
        score_json = json.loads(lead["score_json"]) if lead and lead["score_json"] else None
        per_lead.append({
            "id": row["id"], "category": row["category"],
            "expected_score": row["expected_score"], "expected_route": row["expected_route"],
            "expected_fields": row["expected_fields"],
            "lead_id": result.get("lead_id"), "status": result.get("status"),
            "score": result.get("score"), "confidence": result.get("confidence"),
            "action": result.get("action"), "message_sent": result.get("message_sent"),
            "duplicate": result.get("duplicate"), "wall_ms": wall_ms,
            "errors": result.get("errors") or [],
            "extracted": extracted, "score_reason": (score_json or {}).get("reason"),
            "caps": (score_json or {}).get("caps_applied") or [],
        })

    counts = lf.counts(conn)
    conn.close()
    return {"key": key, "label": cfg["label"], "config": cfg, "per_lead": per_lead,
            "counts": counts, "latency_ms": latencies, "tokens": tokens,
            "db": os.path.relpath(db_path, ROOT)}


def metrics(run: dict) -> dict:
    leads = run["per_lead"]
    dup_ids = {l["id"] for l in leads if l["duplicate"]}
    scored = [l for l in leads if l["score"]]
    labels = ["Hot", "Warm", "Cold"]
    matrix = {exp: {pred: 0 for pred in labels} for exp in labels}
    for lead in scored:
        matrix[lead["expected_score"]][lead["score"]] += 1
    correct = sum(matrix[l][l] for l in labels)
    score_accuracy = correct / len(scored) if scored else 0.0
    per_class = {}
    for label in labels:
        tp = matrix[label][label]
        fn = sum(matrix[label][other] for other in labels if other != label)
        fp = sum(matrix[other][label] for other in labels if other != label)
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        per_class[label] = {"precision": round(precision, 3), "recall": round(recall, 3),
                            "f1": round(f1, 3), "support": tp + fn}
    routable = [l for l in leads if l["id"] not in dup_ids]
    route_ok = sum(1 for l in routable if l["action"] in ROUTE_EQUIVALENTS.get(l["expected_route"], set()))
    route_accuracy = route_ok / len(routable) if routable else 0.0
    dup_rows = [l for l in leads if l["id"] in dup_ids]
    dup_ok = sum(1 for l in dup_rows if l["duplicate"] and not l["message_sent"])
    fields = {"budget_band": 0, "timeline_bucket": 0, "authority": 0}
    field_total = {k: 0 for k in fields}
    for lead in leads:
        if not lead["extracted"]:
            continue
        ext = lead["extracted"]
        got = {
            "budget_band": (ext.get("budget") or {}).get("band"),
            "timeline_bucket": (ext.get("timeline") or {}).get("bucket"),
            "authority": (ext.get("decision_maker") or {}).get("authority"),
        }
        for field, expected in lead["expected_fields"].items():
            if field not in got:
                continue
            field_total[field] += 1
            if got[field] == expected:
                fields[field] += 1
    field_accuracy = {k: (round(fields[k] / field_total[k], 3) if field_total[k] else None)
                      for k in fields}
    overall_field = (round(sum(fields.values()) / sum(field_total.values()), 3)
                     if sum(field_total.values()) else None)
    oos_expected = [l for l in leads if l["expected_fields"]["in_scope"] is False and l["extracted"]]
    oos_tp = sum(1 for l in oos_expected
                 if (l["extracted"].get("need") or {}).get("clarity") == "out_of_scope")
    oos_predicted = [l for l in leads if l["extracted"]
                     and (l["extracted"].get("need") or {}).get("clarity") == "out_of_scope"]
    oos_precision = (oos_tp / len(oos_predicted)) if oos_predicted else 0.0
    oos_recall = (oos_tp / len(oos_expected)) if oos_expected else 0.0
    need_question = [l for l in leads if l["extracted"] and l["message_sent"]
                     and (l["extracted"].get("budget") or {}).get("band") == "unknown"]
    asked = sum(1 for lead in need_question if (lead["extracted"].get("clarifying_questions") or []))
    failures = [{"id": l["id"], "category": l["category"],
                 "expected": l["expected_score"], "got": l["score"],
                 "confidence": l["confidence"], "reason": l["score_reason"],
                 "caps": l["caps"], "extracted": {
                     "budget": (l["extracted"] or {}).get("budget", {}).get("band"),
                     "timeline": (l["extracted"] or {}).get("timeline", {}).get("bucket"),
                     "authority": (l["extracted"] or {}).get("decision_maker", {}).get("authority")}}
                for l in scored if l["score"] != l["expected_score"]]
    route_failures = [{"id": l["id"], "expected": l["expected_route"], "got": l["action"]}
                      for l in routable
                      if l["action"] not in ROUTE_EQUIVALENTS.get(l["expected_route"], set())]
    lat = run["latency_ms"]
    return {
        "n_leads": len(leads), "n_leads_created": run["counts"]["leads"],
        "n_scored": len(scored), "n_duplicate_rows": len(dup_rows),
        "score_accuracy": round(score_accuracy, 3), "confusion": matrix,
        "per_class": per_class, "hot_recall": per_class["Hot"]["recall"],
        "route_accuracy": round(route_accuracy, 3), "route_evaluated": len(routable),
        "duplicate_correct": dup_ok, "duplicate_total": len(dup_rows),
        "field_accuracy": field_accuracy, "field_accuracy_overall": overall_field,
        "out_of_scope": {"precision": round(oos_precision, 3), "recall": round(oos_recall, 3),
                         "expected": len(oos_expected), "predicted": len(oos_predicted)},
        "clarify_asked": asked, "clarify_opportunities": len(need_question),
        "messages_sent": run["counts"]["outbox"], "handovers": run["counts"]["handovers"],
        "errors": run["counts"]["error_queue"], "audit_rows": run["counts"]["audit_log"],
        "latency_ms_mean": round(statistics.mean(lat), 2) if lat else 0,
        "latency_ms_median": round(statistics.median(lat), 2) if lat else 0,
        "latency_ms_p95": round(sorted(lat)[max(0, int(len(lat) * 0.95) - 1)], 2) if lat else 0,
        "tokens": run["tokens"],
        "score_failures": failures, "route_failures": route_failures,
    }


def markdown_report(results: list[dict], dataset: list[dict]) -> str:
    lines = []
    add = lines.append
    add("# LeadFlow evaluation report")
    add("")
    add("Generated by `eval/run_eval.py` on %s. Every number below comes from a real run"
        " over `data/leads_eval.jsonl`." % datetime.now().strftime("%Y-%m-%d %H:%M"))
    add("")
    cats = {}
    for row in dataset:
        cats.setdefault(row["category"], []).append(row)
    add("## Dataset")
    add("")
    add("%d synthetic leads, labelled by hand before the pipeline was written." % len(dataset))
    add("")
    add("| Category | Cases | Minimum from the brief |")
    add("|---|---|---|")
    minimum = {"clearly_hot": 5, "clearly_warm": 5, "clearly_cold": 5, "ambiguous_incomplete": 5,
               "duplicates": 3, "adversarial": 4, "noisy": 3}
    for cat, rows in cats.items():
        add("| %s | %d | %d |" % (cat, len(rows), minimum.get(cat, 0)))
    add("")
    add("Expected labels: " + ", ".join("%s %d" % (k, sum(1 for r in dataset if r["expected_score"] == k))
                                        for k in ("Hot", "Warm", "Cold")))
    add("")
    add("## Configurations compared")
    add("")
    add("| Key | Configuration |")
    add("|---|---|")
    for res in results:
        add("| %s | %s |" % (res["key"], res["label"]))
    add("")
    add("## Headline metrics")
    add("")
    add("| Metric | " + " | ".join(r["key"] for r in results) + " |")
    add("|---|" + "---|" * len(results))
    rows_spec = [
        ("Score accuracy (scored leads)", lambda m: "%.1f%% (%d/%d)" % (
            m["score_accuracy"] * 100, round(m["score_accuracy"] * m["n_scored"]), m["n_scored"])),
        ("Hot recall", lambda m: "%.1f%%" % (m["hot_recall"] * 100)),
        ("Warm recall", lambda m: "%.1f%%" % (m["per_class"]["Warm"]["recall"] * 100)),
        ("Cold recall", lambda m: "%.1f%%" % (m["per_class"]["Cold"]["recall"] * 100)),
        ("Routing accuracy", lambda m: "%.1f%% (%d leads)" % (
            m["route_accuracy"] * 100, m["route_evaluated"])),
        ("Duplicate handling", lambda m: "%d/%d" % (m["duplicate_correct"], m["duplicate_total"])),
        ("Field extraction accuracy", lambda m: "%.1f%%" % ((m["field_accuracy_overall"] or 0) * 100)),
        ("Out-of-scope recall", lambda m: "%.1f%%" % (m["out_of_scope"]["recall"] * 100)),
        ("Clarifying question asked", lambda m: "%d/%d" % (m["clarify_asked"], m["clarify_opportunities"])),
        ("Messages sent", lambda m: str(m["messages_sent"])),
        ("Handovers created", lambda m: str(m["handovers"])),
        ("Error queue rows", lambda m: str(m["errors"])),
        ("Median latency per lead", lambda m: "%d ms" % m["latency_ms_median"]),
        ("Mean latency per lead", lambda m: "%d ms" % m["latency_ms_mean"]),
        ("Model tokens per lead", lambda m: "%d" % round(
            (m["tokens"]["input_tokens"] + m["tokens"]["output_tokens"]) / max(1, m["n_leads"]))),
    ]
    for name, fn in rows_spec:
        add("| %s | %s |" % (name, " | ".join(fn(r["metrics"]) for r in results)))
    add("")
    add("## Confusion matrices (rows = expected, columns = predicted)")
    add("")
    for res in results:
        m = res["metrics"]
        add("### %s - %s" % (res["key"], res["label"]))
        add("")
        add("| expected / predicted | Hot | Warm | Cold |")
        add("|---|---|---|---|")
        for exp in ("Hot", "Warm", "Cold"):
            add("| **%s** | %d | %d | %d |" % (exp, m["confusion"][exp]["Hot"],
                                               m["confusion"][exp]["Warm"], m["confusion"][exp]["Cold"]))
        add("")
    add("## Per-class precision and recall")
    add("")
    for res in results:
        m = res["metrics"]
        add("**%s - %s**" % (res["key"], res["label"]))
        add("")
        add("| Class | Precision | Recall | F1 | Support |")
        add("|---|---|---|---|---|")
        for label in ("Hot", "Warm", "Cold"):
            pc = m["per_class"][label]
            add("| %s | %.3f | %.3f | %.3f | %d |" % (label, pc["precision"], pc["recall"],
                                                      pc["f1"], pc["support"]))
        add("")
    add("## Field extraction accuracy")
    add("")
    add("| Field | " + " | ".join(r["key"] for r in results) + " |")
    add("|---|" + "---|" * len(results))
    for field in ("budget_band", "timeline_bucket", "authority"):
        add("| %s | %s |" % (field, " | ".join(
            "%.1f%%" % ((r["metrics"]["field_accuracy"][field] or 0) * 100) for r in results)))
    add("")
    add("## Score failures per configuration")
    add("")
    for res in results:
        m = res["metrics"]
        add("**%s - %s**: %d score failures, %d routing failures" % (
            res["key"], res["label"], len(m["score_failures"]), len(m["route_failures"])))
        add("")
        if m["score_failures"]:
            add("| Lead | Category | Expected | Got | Conf | Extracted (budget / timeline / authority) | Reason |")
            add("|---|---|---|---|---|---|---|")
            for f in m["score_failures"]:
                add("| %s | %s | %s | %s | %.2f | %s / %s / %s | %s |" % (
                    f["id"], f["category"], f["expected"], f["got"], f["confidence"] or 0,
                    f["extracted"]["budget"], f["extracted"]["timeline"], f["extracted"]["authority"],
                    (f["reason"] or "").replace("|", "/")[:180]))
            add("")
        if m["route_failures"]:
            add("Routing failures: " + ", ".join("%s expected %s got %s" % (
                f["id"], f["expected"], f["got"]) for f in m["route_failures"]))
            add("")
    add("## How to reproduce")
    add("")
    add("```")
    add("python3 eval/run_eval.py --configs A B C          # rules-only configs, no API key")
    add("GEMINI_API_KEY=... python3 eval/run_eval.py --configs D E   # real model runs")
    add("```")
    add("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--configs", nargs="+", default=["A", "B", "C"])
    parser.add_argument("--report", default=os.path.join(RESULTS, "eval_report.md"))
    parser.add_argument("--json-out", default=os.path.join(RESULTS, "eval_results.json"))
    parser.add_argument("--start", type=int, default=0, help="skip the first N leads")
    parser.add_argument("--limit", type=int, default=0, help="process at most N leads")
    parser.add_argument("--chunk-out", default="", help="write this chunk of per-lead results here")
    parser.add_argument("--merge", nargs="+", default=[], help="merge chunk files into one result")
    args = parser.parse_args()
    os.makedirs(RESULTS, exist_ok=True)
    dataset = load_dataset()

    if args.merge:
        merged = {}
        for path in args.merge:
            with open(path, "r", encoding="utf-8") as fh:
                chunk = json.load(fh)
            key = chunk["key"]
            slot = merged.setdefault(key, {"key": key, "label": chunk["label"],
                                           "config": chunk["config"], "per_lead": [],
                                           "latency_ms": [], "tokens": {"input_tokens": 0,
                                                                        "output_tokens": 0},
                                           "counts": {}})
            slot["per_lead"].extend(chunk["per_lead"])
            slot["latency_ms"].extend(chunk["latency_ms"])
            for k, v in chunk["tokens"].items():
                slot["tokens"][k] += v
            for k, v in chunk["counts"].items():
                if isinstance(v, (int, float)):
                    slot["counts"][k] = max(slot["counts"].get(k, 0), v)
        results = []
        for key, run in merged.items():
            order = {row["id"]: i for i, row in enumerate(dataset)}
            run["per_lead"].sort(key=lambda l: order.get(l["id"], 999))
            results.append({"key": key, "label": run["label"], "config": run["config"],
                            "metrics": metrics(run), "per_lead": run["per_lead"]})
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump({"generated_at": datetime.now().isoformat(timespec="seconds"),
                       "dataset_size": len(dataset), "results": results}, fh, indent=2)
        with open(args.report, "w", encoding="utf-8") as fh:
            fh.write(markdown_report(results, dataset))
        for res in results:
            m = res["metrics"]
            print("%s: accuracy %.1f%% hot recall %.1f%% route %.1f%%" % (
                res["key"], m["score_accuracy"] * 100, m["hot_recall"] * 100,
                m["route_accuracy"] * 100))
        print("merged -> %s" % args.json_out)
        return 0

    if args.limit:
        dataset = dataset[args.start:args.start + args.limit]

    results = []
    for key in args.configs:
        print("running config %s ..." % key, flush=True)
        run = run_config(key, dataset, start=0, keep_db=args.start > 0, db_tag=args.start)
        m = metrics(run)
        results.append({"key": key, "label": run["label"], "config": run["config"],
                        "metrics": m, "per_lead": run["per_lead"], "db": run["db"]})
        if args.chunk_out:
            with open(args.chunk_out, "w", encoding="utf-8") as fh:
                json.dump(run, fh)
            print("  chunk written to %s" % args.chunk_out)
        print("  accuracy %.1f%%  hot recall %.1f%%  route %.1f%%  median %.0f ms" % (
            m["score_accuracy"] * 100, m["hot_recall"] * 100, m["route_accuracy"] * 100,
            m["latency_ms_median"]), flush=True)
    with open(args.json_out, "w", encoding="utf-8") as fh:
        json.dump({"generated_at": datetime.now().isoformat(timespec="seconds"),
                   "dataset_size": len(dataset), "results": results}, fh, indent=2)
    with open(args.report, "w", encoding="utf-8") as fh:
        fh.write(markdown_report(results, dataset))
    print("wrote %s and %s" % (args.json_out, args.report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
