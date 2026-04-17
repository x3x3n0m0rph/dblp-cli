---
name: dblp-cli
description: Local DBLP helper without MCP; use to search DBLP, fuzzy title/author queries, venue lookup, BibTeX collection/export, and stats via the bundled CLI script instead of running an MCP server.
---

# Usage

- Scope: DBLP search, fuzzy title/author lookup, venue info, BibTeX collect/export, stats. No MCP server needed.
- Entry: `scripts/dblp_cli.py` (executable). Depends on `requests`; needs network access to `https://dblp.org/`.
- State: BibTeX buffer stored at `~/.cursor/skills/dblp-cli/state.json`, cleared after `export-bibtex`.
- Helper: `scripts/refresh_bib_from_file.py` for end-to-end refresh of an existing `.bib` via `fuzzy -> add-bibtex -> export-bibtex` with detailed logs, retry/backoff, and dry-run mode.

## Common commands

```bash
scripts/dblp_cli.py search --query "transformer and retrieval" --max-results 5 --year-from 2018 --venue-filter iclr

scripts/dblp_cli.py fuzzy --title "attention is all you need" --similarity-threshold 0.6 --max-results 5 --include-bibtex

scripts/dblp_cli.py author --name "Geoffrey Hinton" --similarity-threshold 0.7 --max-results 10

scripts/dblp_cli.py venue --name ICLR

scripts/dblp_cli.py stats --input results.json   # or --input -

scripts/dblp_cli.py add-bibtex --dblp-key conf/nips/VaswaniSPUJGKP17 --citation-key Vaswani2017
scripts/dblp_cli.py export-bibtex --path /tmp/refs.bib

scripts/refresh_bib_from_file.py --input-bib ./docs/paper_modern_classification/paper_modern_classification.bib --prefer-author-hints --log-level INFO --log-file ./tmp/dblp_refresh.log
```

## Parameter notes

- `search` supports `--year-from/--year-to` and `--venue-filter`; `--include-bibtex` fetches BibTeX.
- `fuzzy`/`author` use `--similarity-threshold` in [0,1]; higher is stricter.
- `stats` expects an array with `title/authors/venue/year`; supports stdin via `--input -`.
- `add-bibtex` strips `.bib` suffix or `dblp.org/rec/` prefix and overwrites duplicate citation keys.
- `export-bibtex` appends `.bib`, creates parent dirs, and clears the buffer after export.

## Tips

- Use `search` or `fuzzy` to get `dblp_key`, then immediately `add-bibtex`, and export once at the end.
- Add author/year hints for better hits, e.g. `--query "attention vaswani 2017"`.
- DBLP may rate-limit; keep request rate reasonable.

## `refresh_bib_from_file.py` usage flow

The helper script is intended for "refresh this whole `.bib` file" tasks.

1. Parse BibTeX entries from `--input-bib` (extracts citation key, title, authors, year).
2. Reset local state file (`~/.cursor/skills/dblp-cli/state.json`) before processing.
3. For each parsed entry:
   - build fuzzy query from title (optionally append first author surname + year),
   - run `dblp_cli.py fuzzy ...`,
   - pick best match (`matches[0]`),
   - if not `--dry-run`, run `dblp_cli.py add-bibtex --dblp-key ... --citation-key ...`.
4. If not `--dry-run` and at least one entry was added, run one final
   `dblp_cli.py export-bibtex --path ...`.
5. Emit summary counters: added/matched, not found, failed.

Behavior notes:
- The script calls `dblp_cli.py` via `sys.executable`.
- It expects JSON output from CLI commands.
- `--sleep` delay is applied before each CLI invocation.
- Retry uses exponential backoff and logs each retry attempt.

## `refresh_bib_from_file.py` parameters

Required:
- `--input-bib PATH`  
  Existing BibTeX file to parse and refresh.

Optional output:
- `--output-bib PATH`  
  Export destination. Default: same path as `--input-bib`.

Matching controls:
- `--similarity-threshold FLOAT` (default: `0.74`)  
  Passed to `fuzzy`; higher values are stricter.
- `--max-results INT` (default: `5`)  
  Number of fuzzy candidates fetched per entry.
- `--prefer-author-hints` (flag)  
  Builds query as `"<title> <first-author-surname> <year>"` to improve match quality.

Execution mode:
- `--dry-run` (flag)  
  Run parsing + fuzzy matching only. Skips `add-bibtex` and final export.

Logging:
- `--log-level {DEBUG,INFO,WARNING,ERROR}` (default: `INFO`)  
  Console verbosity.
- `--log-file PATH`  
  If set, duplicates logs to a file.

Retry / rate-limit handling:
- `--retries INT` (default: `4`)  
  Number of attempts per `dblp_cli` call.
- `--backoff-initial-seconds FLOAT` (default: `1.5`)  
  Initial delay before retry #2.
- `--backoff-multiplier FLOAT` (default: `2.0`)  
  Delay multiplier between retries.
- `--backoff-max-seconds FLOAT` (default: `20.0`)  
  Upper bound for retry delay.
- `--sleep FLOAT` (default: `10.0`)  
  Fixed pre-call pause before every CLI command (helps avoid rate-limit spikes).

## `refresh_bib_from_file.py` examples

Basic in-place refresh:
```bash
scripts/refresh_bib_from_file.py \
  --input-bib ./docs/paper_modern_classification/paper_modern_classification.bib
```

Refresh with author/year hints and lower delay:
```bash
scripts/refresh_bib_from_file.py \
  --input-bib ./docs/paper_modern_classification/paper_modern_classification.bib \
  --prefer-author-hints \
  --sleep 2 \
  --log-level INFO
```

Preview matching only (no file write):
```bash
scripts/refresh_bib_from_file.py \
  --input-bib ./docs/paper_modern_classification/paper_modern_classification.bib \
  --dry-run \
  --log-level DEBUG
```

Export to a new file with explicit retry tuning:
```bash
scripts/refresh_bib_from_file.py \
  --input-bib ./docs/paper_modern_classification/paper_modern_classification.bib \
  --output-bib ./tmp/refreshed.bib \
  --retries 5 \
  --backoff-initial-seconds 2 \
  --backoff-multiplier 1.8 \
  --backoff-max-seconds 30 \
  --log-file ./tmp/dblp_refresh.log
```

## Return codes and troubleshooting

- Exit `0`: completed (for non-dry-run, may still report `not_found` warnings).
- Exit `1`: processing or export failure (including any failed entries).
- Exit `2`: invalid setup/input (missing input file, missing `dblp_cli.py`, or no parseable entries).

Common issues:
- No matches for many records: try `--prefer-author-hints`, lower `--similarity-threshold`, increase `--max-results`.
- Frequent transient failures: increase `--sleep` and/or retry/backoff values.
- Nothing exported: check logs for `No DBLP match` and `Failed processing` entries.
