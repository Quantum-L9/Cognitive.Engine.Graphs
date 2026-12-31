"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, l9-domain-intelligence-expansion-01, proof, scoring]
owner: engine-team
status: active
--- /L9_META ---

The scoring rule and the decision rule of PREREG.md, as one program. Nobody judges an answer.

    python3 -I score.py --questions QUESTIONS.jsonl --key KEY.jsonl --corpus DIR --runs RUNS.jsonl --build BUILD.jsonl

``RUNS.jsonl`` holds one object a run: ``arm``, ``q``, ``n`` (1 to 3), ``answer`` (the final message),
``first_input`` and ``last_input`` (all input tokens of the first and last model request, cached ones
included), ``last_output`` (output tokens of the last request) and ``tool_calls``. ``BUILD.jsonl``
holds one object a step: ``step``, ``arms`` (who uses what it built) and ``tokens``, null when the step
was not metered.

One row of an answer is one of three things, in this order:

* unsupported, when it is not exactly the four fields, or its value is not on the cited line or one of
  the two lines on either side of it;
* matched, when repository, path and value equal a key item. The same item again counts once;
* unsupported, in every other case. The key is complete, so a row that is not in it is wrong.
"""

import argparse
import json
import sys
from pathlib import Path
from statistics import fmean, median

ARMS, RUNS = ("A", "B", "C"), (1, 2, 3)
FIELDS = {"repository": str, "path": str, "line": int, "value": str}
WINDOW = 2  # lines on either side of the cited one
HORIZON = 300  # questions over which the build is spread
EQUAL, BETTER = 0.05, 0.10  # correctness
CHEAPER, TOLERANCE = 0.70, 1.05  # cost ratios
CHEAPER_ON, BETTER_ON = 6, 3  # of the 8 questions of the join stratum
EPSILON = 1e-9


class NotMeasured(ValueError):
    """A run is missing or repeated. Nothing else stops the scoring."""


def records(path):
    rows = [json.loads(line) for line in Path(path).read_text("utf-8").splitlines() if line.strip()]
    return [row for row in rows if "_l9_meta" not in row]


def parse(answer):
    """The rows of a final message, or None when it is not one JSON array. Text around it is ignored."""
    start, end = answer.find("["), answer.rfind("]")
    try:
        rows = json.loads(answer[start : end + 1]) if 0 <= start < end else None
    except (ValueError, RecursionError):
        return None
    return rows if isinstance(rows, list) else None


def well_formed(row):
    return isinstance(row, dict) and row.keys() == FIELDS.keys() and all(type(row[name]) is kind for name, kind in FIELDS.items())


def cited(row, corpus):
    """Is the value where the row says it is? A path that cannot be resolved or read holds nothing."""
    root = Path(corpus).resolve()
    try:
        path = (root / row["repository"] / row["path"]).resolve()
        inside = row["value"] and path.is_relative_to(root) and path.is_file()
        lines = path.read_text("utf-8", errors="replace").splitlines() if inside else []
    except (OSError, ValueError, RuntimeError):
        return False
    if not 0 < row["line"] <= len(lines):
        return False
    return any(row["value"] in text for text in lines[max(0, row["line"] - 1 - WINDOW) : row["line"] + WINDOW])


def score(answer, items, corpus):
    """``items`` is the key of one question: a set of (repository, path, value), never empty."""
    rows, matched, unsupported = parse(answer), set(), 0
    for row in rows or []:
        good = well_formed(row) and cited(row, corpus)
        identity = (row["repository"], row["path"], row["value"]) if good else None
        if identity in items:
            matched.add(identity)
        else:
            unsupported += 1
    recall = len(matched) / len(items)
    precision = len(matched) / (len(matched) + unsupported) if matched else 0.0
    f1 = 2 * precision * recall / (precision + recall) if matched else 0.0
    return {"f1": f1, "matched": len(matched), "readable": rows is not None, "unsupported": unsupported}


def blind(answer, corpus):
    """What a person may read before the verdict: no field or value that only one arm could produce."""
    keep = [row for row in parse(answer) or [] if well_formed(row) and cited(row, corpus)]
    return sorted(keep, key=lambda row: (row["repository"], row["path"], row["line"], row["value"]))


def tokens(run, start):
    """What a run added to its context, plus what its arm's prompt has over arm A's."""
    return run["last_input"] + run["last_output"] - start


def build_cost(build, arm):
    """Tokens spent on what the arm uses; None when a step was not metered, or B or C recorded none."""
    steps = [row["tokens"] for row in build if arm in row["arms"]]
    return None if None in steps or (not steps and arm != "A") else sum(steps)


def summarize(questions, key, corpus, runs):
    """(arm, question) -> medians over the three runs. A missing or repeated run is refused."""
    found = {(run["arm"], run["q"], run["n"]): run for run in runs}
    wanted = {(arm, row["q"], n) for arm in ARMS for row in questions for n in RUNS}
    if found.keys() != wanted or len(runs) != len(wanted):
        msg = f"not measured: {len(wanted - found.keys())} runs missing, {len(runs) - len(found)} repeated"
        raise NotMeasured(msg)
    table = {}
    for question in (row["q"] for row in questions):
        items = {(row["repository"], row["path"], row["value"]) for row in key if row["q"] == question}
        start = median(found["A", question, n]["first_input"] for n in RUNS)
        for arm in ARMS:
            mine = [found[arm, question, n] for n in RUNS]
            scores = [score(run["answer"], items, corpus) for run in mine]
            table[arm, question] = {
                "calls": median(run["tool_calls"] for run in mine),
                "f1": median(row["f1"] for row in scores),
                "tokens": median(tokens(run, start) for run in mine),
                "unsupported": median(row["unsupported"] for row in scores),
            }
    return table


def decide(questions, table, build):
    """The claim rule. One word comes out: leverage, or no demonstrated leverage."""
    join = [row["q"] for row in questions if row["stratum"] == "join"]
    single = [row["q"] for row in questions if row["stratum"] == "single"]
    cost = {arm: build_cost(build, arm) for arm in ARMS}

    def over(measure, arm, which, how=sum):
        return how(table[arm, question][measure] for question in which)

    result = {"build_tokens": cost, "comparisons": {}}
    if None in cost.values():
        return result | {"verdict": "no demonstrated leverage", "why": "the build was not metered in full"}
    share = {arm: cost[arm] / HORIZON for arm in ARMS}  # of the build, for one question
    spent = {arm: over("tokens", arm, join) + len(join) * share[arm] for arm in ARMS}
    for other in ("A", "B"):
        gain = over("f1", "C", join, fmean) - over("f1", other, join, fmean)
        clean = over("unsupported", "C", join) <= over("unsupported", other, join)
        calls = over("calls", "C", join) <= TOLERANCE * over("calls", other, join) + EPSILON
        cheaper_on = sum(table["C", q]["tokens"] + share["C"] < table[other, q]["tokens"] + share[other] for q in join)
        better_on = sum(table["C", q]["f1"] > table[other, q]["f1"] + EPSILON for q in join)
        by_cost = gain >= -EQUAL - EPSILON and spent["C"] <= CHEAPER * spent[other] + EPSILON and cheaper_on >= CHEAPER_ON
        by_quality = gain >= BETTER - EPSILON and spent["C"] <= TOLERANCE * spent[other] + EPSILON and better_on >= BETTER_ON
        result["comparisons"][f"C over {other}"] = {
            "beats": clean and calls and (by_cost or by_quality),
            "better_on": better_on,
            "by_cost": by_cost,
            "by_quality": by_quality,
            "calls_ok": calls,
            "cheaper_on": cheaper_on,
            "correctness_gain": round(gain, 4),
            "token_ratio": round(spent["C"] / spent[other], 4) if spent[other] > 0 else None,
            "unsupported_ok": clean,
        }
    harm = over("f1", "C", single, fmean) < over("f1", "A", single, fmean) - EQUAL - EPSILON
    elsewhere = over("tokens", "C", single) <= CHEAPER * over("tokens", "A", single)
    result |= {"control_harmed": harm, "control_cheaper_too": elsewhere}
    beats = all(row["beats"] for row in result["comparisons"].values())
    won = beats and not harm and not elsewhere
    why = "the claim rule holds" if won else "the claim rule does not hold"
    if beats and not won:
        why = "worse on the control questions" if harm else "as cheap where the graph holds nothing, so the graph is not the cause"
    return result | {"verdict": "leverage" if won else "no demonstrated leverage", "why": why}


def main():
    parser = argparse.ArgumentParser(description="Score the runs and apply the claim rule.")
    for name in ("questions", "key", "corpus", "runs", "build"):
        parser.add_argument(f"--{name}", required=True)
    args = parser.parse_args()
    questions = records(args.questions)
    try:
        table = summarize(questions, records(args.key), args.corpus, records(args.runs))
    except NotMeasured as error:
        sys.stdout.write(f"{error}\n")
        return 2
    for (arm, question), row in sorted(table.items()):
        sys.stdout.write(json.dumps({"arm": arm, "q": question, **row}, sort_keys=True) + "\n")
    sys.stdout.write(json.dumps(decide(questions, table, records(args.build)), sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
