#!/usr/bin/env python3
"""osm_digest.py — a read-only digest of the GitHub work you own, and of the projects you depend on.

Owners are discovered from the authenticated `gh` user (the user plus their organizations), so
nothing personal is written in this file. Narrow or extend it with a private config at
  ~/.claude/LifeOS/USER/SKILLCUSTOMIZATIONS/open-source-management/config.json
(see SKILL.md for the keys). Everything here only reads GitHub: no issue, PR or comment is written.

  osm_digest.py                 markdown digest on stdout
  osm_digest.py --json          the same data as JSON
  osm_digest.py --since-days 3  community window (default 7)
  osm_digest.py --no-state      don't record upstream versions as seen

Exit codes: 0 digest produced (problems are listed under "Notes", never hidden),
            3 `gh` missing or not authenticated.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

CLAUDE = Path(os.environ.get("HOME", str(Path.home()))) / ".claude"
CONFIG = CLAUDE / "LifeOS" / "USER" / "SKILLCUSTOMIZATIONS" / "open-source-management" / "config.json"
STATE = CLAUDE / "MEMORY" / "STATE" / "open-source-management.json"

DEFAULTS = {
    "owners": [],  # empty: the authenticated user plus every organization they belong to
    "skip_owners": [],  # owners to leave out of discovery (e.g. an org whose 2FA policy blocks the API)
    "include": [],  # "owner/repo" always treated as active
    "exclude": [],  # "owner/repo" never reported
    "active_days": 30,  # a repo is active if pushed within this many days
    "since_days": 7,  # community window
    "upstream": [],  # "owner/repo" whose GitHub releases you track
    "pypi": [],  # PyPI package names whose versions you track
}

FAILED_CONCLUSIONS = {"failure", "timed_out", "startup_failure", "action_required"}


class GhError(RuntimeError):
    pass


# ----- gh plumbing -----


def gh(*args: str, timeout: int = 60):
    """Run `gh` and parse its JSON output. Raises GhError with gh's own message on failure."""
    try:
        out = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError as exc:
        raise GhError("gh CLI not found") from exc
    except subprocess.TimeoutExpired as exc:
        raise GhError(f"gh {' '.join(args[:3])} timed out") from exc
    if out.returncode != 0:
        raise GhError((out.stderr or out.stdout).strip().splitlines()[-1] if (out.stderr or out.stdout) else "gh failed")
    return json.loads(out.stdout) if out.stdout.strip() else None


# ----- pure functions (unit tested) -----


def load_config(path: Path = CONFIG) -> dict:
    cfg = dict(DEFAULTS)
    if path.exists():
        cfg.update({k: v for k, v in json.loads(path.read_text(encoding="utf-8")).items() if k in DEFAULTS})
    return cfg


def parse_time(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def active_repos(repos: list[dict], now: dt.datetime, active_days: int, include=(), exclude=()) -> list[dict]:
    """Repos you maintain and touched recently: no forks, no archives; include/exclude win."""
    cutoff = now - dt.timedelta(days=active_days)
    out = []
    for r in repos:
        name = r["nameWithOwner"]
        if name in exclude:
            continue
        pushed = parse_time(r.get("pushedAt"))
        recent = pushed is not None and pushed >= cutoff
        if name in include or (recent and not r.get("isFork") and not r.get("isArchived")):
            out.append(r)
    return sorted(out, key=lambda r: r.get("pushedAt") or "", reverse=True)


def checks_state(rollup: list[dict] | None) -> str:
    """failing | pending | passing | none, from a PR's statusCheckRollup."""
    if not rollup:
        return "none"
    states = set()
    for c in rollup:
        conclusion = (c.get("conclusion") or "").lower()
        status = (c.get("status") or c.get("state") or "").lower()
        if conclusion in FAILED_CONCLUSIONS or status in {"failure", "error"}:
            states.add("failing")
        elif conclusion in {"success", "neutral", "skipped"} or status == "success":
            states.add("passing")
        else:
            states.add("pending")
    for s in ("failing", "pending", "passing"):
        if s in states:
            return s
    return "none"


def is_bot(login: str | None) -> bool:
    return bool(login) and (login.endswith("[bot]") or login.startswith("app/") or login in {"dependabot", "renovate"})


def failing_workflows(runs: list[dict]) -> list[dict]:
    """The latest run of each workflow, kept only if it failed."""
    latest: dict[str, dict] = {}
    for run in sorted(runs, key=lambda r: r.get("createdAt") or "", reverse=True):
        latest.setdefault(run.get("workflowName") or run.get("name") or "?", run)
    return [r for r in latest.values() if (r.get("conclusion") or "").lower() in FAILED_CONCLUSIONS]


def new_versions(current: dict[str, str], seen: dict[str, str]) -> dict[str, tuple[str | None, str]]:
    """{name: (previously seen, now)} for every version that changed or was never seen."""
    return {k: (seen.get(k), v) for k, v in current.items() if v and seen.get(k) != v}


# ----- collection -----


def collect(cfg: dict, since_days: int, now: dt.datetime) -> dict:
    notes: list[str] = []
    me = gh("api", "user")["login"]
    owners = cfg["owners"] or [me, *[o["login"] for o in gh("api", "user/orgs") or []]]
    owners = [o for o in owners if o not in cfg["skip_owners"]]

    repos: list[dict] = []
    for owner in owners:
        try:
            repos += gh("repo", "list", owner, "--limit", "1000", "--json",
                        "nameWithOwner,isFork,isArchived,pushedAt,visibility,defaultBranchRef")
        except GhError as e:
            notes.append(f"repo list {owner}: {e}")
    active = active_repos(repos, now, cfg["active_days"], cfg["include"], cfg["exclude"])
    excluded = set(cfg["exclude"])

    def mine(items):
        return [i for i in items if i["repository"]["nameWithOwner"] not in excluded]

    # My open PRs: failing or changes requested needs action; the rest waits on others.
    my_prs, waiting = [], []
    try:
        for pr in mine(gh("search", "prs", "--author", "@me", "--state", "open", "--limit", "100",
                          "--json", "repository,number,title,url,updatedAt,isDraft")):
            repo = pr["repository"]["nameWithOwner"]
            try:
                view = gh("pr", "view", str(pr["number"]), "-R", repo, "--json", "statusCheckRollup,reviewDecision")
            except GhError as e:
                notes.append(f"{repo}#{pr['number']}: {e}")
                view = {}
            pr["checks"] = checks_state(view.get("statusCheckRollup"))
            pr["review"] = view.get("reviewDecision") or ""
            (my_prs if pr["checks"] == "failing" or pr["review"] == "CHANGES_REQUESTED" else waiting).append(pr)
    except GhError as e:
        notes.append(f"my PRs: {e}")

    try:
        review = mine(gh("search", "prs", "--review-requested", "@me", "--state", "open", "--limit", "100",
                         "--json", "repository,number,title,url,author,updatedAt"))
    except GhError as e:
        review = []
        notes.append(f"review requests: {e}")

    since = (now - dt.timedelta(days=since_days)).date().isoformat()
    community = {"issues": [], "prs": []}
    for owner in owners:
        for kind in ("issues", "prs"):
            try:
                items = gh("search", kind, "--owner", owner, "--state", "open", "--created", f">={since}",
                           "--limit", "100", "--json", "repository,number,title,url,author,createdAt")
            except GhError as e:
                notes.append(f"{kind} for {owner}: {e}")
                continue
            community[kind] += [i for i in mine(items) if (i.get("author") or {}).get("login") != me]

    ci = []
    for r in active:
        branch = (r.get("defaultBranchRef") or {}).get("name")
        if not branch:
            continue
        try:
            runs = gh("run", "list", "-R", r["nameWithOwner"], "--branch", branch, "--limit", "20",
                      "--json", "workflowName,conclusion,status,url,createdAt")
        except GhError as e:
            notes.append(f"CI {r['nameWithOwner']}: {e}")
            continue
        ci += [{**run, "repo": r["nameWithOwner"]} for run in failing_workflows(runs or [])]

    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    current, urls = {}, {}
    for repo in cfg["upstream"]:
        try:
            rel = gh("api", f"repos/{repo}/releases/latest")
            current[repo], urls[repo] = rel["tag_name"], rel["html_url"]
        except GhError as e:
            notes.append(f"upstream {repo}: {e}")
    for pkg in cfg["pypi"]:
        try:
            with urllib.request.urlopen(f"https://pypi.org/pypi/{pkg}/json", timeout=20) as resp:
                current[f"pypi:{pkg}"] = json.load(resp)["info"]["version"]
                urls[f"pypi:{pkg}"] = f"https://pypi.org/project/{pkg}/"
        except (urllib.error.URLError, KeyError, ValueError) as e:
            notes.append(f"pypi {pkg}: {e}")
    upstream = new_versions(current, state.get("versions", {}))

    return {
        "generated": now.isoformat(timespec="minutes"),
        "owners": owners,
        "active_repos": [r["nameWithOwner"] for r in active],
        "needs_action": {"my_prs": my_prs, "review_requested": review},
        "community": community,
        "failing_ci": ci,
        "waiting_on_others": waiting,
        "upstream": {k: {"was": was, "now": now_v, "url": urls.get(k)} for k, (was, now_v) in upstream.items()},
        "upstream_current": current,
        "notes": notes,
    }


# ----- rendering -----


def _line(item: dict, extra: str = "") -> str:
    repo = item.get("repository", {}).get("nameWithOwner") or item.get("repo", "")
    num = f"#{item['number']} " if "number" in item else ""
    who = (item.get("author") or {}).get("login")
    by = f" (by {who}{', bot' if is_bot(who) else ''})" if who else ""
    title = item.get("title") or item.get("workflowName") or ""
    return f"- **{repo}** {num}{title}{by}{extra} — {item.get('url', '')}"


def render(d: dict, since_days: int) -> str:
    out = [f"# Open-source digest — {d['generated']}",
           f"{len(d['owners'])} owners, {len(d['active_repos'])} active repos.", ""]
    na = d["needs_action"]
    community = [i for i in d["community"]["issues"] + d["community"]["prs"] if not is_bot((i.get("author") or {}).get("login"))]
    bots = [i for i in d["community"]["prs"] if is_bot((i.get("author") or {}).get("login"))]
    out.append("## Needs action")
    rows = ([_line(p, f" [checks {p['checks']}{', changes requested' if p['review'] == 'CHANGES_REQUESTED' else ''}]")
             for p in na["my_prs"]]
            + [_line(p, " [review requested]") for p in na["review_requested"]]
            + [_line(i, " [new, last %dd]" % since_days) for i in community])
    out += rows or ["- nothing"]
    out += ["", "## Failing CI (default branch)"]
    out += [_line(r, f" [{r.get('conclusion')}]") for r in d["failing_ci"]] or ["- none"]
    out += ["", "## Waiting on others (your open PRs)"]
    out += [_line(p, f" [checks {p['checks']}]") for p in d["waiting_on_others"]] or ["- none"]
    if bots:
        out += ["", "## Bot PRs (dependency updates)"] + [_line(b) for b in bots]
    out += ["", "## Upstream"]
    if d["upstream"]:
        out += [f"- **{k}** {v['was'] or '(first seen)'} → {v['now']} — {v['url'] or ''}" for k, v in d["upstream"].items()]
    else:
        out.append("- no new releases" if d["upstream_current"] else "- not configured (see SKILL.md)")
    if d["notes"]:
        out += ["", "## Notes (incomplete data)"] + [f"- {n}" for n in d["notes"]]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", action="store_true", help="emit JSON")
    ap.add_argument("--since-days", type=int, default=None, help="community window in days")
    ap.add_argument("--no-state", action="store_true", help="don't record upstream versions as seen")
    args = ap.parse_args(argv)
    cfg = load_config()
    since_days = args.since_days or cfg["since_days"]
    try:
        d = collect(cfg, since_days, dt.datetime.now(dt.timezone.utc))
    except GhError as e:
        print(f"gh unavailable: {e}. Run `gh auth login`.", file=sys.stderr)
        return 3
    if not args.no_state and d["upstream_current"]:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps({"versions": d["upstream_current"], "updated": d["generated"]}, indent=2))
    print(json.dumps(d, indent=2, default=str) if args.json else render(d, since_days), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
