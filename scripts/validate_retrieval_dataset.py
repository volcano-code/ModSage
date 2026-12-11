"""Admit versioned retrieval evaluation inputs without contacting a provider.

Only standard-library code is imported. Valid review metadata is an auditable
prerequisite, never proof that humans reviewed labels or kept a test set unseen.
This tool does not rank, import production data, or edit its input files.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
import unicodedata
from datetime import datetime
from pathlib import Path

MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_RECORDS = 10_000
FEATURE_FIELDS = ("id", "title", "description_excerpt", "tags", "category", "chinese_support")
JUDGMENT_FIELDS = (
    "id",
    "query",
    "split",
    "group_id",
    "language",
    "origin",
    "expected",
    "qrels",
    "forbidden_ids",
    "rationale",
)
DOCUMENT_FIELDS = set(FEATURE_FIELDS) | {
    "source_url",
    "source_content_hash",
    "feature_sha256",
    "observed_at",
}
REVIEW_FIELDS = {
    "state",
    "annotator_id",
    "annotated_at",
    "reviewer_id",
    "reviewed_at",
    "approved_sha256",
    "corpus_sha256",
}
HEADER_FIELDS = {"schema_version", "dataset_id", "purpose"}


class DatasetError(ValueError):
    """An allowlisted error code; never include untrusted input in diagnostics."""


class SafeArgumentParser(argparse.ArgumentParser):
    def error(self, _message):
        self.exit(2, "Invalid command-line arguments; use --help.\n")


def reject(code: str) -> None:
    raise DatasetError(code)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_hash(value: dict) -> str:
    return digest(
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
    )


def feature_hash(record: dict) -> str:
    return canonical_hash({key: record[key] for key in FEATURE_FIELDS})


def judgment_hash(query: dict, corpus_sha256: str) -> str:
    """Bind approval to the exact query, split, provenance and judgment content."""
    return canonical_hash(
        {
            "corpus_sha256": corpus_sha256,
            "judgment": {key: query[key] for key in JUDGMENT_FIELDS},
        }
    )


def strict_json(content: bytes | str):
    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                reject("duplicate_json_key")
            result[key] = value
        return result

    def number(value):
        value = float(value)
        if not math.isfinite(value):
            reject("nonfinite_json_number")
        return value

    def constant(_value):
        reject("nonfinite_json_number")

    try:
        if isinstance(content, bytes):
            content = content.decode("utf-8", errors="strict")
        return json.loads(
            content, object_pairs_hook=unique_object, parse_float=number, parse_constant=constant
        )
    except DatasetError:
        raise
    except (UnicodeError, ValueError, RecursionError):
        reject("invalid_json")


def read_json(path: Path) -> tuple[dict, str]:
    try:
        with path.open("rb") as stream:
            content = stream.read(MAX_FILE_BYTES + 1)
    except OSError:
        reject("input_unreadable")
    if len(content) > MAX_FILE_BYTES:
        reject("input_too_large")
    return strict_json(content), digest(content)


def shape(value, fields: set[str], code: str) -> None:
    if not isinstance(value, dict) or set(value) != fields:
        reject(code)


def text(value, *, limit: int = 2000, empty: bool = False) -> bool:
    return (
        isinstance(value, str)
        and len(value) <= limit
        and (empty or bool(value.strip()))
        and not any(
            unicodedata.category(char) == "Cs"
            or (unicodedata.category(char) == "Cc" and char not in "\n\t\r")
            for char in value
        )
    )


def identifier(value) -> bool:
    return (
        isinstance(value, str)
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}", value) is not None
    )


def checksum(value) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def timestamp(value) -> datetime:
    if not isinstance(value, str) or len(value) > 40:
        reject("invalid_timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        reject("invalid_timestamp")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        reject("timestamp_requires_timezone")
    return parsed


def normalized_query(value: str) -> str:
    """Conservatively catch punctuation/spacing/case/width and invisible variants."""
    value = unicodedata.normalize("NFKC", value).casefold()
    return "".join(char for char in value if unicodedata.category(char)[0] not in "PZC")


def known_development_queries() -> set[str]:
    """The published v1 regression split is exposed development material too."""
    root = Path(__file__).resolve().parents[1] / "eval"
    queries, actual_hash = read_json(root / "queries.v1.json")
    manifest, _ = read_json(root / "manifest.v1.json")
    if not isinstance(manifest, dict) or manifest.get("queries_sha256") != actual_hash:
        reject("legacy_registry_checksum_mismatch")
    if not isinstance(queries, dict) or not isinstance(queries.get("queries"), list):
        reject("invalid_legacy_registry")
    result = set()
    for query in queries["queries"]:
        if not isinstance(query, dict) or not text(query.get("query")):
            reject("invalid_legacy_registry")
        result.add(normalized_query(query["query"]))
    return result


def header(value: dict, extra: set[str]) -> str:
    shape(value, HEADER_FIELDS | extra, "invalid_top_level_shape")
    if type(value["schema_version"]) is not int or value["schema_version"] != 2:
        reject("unsupported_schema_version")
    if value["purpose"] != "offline_evaluation_only" or not identifier(value["dataset_id"]):
        reject("invalid_dataset_identity")
    return value["dataset_id"]


def validate_document(record: dict) -> str:
    shape(record, DOCUMENT_FIELDS, "invalid_document_shape")
    item_id = record["id"]
    if (
        not isinstance(item_id, str)
        or re.fullmatch(r"[1-9][0-9]{0,19}", item_id) is None
        or int(item_id) > 2**64 - 1
    ):
        reject("invalid_workshop_id")
    if (
        not text(record["title"], limit=500)
        or not text(record["description_excerpt"], empty=True)
        or not identifier(record["category"])
    ):
        reject("invalid_document_features")
    tags = record["tags"]
    if (
        not isinstance(tags, list)
        or len(tags) > 100
        or not all(text(tag, limit=200) for tag in tags)
        or len(tags) != len(set(tags))
    ):
        reject("invalid_document_tags")
    if record["chinese_support"] not in ("unknown", "author_claimed", "translation_available"):
        reject("invalid_chinese_support")
    if record["source_url"] != "https://steamcommunity.com/sharedfiles/filedetails/?id=" + item_id:
        reject("source_url_mismatch")
    if not checksum(record["source_content_hash"]):
        reject("invalid_source_fingerprint")
    timestamp(record["observed_at"])
    if not checksum(record["feature_sha256"]) or record["feature_sha256"] != feature_hash(record):
        reject("feature_fingerprint_mismatch")
    return item_id


def validate_review(query: dict, corpus_sha256: str) -> tuple[str, datetime | None]:
    review = query["review"]
    shape(review, REVIEW_FIELDS, "invalid_review_shape")
    if not identifier(review["annotator_id"]):
        reject("invalid_annotator_id")
    annotated_at = timestamp(review["annotated_at"])
    state = review["state"]
    if state == "pending":
        if any(
            review[field] is not None
            for field in ("reviewer_id", "reviewed_at", "approved_sha256", "corpus_sha256")
        ):
            reject("pending_review_has_approval")
        return state, None
    if state not in ("approved", "changes_requested") or not identifier(review["reviewer_id"]):
        reject("invalid_review_state")
    if review["reviewer_id"].casefold() == review["annotator_id"].casefold():
        reject("reviewer_must_differ_from_annotator")
    reviewed_at = timestamp(review["reviewed_at"])
    if reviewed_at < annotated_at:
        reject("review_precedes_annotation")
    if review["corpus_sha256"] != corpus_sha256:
        reject("review_corpus_mismatch")
    if state == "approved":
        if review["approved_sha256"] != judgment_hash(query, corpus_sha256):
            reject("review_fingerprint_mismatch")
    elif review["approved_sha256"] is not None:
        reject("rejected_review_has_approval")
    return state, reviewed_at


def validate_query(
    query: dict, document_ids: set[str], corpus_sha256: str
) -> tuple[str, datetime | None]:
    shape(query, set(JUDGMENT_FIELDS) | {"review"}, "invalid_query_shape")
    if not identifier(query["id"]) or not identifier(query["group_id"]):
        reject("invalid_query_identity")
    if not text(query["query"], limit=2000) or not normalized_query(query["query"]):
        reject("invalid_query_text")
    if query["split"] not in ("development", "test"):
        reject("invalid_split")
    if query["language"] not in ("zh", "en", "mixed"):
        reject("invalid_language")
    if query["origin"] not in ("new", "v1_development", "v1_regression"):
        reject("invalid_query_origin")
    if query["split"] == "test" and query["origin"] != "new":
        reject("legacy_query_is_not_held_out")
    if query["expected"] not in ("answerable", "no_answer"):
        reject("invalid_answerability")
    qrels = query["qrels"]
    if not isinstance(qrels, dict) or any(
        item_id not in document_ids or type(grade) is not int or grade not in (1, 2)
        for item_id, grade in qrels.items()
    ):
        reject("invalid_qrels")
    if (query["expected"] == "no_answer") != (not qrels):
        reject("answerability_qrels_mismatch")
    forbidden = query["forbidden_ids"]
    if (
        not isinstance(forbidden, list)
        or any(not isinstance(item_id, str) or item_id not in document_ids for item_id in forbidden)
        or len(forbidden) != len(set(forbidden))
    ):
        reject("invalid_forbidden_ids")
    if set(forbidden).intersection(qrels):
        reject("contradictory_judgment")
    if not text(query["rationale"], limit=4000):
        reject("invalid_judgment_rationale")
    return validate_review(query, corpus_sha256)


def validate_dataset(directory: Path) -> dict:
    corpus, corpus_hash = read_json(directory / "catalog.v2.json")
    queries, queries_hash = read_json(directory / "queries.v2.json")
    manifest, _ = read_json(directory / "manifest.v2.json")
    dataset_id = header(corpus, {"documents"})
    if header(queries, {"queries"}) != dataset_id:
        reject("query_dataset_mismatch")
    if (
        header(
            manifest,
            {
                "data_kind",
                "corpus_sha256",
                "queries_sha256",
                "documents",
                "queries",
                "held_out_test",
            },
        )
        != dataset_id
    ):
        reject("manifest_dataset_mismatch")
    if manifest["corpus_sha256"] != corpus_hash or manifest["queries_sha256"] != queries_hash:
        reject("manifest_checksum_mismatch")
    if manifest["data_kind"] not in ("source_excerpts", "synthetic_fixture"):
        reject("invalid_data_kind")
    documents, rows = corpus["documents"], queries["queries"]
    if (
        not isinstance(documents, list)
        or not 1 <= len(documents) <= MAX_RECORDS
        or not isinstance(rows, list)
        or not 1 <= len(rows) <= MAX_RECORDS
    ):
        reject("invalid_record_count")
    for key, actual in (("documents", len(documents)), ("queries", len(rows))):
        if type(manifest[key]) is not int or manifest[key] != actual:
            reject("manifest_count_mismatch")
    document_ids = set()
    for record in documents:
        item_id = validate_document(record)
        if item_id in document_ids:
            reject("duplicate_document_id")
        document_ids.add(item_id)
    counts = {
        "documents": len(documents),
        "queries": len(rows),
        "development": 0,
        "test": 0,
        "approved": 0,
        "pending": 0,
        "changes_requested": 0,
        "inherited_v1": 0,
    }
    ids, texts, group_splits = set(), set(), {}
    review_times = []
    exposed_queries = known_development_queries()
    for query in rows:
        state, reviewed_at = validate_query(query, document_ids, corpus_hash)
        if query["id"] in ids:
            reject("duplicate_query_id")
        ids.add(query["id"])
        normalized = normalized_query(query["query"])
        if query["split"] == "test" and normalized in exposed_queries:
            reject("known_development_query_in_test")
        if normalized in exposed_queries and query["origin"] == "new":
            reject("legacy_query_origin_mismatch")
        if normalized in texts:
            reject("duplicate_normalized_query")
        texts.add(normalized)
        group = query["group_id"].casefold()
        if group in group_splits and group_splits[group] != query["split"]:
            reject("intent_group_crosses_splits")
        group_splits[group] = query["split"]
        counts[query["split"]] += 1
        counts[state] += 1
        counts["inherited_v1"] += query["origin"] != "new"
        if reviewed_at is not None:
            review_times.append(reviewed_at)
    holdout = manifest["held_out_test"]
    shape(holdout, {"declared", "custodian_id", "frozen_at"}, "invalid_holdout_shape")
    if type(holdout["declared"]) is not bool:
        reject("invalid_holdout_declaration")
    if holdout["declared"]:
        if not identifier(holdout["custodian_id"]):
            reject("invalid_holdout_custodian")
        frozen_at = timestamp(holdout["frozen_at"])
        if review_times and frozen_at < max(review_times):
            reject("freeze_precedes_review")
    elif holdout["custodian_id"] is not None or holdout["frozen_at"] is not None:
        reject("undeclared_holdout_has_attestation")
    blockers = []
    if manifest["data_kind"] != "source_excerpts":
        blockers.append("synthetic_fixture_is_not_source_evaluation")
    if not counts["development"] or not counts["test"]:
        blockers.append("both_splits_required")
    if counts["approved"] != counts["queries"]:
        blockers.append("independent_review_metadata_incomplete")
    if not holdout["declared"]:
        blockers.append("held_out_attestation_missing")
    return {
        "kind": "retrieval_dataset_admission",
        "schema_version": 2,
        "status": "eligible" if not blockers else "pending_review",
        "structure_valid": True,
        "eligible_for_reviewed_evaluation": not blockers,
        "review_metadata_complete": counts["approved"] == counts["queries"],
        "independent_review_verified": False,
        "live_source_verified": False,
        "quality_benchmark_passed": False,
        "network_calls": 0,
        "database_opened": False,
        "counts": counts,
        "corpus_sha256": corpus_hash,
        "queries_sha256": queries_hash,
        "blockers": blockers,
    }


def main(argv: list[str] | None = None) -> int:
    parser = SafeArgumentParser(prog="validate_retrieval_dataset.py", description=__doc__)
    parser.add_argument("--dataset-dir", type=Path, required=True)
    parser.add_argument(
        "--require-reviewed",
        action="store_true",
        help="Fail unless independent-review and holdout metadata are complete.",
    )
    args = parser.parse_args(argv)
    try:
        report = validate_dataset(args.dataset_dir)
    except DatasetError as exc:
        report = {
            "kind": "retrieval_dataset_admission",
            "schema_version": 2,
            "status": "invalid",
            "structure_valid": False,
            "eligible_for_reviewed_evaluation": False,
            "independent_review_verified": False,
            "live_source_verified": False,
            "quality_benchmark_passed": False,
            "network_calls": 0,
            "database_opened": False,
            "errors": [str(exc)],
        }
        exit_code = 1
    else:
        exit_code = (
            2 if args.require_reviewed and not report["eligible_for_reviewed_evaluation"] else 0
        )
    report["review_gate_required"] = args.require_reviewed
    print(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
