---
name: open-source-management
description: Read-only digest of the GitHub work you own and the projects you depend on. Owners are discovered from the authenticated gh user (plus their orgs). It reports your PRs with failing checks or changes requested, reviews requested from you, new issues and PRs from others on your repos, failing default-branch CI on active repos, your PRs waiting on others, and new upstream releases (GitHub releases and PyPI). Never writes to GitHub. USE WHEN open source management, repo digest, what needs my attention on GitHub, open PRs, failing CI, community issues, upstream releases, dependency releases, estate status, morning repo check.
---

## Customization

**Before executing, check for user customizations at:**
`~/.claude/LifeOS/USER/SKILLCUSTOMIZATIONS/open-source-management/`

`config.json` there narrows or extends the defaults. It is private: repo names and watch lists
belong there, never in this skill. Unknown keys are ignored.

| Key | Default | Meaning |
|---|---|---|
| `owners` | `[]` = you plus your orgs | Owners to scan |
| `skip_owners` | `[]` | Owners left out of discovery (e.g. an org whose 2FA policy blocks the API) |
| `include` / `exclude` | `[]` | `owner/repo` always active / never reported |
| `active_days` | `30` | A repo is active if pushed within this many days |
| `since_days` | `7` | Window for new community issues and PRs |
| `upstream` | `[]` | `owner/repo` whose GitHub releases you track |
| `pypi` | `[]` | PyPI packages whose versions you track |

## Workflows

| Trigger | Workflow |
|---|---|
| digest, what needs attention, repo status | `Workflows/Digest.md` |

## Tool

`Tools/osm_digest.py`: Python 3 stdlib plus the `gh` CLI (must be authenticated).
`--json` for machine output; `--since-days N`; `--no-state` to leave upstream versions unrecorded.
Upstream versions seen are kept in `~/.claude/MEMORY/STATE/open-source-management.json`, so
"Upstream" lists only what changed since the last run. Tests: `python3 Tools/osm_digest_test.py`.

## Gotchas

- **Read-only:** the tool never comments, labels, closes or merges. Acting on an item is a separate, explicit step.
- **Incomplete data is reported, not hidden:** an org that blocks the token (SSO or 2FA policy), a
  rate limit or a missing release ends up under "Notes". An empty section means nothing was
  found, not that the check failed.
- **Cost:** about one search call per owner per kind, plus one CI call per active repo. Expect
  about 1–2 minutes for 20+ active repos.
- **Bot PRs** (Dependabot, Renovate) are listed separately, not under Needs action.
