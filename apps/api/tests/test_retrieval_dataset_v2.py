"""Synthetic temporary inputs only: these are not reviewed Workshop judgments."""

import copy
import importlib.util
import json
import socket
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts/validate_retrieval_dataset.py"
SPEC = importlib.util.spec_from_file_location("modsage_dataset_admission_v2", SCRIPT)
admission = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(admission)


def inputs(*, approved=False, source_like=False):
    # Even source-like metadata in these tests is entirely synthetic. It tests
    # the eligibility contract, never real source/reviewer authentication.
    header = {
        "schema_version": 2,
        "dataset_id": "synthetic-test-fixture-v2",
        "purpose": "offline_evaluation_only",
    }
    document = {
        "id": "10001",
        "title": "TEST ONLY invented catalog document",
        "description_excerpt": "TEST ONLY artillery fixture",
        "tags": ["fixture"],
        "category": "units",
        "chinese_support": "unknown",
        "source_url": "https://steamcommunity.com/sharedfiles/filedetails/?id=10001",
        "source_content_hash": admission.digest(b"synthetic source"),
        "observed_at": "2026-01-01T00:00:00+00:00",
    }
    document["feature_sha256"] = admission.feature_hash(document)
    corpus = {**header, "documents": [document]}
    corpus_hash = admission.digest(json.dumps(corpus, ensure_ascii=False).encode())
    rows = []
    for index, (query, split) in enumerate(
        [
            ("TEST fixture artillery request", "development"),
            ("TEST fixture unavailable request", "test"),
        ]
    ):
        row = {
            "id": f"q{index}",
            "query": query,
            "split": split,
            "group_id": f"g{index}",
            "language": "en",
            "origin": "new",
            "expected": "answerable" if index == 0 else "no_answer",
            "qrels": {"10001": 2} if index == 0 else {},
            "forbidden_ids": [],
            "rationale": "TEST ONLY artificial judgment",
            "review": {
                "state": "approved" if approved else "pending",
                "annotator_id": "test-annotator",
                "annotated_at": "2026-01-02T00:00:00Z",
                "reviewer_id": "test-reviewer" if approved else None,
                "reviewed_at": "2026-01-03T00:00:00Z" if approved else None,
                "approved_sha256": None,
                "corpus_sha256": corpus_hash if approved else None,
            },
        }
        if approved:
            row["review"]["approved_sha256"] = admission.judgment_hash(row, corpus_hash)
        rows.append(row)
    corpus, queries = {**header, "documents": [document]}, {**header, "queries": rows}
    manifest = {
        **header,
        "data_kind": "source_excerpts" if source_like else "synthetic_fixture",
        "documents": 1,
        "queries": 2,
        "held_out_test": {
            "declared": approved,
            "custodian_id": "test-custodian" if approved else None,
            "frozen_at": "2026-01-04T00:00:00Z" if approved else None,
        },
    }
    return corpus, queries, manifest


def save(directory, corpus, queries, manifest):
    directory.mkdir(parents=True, exist_ok=True)
    for name, data in (("catalog", corpus), ("queries", queries)):
        raw = json.dumps(data, ensure_ascii=False).encode()
        (directory / f"{name}.v2.json").write_bytes(raw)
        manifest["corpus_sha256" if name == "catalog" else "queries_sha256"] = admission.digest(raw)
    (directory / "manifest.v2.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_pending_data_is_structurally_valid_but_review_gate_is_blocked(tmp_path, capsys):
    save(tmp_path, *inputs())
    assert admission.main(["--dataset-dir", str(tmp_path)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["structure_valid"] is True
    assert report["status"] == "pending_review"
    assert report["counts"]["pending"] == 2
    assert report["eligible_for_reviewed_evaluation"] is False
    assert admission.main(["--dataset-dir", str(tmp_path), "--require-reviewed"]) == 2


def test_complete_metadata_is_not_claimed_as_verified_humans_sources_or_quality(tmp_path, capsys):
    save(tmp_path, *inputs(approved=True, source_like=True))
    assert admission.main(["--dataset-dir", str(tmp_path), "--require-reviewed"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "eligible"
    assert report["eligible_for_reviewed_evaluation"] is True
    assert report["review_metadata_complete"] is True
    assert report["independent_review_verified"] is False
    assert report["live_source_verified"] is False
    assert report["quality_benchmark_passed"] is False


def test_synthetic_dataset_cannot_pass_review_gate_even_with_complete_reviews(tmp_path):
    save(tmp_path, *inputs(approved=True))
    report = admission.validate_dataset(tmp_path)
    assert report["review_metadata_complete"] is True
    assert report["eligible_for_reviewed_evaluation"] is False
    assert "synthetic_fixture_is_not_source_evaluation" in report["blockers"]


@pytest.mark.parametrize(
    "variant",
    [
        "  test fixture artillery request  ",
        "ＴＥＳＴ fixture artillery request",
        "TEST, fixture-artillery request!",
        "TEST\u200b fixture artillery request",
    ],
)
def test_cross_split_duplicate_normalization(tmp_path, variant):
    corpus, queries, manifest = inputs()
    queries["queries"][1]["query"] = variant
    save(tmp_path, corpus, queries, manifest)
    with pytest.raises(admission.DatasetError, match="duplicate_normalized_query"):
        admission.validate_dataset(tmp_path)


def test_paraphrase_group_cannot_cross_splits(tmp_path):
    corpus, queries, manifest = inputs()
    queries["queries"][1]["group_id"] = "G0"
    save(tmp_path, corpus, queries, manifest)
    with pytest.raises(admission.DatasetError, match="intent_group_crosses_splits"):
        admission.validate_dataset(tmp_path)


@pytest.mark.parametrize("origin", ["v1_development", "v1_regression"])
def test_published_v1_queries_cannot_be_relabelled_as_held_out(tmp_path, origin):
    corpus, queries, manifest = inputs()
    queries["queries"][1]["origin"] = origin
    save(tmp_path, corpus, queries, manifest)
    with pytest.raises(admission.DatasetError, match="legacy_query_is_not_held_out"):
        admission.validate_dataset(tmp_path)


def test_known_v1_query_is_rejected_even_when_origin_is_claimed_new(tmp_path):
    corpus, queries, manifest = inputs()
    original = json.loads((ROOT / "eval/queries.v1.json").read_bytes())["queries"][0]["query"]
    queries["queries"][1]["query"] = " " + original + "！"
    save(tmp_path, corpus, queries, manifest)
    with pytest.raises(admission.DatasetError, match="known_development_query_in_test"):
        admission.validate_dataset(tmp_path)


@pytest.mark.parametrize("punctuation_variant", [False, True])
@pytest.mark.parametrize("correct_origin", [False, True])
def test_development_v1_provenance_must_be_declared(tmp_path, punctuation_variant, correct_origin):
    corpus, queries, manifest = inputs()
    old = json.loads((ROOT / "eval/queries.v1.json").read_bytes())["queries"][0]
    query = queries["queries"][0]
    query["query"] = " " + old["query"] + "！" if punctuation_variant else old["query"]
    query["origin"] = "v1_" + old["split"] if correct_origin else "new"
    save(tmp_path, corpus, queries, manifest)
    if correct_origin:
        assert admission.validate_dataset(tmp_path)["counts"]["inherited_v1"] == 1
    else:
        with pytest.raises(admission.DatasetError, match="legacy_query_origin_mismatch"):
            admission.validate_dataset(tmp_path)


def test_approved_judgments_are_bound_to_exact_content(tmp_path):
    corpus, queries, manifest = inputs(approved=True, source_like=True)
    queries["queries"][0]["qrels"]["10001"] = 1
    save(tmp_path, corpus, queries, manifest)
    with pytest.raises(admission.DatasetError, match="review_fingerprint_mismatch"):
        admission.validate_dataset(tmp_path)


def test_new_corpus_cannot_reuse_approval_of_old_source_features(tmp_path):
    corpus, queries, manifest = inputs(approved=True, source_like=True)
    document = corpus["documents"][0]
    document["description_excerpt"] += " now changes the relevant game mechanic"
    document["feature_sha256"] = admission.feature_hash(document)
    save(tmp_path, corpus, queries, manifest)
    with pytest.raises(admission.DatasetError, match="review_corpus_mismatch"):
        admission.validate_dataset(tmp_path)


def test_self_review_and_reversed_review_time_are_rejected(tmp_path):
    original = inputs(approved=True)
    for change, code in [
        ({"reviewer_id": "TEST-ANNOTATOR"}, "reviewer_must_differ_from_annotator"),
        ({"reviewed_at": "2026-01-01T00:00:00Z"}, "review_precedes_annotation"),
    ]:
        corpus, queries, manifest = copy.deepcopy(original)
        queries["queries"][0]["review"].update(change)
        save(tmp_path, corpus, queries, manifest)
        with pytest.raises(admission.DatasetError, match=code):
            admission.validate_dataset(tmp_path)


def test_freeze_must_follow_reviews(tmp_path):
    corpus, queries, manifest = inputs(approved=True)
    manifest["held_out_test"]["frozen_at"] = "2026-01-02T00:00:00Z"
    save(tmp_path, corpus, queries, manifest)
    with pytest.raises(admission.DatasetError, match="freeze_precedes_review"):
        admission.validate_dataset(tmp_path)


@pytest.mark.parametrize(
    "mutation,code",
    [
        ("bad_qrel_id", "invalid_qrels"),
        ("boolean_grade", "invalid_qrels"),
        ("contradiction", "contradictory_judgment"),
        ("no_answer_with_qrels", "answerability_qrels_mismatch"),
        ("unknown_field", "invalid_query_shape"),
        ("wrong_source", "source_url_mismatch"),
        ("naive_time", "timestamp_requires_timezone"),
        ("changed_feature", "feature_fingerprint_mismatch"),
        ("uint64_overflow", "invalid_workshop_id"),
        ("duplicate_id", "duplicate_query_id"),
        ("boolean_count", "manifest_count_mismatch"),
    ],
)
def test_invalid_provenance_labels_and_types(tmp_path, mutation, code):
    corpus, queries, manifest = inputs()
    query, document = queries["queries"][0], corpus["documents"][0]
    if mutation == "bad_qrel_id":
        query["qrels"] = {"99999": 2}
    elif mutation == "boolean_grade":
        query["qrels"] = {"10001": True}
    elif mutation == "contradiction":
        query["forbidden_ids"] = ["10001"]
    elif mutation == "no_answer_with_qrels":
        query["expected"] = "no_answer"
    elif mutation == "unknown_field":
        query["reviewed"] = True
    elif mutation == "wrong_source":
        document["source_url"] = "https://untrusted.example/?token=SECRET"
    elif mutation == "naive_time":
        document["observed_at"] = "2026-01-01T00:00:00"
    elif mutation == "changed_feature":
        document["title"] += " altered"
    elif mutation == "uint64_overflow":
        document["id"] = "18446744073709551616"
    elif mutation == "duplicate_id":
        queries["queries"][1]["id"] = "q0"
    else:
        manifest["documents"] = True
    save(tmp_path, corpus, queries, manifest)
    with pytest.raises(admission.DatasetError, match=code):
        admission.validate_dataset(tmp_path)


@pytest.mark.parametrize(
    "raw,code",
    [
        ('{"x":1,"x":2}', "duplicate_json_key"),
        ('{"x":NaN}', "nonfinite_json_number"),
        ('{"x":Infinity}', "nonfinite_json_number"),
        ('{"x":-Infinity}', "nonfinite_json_number"),
        ('{"x":1e999}', "nonfinite_json_number"),
        ('{"x":' + "1" * 5000 + "}", "invalid_json"),
    ],
)
def test_json_rejects_duplicate_and_nonfinite_numbers(raw, code):
    with pytest.raises(admission.DatasetError, match=code):
        admission.strict_json(raw)


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "utf-32", "utf-32-be"])
def test_json_files_must_use_utf8(encoding):
    with pytest.raises(admission.DatasetError, match="invalid_json"):
        admission.strict_json('{"title": "中文"}'.encode(encoding))


@pytest.mark.parametrize("as_dataset_path", [False, True])
def test_invalid_cli_arguments_do_not_echo_sensitive_values(tmp_path, as_dataset_path):
    sentinel = "SECRET_ARGUMENT_DO_NOT_ECHO"
    args = ["--dataset-dir", sentinel, "--unknown"] if as_dataset_path else ["--unknown", sentinel]
    result = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), *args],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 2
    assert sentinel not in result.stdout + result.stderr
    assert result.stderr == "Invalid command-line arguments; use --help.\n"


def test_manifest_catches_changed_bytes(tmp_path):
    save(tmp_path, *inputs())
    with (tmp_path / "queries.v2.json").open("ab") as stream:
        stream.write(b"\n")
    with pytest.raises(admission.DatasetError, match="manifest_checksum_mismatch"):
        admission.validate_dataset(tmp_path)


def test_invalid_report_never_echoes_input_or_paths(tmp_path, capsys):
    (tmp_path / "catalog.v2.json").write_text('{"SUPER_SECRET_QUERY": broken}')
    assert admission.main(["--dataset-dir", str(tmp_path)]) == 1
    output = capsys.readouterr().out
    assert "SUPER_SECRET_QUERY" not in output
    assert str(tmp_path) not in output
    assert json.loads(output)["errors"] == ["invalid_json"]


def test_validation_is_read_only_offline_and_not_cwd_dependent(tmp_path, monkeypatch):
    dataset = tmp_path / "dataset"
    save(dataset, *inputs())
    originals = {path: path.read_bytes() for path in dataset.iterdir()}
    originals.update({path: path.read_bytes() for path in (ROOT / "eval").glob("*.v1.json")})

    def forbidden(*args, **kwargs):
        raise AssertionError("No network access allowed")

    monkeypatch.setattr(socket, "socket", forbidden)
    first = admission.validate_dataset(dataset)
    assert first == admission.validate_dataset(dataset)
    assert first["network_calls"] == 0 and first["database_opened"] is False
    assert all(path.read_bytes() == content for path, content in originals.items())
    result = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--dataset-dir", str(dataset)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 0
    assert json.loads(result.stdout) == {**first, "review_gate_required": False}


def test_missing_or_empty_inputs_cannot_pass(tmp_path):
    with pytest.raises(admission.DatasetError, match="input_unreadable"):
        admission.validate_dataset(tmp_path)
    corpus, queries, manifest = inputs()
    corpus["documents"] = []
    manifest["documents"] = 0
    save(tmp_path, corpus, queries, manifest)
    with pytest.raises(admission.DatasetError, match="invalid_record_count"):
        admission.validate_dataset(tmp_path)
