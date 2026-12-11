# Digest

1. Run `python3 ~/.claude/skills/open-source-management/Tools/osm_digest.py` (add `--since-days N` if the
   user named a window).
2. Present **Needs action** first, then **Failing CI**. For each item give one line on the likely next step:
   - your PR failing → open its checks
   - review requested → review
   - a new community issue → triage it
3. Summarize **Waiting on others** as a count with the oldest item, unless asked for the full list.
4. For **Upstream**, flag a release that touches something the user runs: a major version, or a
   package their repos pin.
5. Repeat any **Notes** verbatim. They mean part of the picture is missing.
6. Don't act on any item (comment, close, merge, re-run CI) without the user asking for that item.
