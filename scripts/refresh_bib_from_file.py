#!/usr/bin/env python3
"""Refresh a BibTeX file using local dblp-cli workflow.

Workflow per entry:
1) fuzzy title search (optionally with author/year hints)
2) add-bibtex for best matched DBLP key
3) export-bibtex once at the end
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any


LOGGER = logging.getLogger("refresh_bib_from_file")
ENTRY_PATTERN = re.compile(r"@(?P<kind>\w+)\s*\{\s*(?P<cite_key>[^,]+),(?P<body>.*?)\n\}", re.DOTALL)
FIELD_PATTERN = re.compile(
    r"(?P<field>\w+)\s*=\s*(?P<value>\{(?:[^{}]|\{[^{}]*\})*\}|\"(?:\\.|[^\"])*\"|[^,\n]+)\s*,?",
    re.DOTALL,
)


@dataclass
class BibEntry:
    citation_key: str
    title: str
    authors: list[str]
    year: int | None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Refresh BibTeX references via dblp-cli.")
    parser.add_argument("--input-bib", required=True, help="Path to existing BibTeX file.")
    parser.add_argument(
        "--output-bib",
        required=False,
        help="Path to exported BibTeX file. Defaults to --input-bib.",
    )
    parser.add_argument("--similarity-threshold", type=float, default=0.74)
    parser.add_argument("--max-results", type=int, default=5)
    parser.add_argument(
        "--prefer-author-hints",
        action="store_true",
        help="Append first author surname and year to fuzzy query.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Only run fuzzy matching and logging; skip add-bibtex/export-bibtex.",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging verbosity.",
    )
    parser.add_argument(
        "--log-file",
        help="Optional path to a log file.",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=4,
        help="Number of attempts for each dblp_cli call.",
    )
    parser.add_argument(
        "--backoff-initial-seconds",
        type=float,
        default=1.5,
        help="Initial retry delay in seconds.",
    )
    parser.add_argument(
        "--backoff-multiplier",
        type=float,
        default=2.0,
        help="Exponential backoff multiplier.",
    )
    parser.add_argument(
        "--backoff-max-seconds",
        type=float,
        default=20.0,
        help="Maximum delay between retries in seconds.",
    )
    parser.add_argument(
        "--sleep",
        type=float,
        default=10.0,
        help="Pause in seconds before each dblp_cli invocation.",
    )
    return parser.parse_args()


def setup_logging(level: str, log_file: str | None) -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if log_file:
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    logging.basicConfig(
        level=getattr(logging, level),
        format="%(asctime)s %(levelname)-7s %(message)s",
        handlers=handlers,
    )


def strip_value(value: str) -> str:
    value = value.strip()
    if value.startswith("{") and value.endswith("}"):
        value = value[1:-1]
    if value.startswith('"') and value.endswith('"'):
        value = value[1:-1]
    return " ".join(value.split())


def parse_authors(author_field: str) -> list[str]:
    normalized = strip_value(author_field)
    parts = [a.strip() for a in normalized.split(" and ") if a.strip()]
    return parts


def parse_bib_entries(text: str) -> list[BibEntry]:
    entries: list[BibEntry] = []
    for match in ENTRY_PATTERN.finditer(text):
        citation_key = match.group("cite_key").strip()
        body = match.group("body")
        fields: dict[str, str] = {}
        for fmatch in FIELD_PATTERN.finditer(body):
            fields[fmatch.group("field").lower()] = fmatch.group("value").strip()

        title = strip_value(fields.get("title", ""))
        if not title:
            LOGGER.warning("Entry %s has no title; skipping", citation_key)
            continue

        authors = parse_authors(fields.get("author", ""))
        year = None
        year_raw = strip_value(fields.get("year", "")) if "year" in fields else ""
        if year_raw.isdigit():
            year = int(year_raw)

        entries.append(BibEntry(citation_key=citation_key, title=title, authors=authors, year=year))
    return entries


def run_cli_once(
    cli_script: Path,
    args: list[str],
    *,
    sleep_seconds: float,
) -> dict[str, Any] | list[dict[str, Any]]:
    cmd = [sys.executable, str(cli_script), *args]
    if sleep_seconds > 0:
        LOGGER.debug("Sleeping %.2fs before command: %s", sleep_seconds, " ".join(args))
        time.sleep(sleep_seconds)
    LOGGER.debug("Running command: %s", " ".join(cmd))
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    process = subprocess.run(cmd, capture_output=True, text=True, check=False, env=env)
    if process.returncode != 0:
        stderr = process.stderr.strip()
        stdout = process.stdout.strip()
        raise RuntimeError(
            f"Command failed ({process.returncode}): {' '.join(cmd)}\nstdout={stdout}\nstderr={stderr}"
        )
    output = process.stdout.strip()
    if not output:
        return {}
    try:
        return json.loads(output)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Non-JSON output for command {' '.join(cmd)}: {output}") from exc


def run_cli_with_retry(
    cli_script: Path,
    args: list[str],
    *,
    retries: int,
    sleep_seconds: float,
    backoff_initial_seconds: float,
    backoff_multiplier: float,
    backoff_max_seconds: float,
) -> dict[str, Any] | list[dict[str, Any]]:
    attempts = max(1, retries)
    delay = max(0.0, backoff_initial_seconds)
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            return run_cli_once(cli_script, args, sleep_seconds=sleep_seconds)
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if attempt == attempts:
                break
            LOGGER.warning(
                "Command failed (attempt %s/%s). Retrying in %.2fs. cmd=%s error=%s",
                attempt,
                attempts,
                delay,
                " ".join(args),
                exc,
            )
            time.sleep(delay)
            delay = min(backoff_max_seconds, delay * backoff_multiplier if delay > 0 else backoff_initial_seconds)
    raise RuntimeError(f"Command failed after {attempts} attempts: {' '.join(args)}") from last_error


def choose_match(result: dict[str, Any] | list[dict[str, Any]]) -> dict[str, Any] | None:
    if isinstance(result, list):
        matches = result
    else:
        matches = result.get("matches", [])
    if not matches:
        return None
    return matches[0]


def should_retry_fuzzy_result(result: dict[str, Any] | list[dict[str, Any]]) -> bool:
    matches: list[dict[str, Any]]
    if isinstance(result, list):
        matches = result
    else:
        matches = result.get("matches", [])
    if not matches:
        return False
    for item in matches:
        title = str(item.get("title", ""))
        venue = str(item.get("venue", ""))
        if title.startswith("ERROR:") or venue == "Error":
            return True
    return False


def build_query_title(entry: BibEntry, prefer_author_hints: bool) -> str:
    if not prefer_author_hints:
        return entry.title
    hints: list[str] = [entry.title]
    if entry.authors:
        first_author = entry.authors[0]
        surname = first_author.split(",")[0].strip() if "," in first_author else first_author.split()[-1]
        if surname:
            hints.append(surname)
    if entry.year:
        hints.append(str(entry.year))
    return "'" + " ".join(hints) + "'"


def reset_state_file() -> None:
    state_path = Path.home() / ".cursor" / "skills" / "dblp-cli" / "state.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps({"entries": {}}, ensure_ascii=False, indent=2), encoding="utf-8")
    LOGGER.info("State reset: %s", state_path)


def main() -> int:
    args = parse_args()
    setup_logging(args.log_level, args.log_file)

    input_path = Path(args.input_bib).resolve()
    output_path = Path(args.output_bib).resolve() if args.output_bib else input_path
    cli_script = Path(__file__).resolve().parent / "dblp_cli.py"

    if not input_path.exists():
        LOGGER.error("Input .bib not found: %s", input_path)
        return 2
    if not cli_script.exists():
        LOGGER.error("dblp_cli.py not found next to script: %s", cli_script)
        return 2

    text = input_path.read_text(encoding="utf-8")
    entries = parse_bib_entries(text)
    if not entries:
        LOGGER.error("No parseable BibTeX entries found in %s", input_path)
        return 2

    LOGGER.info("Parsed entries: %s", len(entries))
    reset_state_file()

    success = 0
    not_found: list[str] = []
    failed: list[str] = []

    for idx, entry in enumerate(entries, start=1):
        query_title = build_query_title(entry, args.prefer_author_hints)
        LOGGER.info("[%s/%s] Fuzzy search: %s, %s", idx, len(entries), entry.citation_key, query_title)
        try:
            fuzzy_result = run_cli_with_retry(
                cli_script,
                [
                    "fuzzy",
                    "--title",
                    query_title,
                    "--similarity-threshold",
                    str(args.similarity_threshold),
                    "--max-results",
                    str(args.max_results),
                ],
                retries=args.retries,
                sleep_seconds=args.sleep,
                backoff_initial_seconds=args.backoff_initial_seconds,
                backoff_multiplier=args.backoff_multiplier,
                backoff_max_seconds=args.backoff_max_seconds,
            )
            if should_retry_fuzzy_result(fuzzy_result):
                raise RuntimeError(f"Transient fuzzy response for {entry.citation_key}: {fuzzy_result}")
            best = choose_match(fuzzy_result)
            if best is None:
                LOGGER.warning("No DBLP match for %s (%s)", entry.citation_key, entry.title)
                not_found.append(entry.citation_key)
                continue

            dblp_key = best.get("dblp_key")
            score = best.get("similarity")
            if not dblp_key:
                LOGGER.warning("Best match has no dblp_key for %s", entry.citation_key)
                not_found.append(entry.citation_key)
                continue

            LOGGER.info(
                "Matched %s -> %s (score=%.4f)",
                entry.citation_key,
                dblp_key,
                float(score) if score is not None else -1.0,
            )
            if args.dry_run:
                success += 1
                continue

            run_cli_with_retry(
                cli_script,
                [
                    "add-bibtex",
                    "--dblp-key",
                    dblp_key,
                    "--citation-key",
                    entry.citation_key,
                ],
                retries=args.retries,
                sleep_seconds=args.sleep,
                backoff_initial_seconds=args.backoff_initial_seconds,
                backoff_multiplier=args.backoff_multiplier,
                backoff_max_seconds=args.backoff_max_seconds,
            )
            success += 1
        except Exception as exc:  # noqa: BLE001
            LOGGER.exception("Failed processing %s: %s", entry.citation_key, exc)
            failed.append(entry.citation_key)

    if args.dry_run:
        LOGGER.info("Dry run complete. Matched: %s, not found: %s, failed: %s", success, len(not_found), len(failed))
        return 0 if not failed else 1

    if success == 0:
        LOGGER.error("Nothing to export: no entries were added.")
        return 1

    try:
        export_result = run_cli_with_retry(
            cli_script,
            ["export-bibtex", "--path", str(output_path)],
            retries=args.retries,
            sleep_seconds=args.sleep,
            backoff_initial_seconds=args.backoff_initial_seconds,
            backoff_multiplier=args.backoff_multiplier,
            backoff_max_seconds=args.backoff_max_seconds,
        )
        LOGGER.info("Export completed: %s", export_result)
    except Exception as exc:  # noqa: BLE001
        LOGGER.exception("Export failed: %s", exc)
        return 1

    LOGGER.info("Done. Added=%s, not_found=%s, failed=%s", success, len(not_found), len(failed))
    if not_found:
        LOGGER.warning("Not found keys: %s", ", ".join(not_found))
    if failed:
        LOGGER.warning("Failed keys: %s", ", ".join(failed))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
