# DBLP Skill for Cursor (no MCP server)

*Based on original: [https://github.com/janosh/dblp-cli](https://github.com/janosh/dblp-cli) — adapted for Cursor Agent & local workflows.*

Skill for local DBLP work in Cursor: search, fuzzy title/author lookup, venue info, stats, and BibTeX collection/export via bundled CLI. Current version: `0.1.0`.

## Layout

- `SKILL.md` - skill metadata and invocation guidance for Cursor Agent.
- `scripts/dblp_cli.py` - CLI entry point (executable script).
- `scripts/refresh_bib_from_file.py` - helper to refresh an existing `.bib` via `fuzzy -> add-bibtex -> export-bibtex`.
- `.gitignore` - ignores temporary outputs such as local BibTeX exports.

## Install in Cursor

Place this directory at:

- project-local: `.cursor/skills/dblp-cli`
- or user-global: `~/.cursor/skills/dblp-cli`

Then restart Cursor (or start a new agent session). The skill name is `dblp-cli`.

## Dependencies and Network

- Python `3.11+`.
- Python package: `requests`.
- Outbound HTTPS access to `https://dblp.org/`.

Install dependency if needed:

```bash
python -m pip install requests
```

## Quickstart

```bash
scripts/dblp_cli.py search --query "transformer and retrieval" --max-results 5
scripts/dblp_cli.py add-bibtex --dblp-key conf/nips/VaswaniSPUJGKP17 --citation-key Vaswani2017
scripts/dblp_cli.py export-bibtex --path ./tmp/refs.bib

scripts/refresh_bib_from_file.py --input-bib ./docs/paper_modern_classification/paper_modern_classification.bib --prefer-author-hints --log-level INFO --log-file ./tmp/dblp_refresh.log
```

Expected:

- `search` returns JSON results.
- `export-bibtex` writes a `.bib` file and clears the in-memory buffer state.
- `refresh_bib_from_file.py` logs each entry match/failure and exports refreshed BibTeX in one run.

## Smoke Test

```bash
scripts/dblp_cli.py search --query "test" --max-results 1
scripts/dblp_cli.py add-bibtex --dblp-key conf/nips/VaswaniSPUJGKP17 --citation-key Vaswani2017
scripts/dblp_cli.py export-bibtex --path ./tmp/refs.bib
```

## State

BibTeX buffer is stored in `~/.cursor/skills/dblp-cli/state.json` and is cleared after `export-bibtex`.

If you need a hard reset, delete this file manually.

## Notes

- No MCP server is required.
- Workflow tip: collect papers with `add-bibtex` and export once at the end.