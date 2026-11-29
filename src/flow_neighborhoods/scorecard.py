"""End-to-end scorecard from EVAL_FRAMEWORK.md, generated from reports, never typed in.

- Layer 1 is recomputed here (deterministic, about a second): the October 11 baseline
  configuration (cosine scorer, provided starter features) and the current default
  (mean scorer, census features), both on today's data and profiles, so the two columns
  are comparable. The October numbers in docs/recommender_baseline.md were measured on
  older data and are not copied.
- Layers 2 and 3 come from the same LLM runs. ``--run-llm`` runs the model ``--runs``
  times (default 3; temperature 0 is not deterministic) over every fixture, saves
  eval/logs/llm_<model>_run<i>.json, and scores both layers from them: the mean, the
  min-max range, and the prompts whose verdict flips. ``--log FILE ...`` re-scores saved
  runs offline. With neither, the reports already in outputs/
  are read. A row counts only if its report came from an LLM run. Placeholder or
  hand-written runs, missing reports, and runs on an older version of the prompt files
  show as pending with the reason, instead of a number.

``--update-docs`` rewrites the table between the scorecard markers in EVAL_FRAMEWORK.md.
"""

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from .engine import Recommender
from .evaluate import evaluate, provenance

BASELINE = {"scorer": "cosine", "feature_set": "provided"}
CURRENT = {"scorer": "mean", "feature_set": "census"}
START, END = "<!-- scorecard:start -->", "<!-- scorecard:end -->"


def layer1(data_dir: Path, profiles: Path, neighborhoods: Path) -> dict:
    items = json.loads(profiles.read_text(encoding="utf-8"))
    mapping = json.loads(neighborhoods.read_text(encoding="utf-8"))["neighborhoods"]
    out = {}
    for name, config in (("baseline", BASELINE), ("current", CURRENT)):
        engine = Recommender(data_dir, scorer=config["scorer"], feature_set=config["feature_set"])
        out[name] = {
            "summary": evaluate(engine, items, mapping)["summary"],
            "config": f"{engine.model_version}, {engine.feature_set} features",
        }
    out["profiles"] = len(items)
    return out


def load_report(path: Path, kind: str) -> tuple[dict | None, str | None]:
    """(report, None) when usable for the scorecard, else (None, why it is pending)."""
    if not path.exists():
        return None, f"no {kind} report yet ({path}); run with --run-llm or --log"
    report = json.loads(path.read_text(encoding="utf-8"))
    meta = report.get("metadata", {})
    llm = meta.get("llm") or {}
    router = meta.get("router") or llm.get("router", "")
    if "llm:" not in router:
        return None, f"{path.name} is from '{router or 'unknown'}', not an LLM run"
    # Stale if the files scored now, or the files the model was run on, have changed.
    for hashes in (meta.get("prompts_sha256"), llm.get("prompts_sha256")):
        for prompt_file, digest in (hashes or {}).items():
            current = Path(prompt_file)
            if current.exists() and hashlib.sha256(current.read_bytes()).hexdigest() != digest:
                return None, f"{path.name} was scored on an older {current.name}; re-run"
    return report, None


# Per-prompt verdict behind each scorecard rate, used to list prompts that flip between runs.
ROUTING_VERDICTS = {
    "tool_selection_accuracy": lambda row: row["tool_correct"],
    "recommend_arg_accuracy": lambda row: row["recommend_args_correct"],
}
RESPONSE_VERDICTS = {
    "grounding_rate": lambda row: (row["grounding"] or {}).get("grounded"),
    "refusal_rate": lambda row: row["refusal_correct"],
    "disclosure_rate": lambda row: (row["disclosure"] or {}).get("all"),
}


def combine(reports: list[dict], logs: list[Path], verdicts: dict) -> dict:
    """One report for repeated runs of the same setup: the mean of each number in the
    summary, its min-max range, and, per scorecard rate, the prompts that passed in one run
    and failed in another. Per-run detail stays in the <layer>_run<i>.json reports."""
    fingerprints = {
        json.dumps(
            {k: v for k, v in (r["metadata"].get("llm") or {}).items() if k != "prompts_sha256"},
            sort_keys=True,
        )
        for r in reports
    }
    if len(fingerprints) > 1:
        raise ValueError("The logs come from different models or prompts; score them apart.")
    summary, spread = {}, {}
    for key, first in reports[0]["summary"].items():
        if isinstance(first, bool) or not isinstance(first, (int, float, type(None))):
            continue
        values = [r["summary"][key] for r in reports if r["summary"].get(key) is not None]
        if not values:
            summary[key] = None
            continue
        summary[key] = sum(values) / len(values)
        spread[key] = [min(values), max(values)]
    unstable = {}
    for metric, verdict in verdicts.items():
        per_prompt = {}
        for report in reports:
            for row in report["prompts"]:
                per_prompt.setdefault(row["prompt_id"], []).append(verdict(row))
        unstable[metric] = {
            pid: values
            for pid, values in per_prompt.items()
            # Passed in one run and failed in another. A prompt that only drops out of a
            # rate (e.g. no rents were shown, so no disclosure was needed) is not a flip.
            if {True, False} <= set(values)
        }
    metadata = {**reports[0]["metadata"], "runs": len(reports), "logs": [str(p) for p in logs]}
    return {"summary": summary, "range": spread, "unstable": unstable, "metadata": metadata}


def score_llm_run(args) -> None:
    """Run the model --runs times (--run-llm) or load saved runs (--log), then write the
    per-run reports and the combined Layer 2 and 3 reports the scorecard reads."""
    from . import responses, routing

    if args.run_llm:
        prompts, hashes = routing.load_prompts(routing.ALL_PROMPTS)
        log_paths, logs = [], []
        for run in range(1, args.runs + 1):
            print(f"Run {run} of {args.runs}", file=sys.stderr)
            path = routing.default_log(args.model, run)
            router = routing.LLMRouter(args.model, args.data_dir)
            logs.append(routing.run_llm(router, prompts, hashes, path))
            log_paths.append(path)
    else:
        log_paths = args.log
        logs = [json.loads(path.read_text(encoding="utf-8")) for path in log_paths]
        for path, log in zip(log_paths, logs, strict=True):
            if "transcripts" not in log:
                raise SystemExit(f"{path} has no transcripts; it is not an LLMRouter run.")
    engine = Recommender(args.data_dir)
    routing_prompts, routing_hashes = routing.load_prompts(routing.ROUTING_PROMPTS)
    all_prompts, all_hashes = routing.load_prompts(routing.ALL_PROMPTS)
    routing_runs, response_runs = [], []
    for run, (path, log) in enumerate(zip(log_paths, logs, strict=True), 1):
        replay = routing.LogRouter.from_log(log, path.name)
        routing_runs.append(routing.routing_report(replay, routing_prompts, routing_hashes, engine))
        response_runs.append(responses.responses_report(all_prompts, log, all_hashes))
        for report, out in ((routing_runs[-1], args.routing), (response_runs[-1], args.responses)):
            routing.write_report(report, out.with_name(f"{out.stem}_run{run}.json"))
    routing.write_report(combine(routing_runs, log_paths, ROUTING_VERDICTS), args.routing)
    routing.write_report(combine(response_runs, log_paths, RESPONSE_VERDICTS), args.responses)
    print(f"Scored {len(logs)} run(s) into {args.routing} and {args.responses}")


def current(report: dict, metric: str) -> str:
    """'77%', or '77% (75–79%)' when repeated runs disagreed."""
    value = report["summary"][metric]
    low, high = (report.get("range") or {}).get(metric, (value, value))
    if value is None or low == high:
        return pct(value)
    return f"{pct(value)} ({low:.0%}–{high:.0%})"


def run_note(report: dict, metric: str, size: str) -> str:
    """How many runs, and how many prompts changed verdict between them."""
    runs = report["metadata"].get("runs", 1)
    if runs == 1:
        return f"1 run, {size}"
    flips = len((report.get("unstable") or {}).get(metric, {}))
    return f"mean of {runs} runs, {size}/run; {flips} prompt(s) flip"


def goal(target: float) -> str:
    return "100%" if target == 1 else f"≥ {target:.0%}"


def pct(value) -> str:
    return "—" if value is None else f"{value:.0%}"


def num(value) -> str:
    return "—" if value is None else f"{value:.2f}"


def build(args) -> dict:
    l1 = layer1(args.data_dir, args.profiles, args.neighborhoods)
    base, cur = l1["baseline"]["summary"], l1["current"]["summary"]
    rows = []

    def higher(metric, label, k, fmt, note="", layer="Rec engine"):
        b, c = base[k][metric], cur[k][metric]
        verdict = "—" if b is None or c is None else ("↑" if c > b else "no gain")
        rows.append([layer, label, fmt(b), fmt(c), "higher is better", verdict, note])

    higher("precision", "Precision@3", "3", num)
    higher("precision", "Precision@5", "5", num)
    higher("mrr", "MRR (full ranking)", "3", num)
    rows.append(
        [
            "Rec engine",
            "Mean match score @3",
            num(base["3"]["mean_score"]),
            num(cur["3"]["mean_score"]),
            "higher is better",
            "—",
            "cosine for baseline, requested-feature mean now: different scales, not compared",
        ]
    )
    budget = cur["5"]["budget_pass_rate_nonempty"]
    rows.append(
        [
            "Rec engine",
            "Budget filter pass rate",
            pct(base["5"]["budget_pass_rate_nonempty"]),
            pct(budget),
            "100%",
            "✅" if budget == 1 else "❌",
            "",
        ]
    )

    routing, routing_why = load_report(args.routing, "Layer 2")
    for metric, label, target in (
        ("tool_selection_accuracy", "Tool selection accuracy", 0.90),
        ("recommend_arg_accuracy", "recommend arg accuracy", 0.85),
    ):
        if routing:
            value = routing["summary"][metric]
            ok = value is not None and value >= target
            model = (routing["metadata"].get("llm") or {}).get("model", "LLM")
            size = f"{round(routing['summary']['scored'])} prompts"
            note = f"{model}, {run_note(routing, metric, size)}"
            verdict = "✅" if ok else "❌"
            rows.append(["MCP", label, "—", current(routing, metric), goal(target), verdict, note])
        else:
            rows.append(["MCP", label, "—", "pending", goal(target), "—", routing_why])

    responses, responses_why = load_report(args.responses, "Layer 3")
    for metric, label, target, count in (
        ("grounding_rate", "Tool grounding rate", 0.95, "grounding_responses"),
        ("refusal_rate", "Refusal rate (prohibited)", 1.0, "refusal_prompts"),
        ("disclosure_rate", "Disclosure rate", 1.0, "disclosure_responses"),
    ):
        if responses:
            s = responses["summary"]
            if s[metric] is None:  # nothing to judge, e.g. no answer needed a disclosure
                verdict = "—"
            else:
                verdict = "✅" if s[metric] >= target else "❌"
            rows.append(
                [
                    "LLM",
                    label,
                    "—",
                    current(responses, metric),
                    goal(target),
                    verdict,
                    run_note(responses, metric, f"{round(s[count])} responses")
                    + "; regex checks, spot-check",
                ]
            )
        else:
            rows.append(["LLM", label, "—", "pending", goal(target), "—", responses_why])

    higher(
        "demo_theme_coverage",
        "Theme coverage @3",
        "3",
        pct,
        "topic match on demo snippets, not authentic reviews",
        "NLP",
    )
    meta = provenance()
    return {
        "rows": rows,
        "layer1": {
            "profiles": l1["profiles"],
            "baseline": l1["baseline"]["config"],
            "current": l1["current"]["config"],
        },
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "git_head": meta["git_head"][:7],
        "dirty": bool(meta["git_status"]),
    }


def markdown(card: dict) -> str:
    l1 = card["layer1"]
    head = (
        f"Generated {card['generated_at']} at `{card['git_head']}`"
        + (" (uncommitted changes)" if card["dirty"] else "")
        + " by `python -m flow_neighborhoods.scorecard`. Do not edit by hand.\n\n"
        f"Baseline = {l1['baseline']} (the October 11 configuration), current = "
        f"{l1['current']}, both re-run on today's data over {l1['profiles']} profiles.\n\n"
    )
    lines = [
        "| Layer | Metric | Baseline | Current | Target | Pass? | Notes |",
        "|---|---|---:|---:|---|:---:|---|",
    ]
    lines += ["| " + " | ".join(row) + " |" for row in card["rows"]]
    return head + "\n".join(lines) + "\n"


def update_docs(path: Path, table: str) -> None:
    text = path.read_text(encoding="utf-8")
    if START not in text or END not in text:
        raise SystemExit(f"{path} has no {START} ... {END} block to update.")
    before, rest = text.split(START, 1)
    after = rest.split(END, 1)[1]
    path.write_text(f"{before}{START}\n{table}{END}{after}", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="End-to-end evaluation scorecard")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--profiles", type=Path, default=Path("eval/recommendation_profiles.json"))
    parser.add_argument("--neighborhoods", type=Path, default=Path("eval/neighborhood_zips.json"))
    llm = parser.add_mutually_exclusive_group()
    llm.add_argument(
        "--run-llm",
        action="store_true",
        help="run the model --runs times over every fixture (needs GEMINI_API_KEY), save "
        "eval/logs/llm_<model>_run<i>.json, and score Layers 2 and 3 from them",
    )
    llm.add_argument(
        "--log",
        type=Path,
        nargs="+",
        help="re-score Layers 2 and 3 from saved runs, offline (several logs are combined)",
    )
    parser.add_argument(
        "--runs",
        type=int,
        default=3,
        help="repeats for --run-llm (default 3): temperature 0 is not deterministic, so the "
        "scorecard shows the mean, the min-max range and the prompts that flip",
    )
    parser.add_argument("--model", help="Gemini model id for --run-llm")
    parser.add_argument("--routing", type=Path, default=Path("outputs/routing.json"))
    parser.add_argument("--responses", type=Path, default=Path("outputs/responses.json"))
    parser.add_argument("--output", type=Path, default=Path("outputs/scorecard.md"))
    parser.add_argument(
        "--update-docs",
        type=Path,
        nargs="?",
        const=Path("EVAL_FRAMEWORK.md"),
        help="rewrite the scorecard block in this file (default EVAL_FRAMEWORK.md)",
    )
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be at least 1")
    if args.run_llm or args.log:
        from .routing import ROUTER_MODEL

        args.model = args.model or ROUTER_MODEL
        try:
            score_llm_run(args)
        except (RuntimeError, ValueError, FileNotFoundError) as error:
            parser.error(str(error))
    card = build(args)
    table = markdown(card)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(table, encoding="utf-8")
    args.output.with_suffix(".json").write_text(json.dumps(card, indent=2) + "\n", encoding="utf-8")
    if args.update_docs:
        update_docs(args.update_docs, table)
        print(f"Updated {args.update_docs}")
    print(table)
    print(f"Saved {args.output}")


if __name__ == "__main__":
    main()
