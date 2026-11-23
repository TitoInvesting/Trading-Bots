"""Prompt versions with a test gate (2026-11-20; idea from Notion's "A New Shape for Work": version prompts, run evals).

Every instruction text an LLM agent uses is kept here with a status: testing -> production -> retired.
A version can only become production after it has passed a recorded eval run (a fixed list of cases with checks),
so a prompt edit cannot quietly change how a bot behaves. Nothing here touches money or limits.
No new tables: rows are log_events (actor 'prompt', kind config_change), the same way spend.py works.
"""
import hashlib
import json

import ledger_chain as lc

ACTOR = "prompt"
MIN_CASES = 5


def _events(conn, name):
    for (detail,) in conn.execute("SELECT detail FROM log_events WHERE actor = ? ORDER BY id", (ACTOR,)):
        d = json.loads(detail or "{}")
        if d.get("prompt_name") == name:
            yield d


def _add(conn, name, what, reasoning, now, **fields):
    conn.execute("INSERT INTO log_events (ts, actor, kind, reasoning, detail) VALUES (?,?,?,?,?)",
                 (now or lc.utc_now(), ACTOR, "config_change", reasoning, json.dumps(dict(prompt_name=name, what=what, **fields))))
    conn.commit()


def versions(conn, name):
    """{version: dict(text, sha, status, eval)} replayed from the log."""
    out = {}
    for d in _events(conn, name):
        v = d.get("version")
        if d["what"] == "register":
            out[v] = dict(text=d["text"], sha=d["sha"], status="testing", eval=None)
        elif d["what"] == "eval" and v in out:
            out[v]["eval"] = dict(passed=d["passed"], total=d["total"])
        elif d["what"] == "status" and v in out:
            out[v]["status"] = d["status"]
    return out


def register(conn, name, text, now=None):
    if not text or not text.strip():
        raise ValueError("prompt text is empty")
    v = max(versions(conn, name), default=0) + 1
    _add(conn, name, "register", f"prompt {name} v{v} registered (testing)", now, version=v, text=text,
         sha=hashlib.sha256(text.encode()).hexdigest()[:12])
    return v


def run_evals(conn, name, version, cases, run, now=None):
    """cases: list of (case_input, check) where check(output) -> bool. run(prompt_text, case_input) -> output.
    A run that raises counts as a failed case. Records and returns (passed, total)."""
    vs = versions(conn, name)
    if version not in vs:
        raise ValueError(f"no such version: {name} v{version}")
    passed = 0
    for case_input, check in cases:
        try:
            passed += 1 if check(run(vs[version]["text"], case_input)) else 0
        except Exception:
            pass
    _add(conn, name, "eval", f"prompt {name} v{version}: {passed}/{len(cases)} cases passed", now, version=version,
         passed=passed, total=len(cases))
    return passed, len(cases)


def promote(conn, name, version, now=None):
    """Make this version production (the old production one is retired). Refused unless its latest eval run
    passed every case and had at least MIN_CASES cases."""
    vs = versions(conn, name)
    if version not in vs:
        raise ValueError(f"no such version: {name} v{version}")
    ev = vs[version]["eval"]
    if ev is None:
        raise ValueError("this version has not been tested; run the eval cases first")
    if ev["total"] < MIN_CASES:
        raise ValueError(f"only {ev['total']} eval cases; need at least {MIN_CASES}")
    if ev["passed"] != ev["total"]:
        raise ValueError(f"{ev['total'] - ev['passed']} eval case(s) failed; fix the prompt or the cases first")
    for v, info in vs.items():
        if info["status"] == "production" and v != version:
            _add(conn, name, "status", f"prompt {name} v{v} retired", now, version=v, status="retired")
    _add(conn, name, "status", f"prompt {name} v{version} is now production", now, version=version, status="production")


def retire(conn, name, version, now=None):
    if version not in versions(conn, name):
        raise ValueError(f"no such version: {name} v{version}")
    _add(conn, name, "status", f"prompt {name} v{version} retired", now, version=version, status="retired")


def production(conn, name):
    """(version, text) of the production prompt, or None."""
    for v, info in sorted(versions(conn, name).items(), reverse=True):
        if info["status"] == "production":
            return v, info["text"]
    return None


def lines(conn, name):
    vs = versions(conn, name)
    if not vs:
        return [f"{name}: no versions yet"]
    out = []
    for v, i in sorted(vs.items()):
        ev = f"{i['eval']['passed']}/{i['eval']['total']} cases" if i["eval"] else "not tested"
        out.append(f"{name} v{v}  {i['status']:<10} {ev}  [{i['sha']}]")
    return out
