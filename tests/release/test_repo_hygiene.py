"""Repository hygiene and release deliverables (CON-34 S1; AC-R.1, R.3, R.7, R.8).

These are static repo-state checks: they read files in this repository and assert the shape
the release criteria require, so a regression (a truncated LICENSE, a lost issue template, a
deleted policy file) fails on every PR without needing the release itself.

AC-R.7's second half (the docs say "no telemetry") is pinned where the claim lives today:
``docs/SPEC.md`` section 9.1 lists it as a security invariant. The user-facing half, a README
section a user reads before installing, does not exist yet: ``README.md`` is a three-line
pre-release placeholder owned by the Technical Writer (T-057). The test therefore pins the
claim that exists and does not invent a passing assertion over a missing README section; the
gap is reported on CON-34 instead of being hidden behind a skip.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from typing import Any

import conventiondrift._vendor.yaml as vendored_yaml

REPO = Path(__file__).resolve().parents[2]
TEMPLATES = REPO / ".github" / "ISSUE_TEMPLATE"
SPDX_DIR = Path(__file__).resolve().parent / "data"
VENDOR = REPO / "src" / "conventiondrift" / "_vendor"
CHECK_VENDOR = REPO / "scripts" / "ci" / "check_vendor.py"

# Runs the real script against a copied vendor tree and a local sdist. The absolute pin
# cannot match a tarball we build here, so the pin is moved to this tarball's hash and the
# copied MANIFEST header is rewritten to agree. ``urlopen`` refuses, so a run that still
# tried the network would crash instead of reporting the tampered file.
CHECK_VENDOR_DRIVER = """\
import hashlib
import shutil
import sys
import urllib.request
from pathlib import Path

ci, vendor, sdist = (Path(argument) for argument in sys.argv[1:4])
sys.path.insert(0, str(ci))
import check_vendor as cv

cv.REPO = vendor.parent.parent
cv.VENDOR = vendor
cv.MANIFEST = vendor / "MANIFEST"
cv.EXPECTED_SDIST_SHA256 = hashlib.sha256(sdist.read_bytes()).hexdigest()
cv.download_sdist = lambda url, destination: shutil.copyfile(sdist, destination)


def refuses(*args: object, **kwargs: object) -> None:
    raise AssertionError("network access attempted")


urllib.request.urlopen = refuses
raise SystemExit(cv.main())
"""

# The canonical Apache License 2.0 text, as published by SPDX / apache.org. Stored beside the
# test (not fetched) so the comparison is the whole text and stays offline and reproducible.
SPDX_APACHE_2 = SPDX_DIR / "apache-2.0.spdx.txt"


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n").strip()


def _template_documents() -> dict[str, dict[str, Any]]:
    """Every parsed issue form in .github/ISSUE_TEMPLATE/, keyed by filename.

    ``config.yml`` is the chooser configuration, not a form: it has no ``name``/``body`` and is
    skipped. Parsing fails loudly on invalid YAML, which is the point (a broken form does not
    render on GitHub either).
    """
    documents: dict[str, dict[str, Any]] = {}
    for path in sorted(TEMPLATES.glob("*.yml")):
        document = vendored_yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(document, dict) or "name" not in document:
            continue
        documents[path.name] = document
    return documents


def _template_intent_text(document: dict[str, Any]) -> str:
    """The words that state a template's intent: name, description and labels.

    Deliberately not the filename and not the whole body: the body contains boilerplate that
    mentions other templates ("use the False positive template instead"), which would blur
    intent matching.
    """
    parts = [str(document.get("name", "")), str(document.get("description", ""))]
    labels = document.get("labels") or []
    if isinstance(labels, list):
        parts.extend(str(label) for label in labels)
    return " ".join(parts).lower()


def _field_blob(document: dict[str, Any]) -> str:
    """The lowercased id and label of every form field, for structural assertions.

    GitHub issue forms carry the field id on the item itself (``- type: input`` then ``id:``),
    not under ``attributes``; a form whose ids sit in the wrong place is invalid on GitHub even
    though it parses as YAML, so every non-markdown item must have one.
    """
    blob: list[str] = []
    for item in document.get("body") or []:
        if not isinstance(item, dict):
            continue
        field_id = item.get("id")
        blob.append(str(field_id or ""))
        attributes = item.get("attributes")
        if isinstance(attributes, dict):
            blob.append(str(attributes.get("label", "")))
        if item.get("type") != "markdown":
            assert isinstance(field_id, str) and field_id, (
                f"form field without an item-level id: {item.get('type')!r}"
            )
    return " ".join(blob).lower()


def test_ac_r_1_license_apache_2() -> None:
    """LICENSE is the whole Apache License 2.0 text, not a fragment that mentions it."""
    expected = _text(SPDX_APACHE_2)
    # Guard the oracle itself, so a truncated data file cannot make the comparison vacuous.
    assert len(expected) > 11_000
    assert "TERMS AND CONDITIONS FOR USE, REPRODUCTION, AND DISTRIBUTION" in expected
    assert "APPENDIX: How to apply the Apache License to your work." in expected

    actual = _text(REPO / "LICENSE")

    assert actual == expected


def test_ac_r_3_issue_templates() -> None:
    """A bug report, a false-positive form and a new-checker request all exist, judged by intent."""
    documents = _template_documents()
    assert documents, f"no issue forms parsed from {TEMPLATES}"

    intents = {
        "bug": ("bug", "crash", "error", "broken", "failed"),
        "false positive": ("false positive", "false-positive", "wrongly warned", "warned that"),
        "new checker": ("new checker", "new check", "new rule", "should learn to check"),
    }

    matched: dict[str, str] = {}
    for intent, keywords in intents.items():
        hits = [
            filename
            for filename, document in documents.items()
            if any(keyword in _template_intent_text(document) for keyword in keywords)
        ]
        assert hits, f"no issue form states the {intent!r} intent (looked for {keywords})"
        assert len(hits) == 1, f"the {intent!r} intent is claimed by more than one form: {hits}"
        matched[intent] = hits[0]

    # The three intents must be three different forms, not one form worded broadly.
    assert len(set(matched.values())) == 3

    bug = documents[matched["bug"]]
    false_positive = documents[matched["false positive"]]
    new_checker = documents[matched["new checker"]]

    # A bug report that cannot be reproduced is not actionable: it must ask for reproduction
    # and for what was expected.
    bug_fields = _field_blob(bug)
    assert "repro" in bug_fields
    assert "expect" in bug_fields

    # A false positive is about one rule the tool got wrong: the form must name the rule and
    # ask why the code actually follows it.
    false_positive_fields = _field_blob(false_positive)
    assert "rule" in false_positive_fields
    assert "why" in false_positive_fields

    # A new-checker request must ask for example rules as people write them.
    new_checker_text = (
        _field_blob(new_checker) + " " + str(new_checker.get("description", "")).lower()
    )
    assert "rule" in new_checker_text
    assert "example" in new_checker_text


def test_ac_r_7_docs_state_no_telemetry() -> None:
    """The docs carry the 'no telemetry' claim as a stated invariant, not as an aside.

    It lives today in docs/SPEC.md section 9.1 (security invariants) and is restated by
    AC-R.7 in section 5 and by THREAT-MODEL.md T-14. The README has no user-facing section yet
    (see the module docstring): that half of the AC is reported, not asserted here.
    """
    spec = (REPO / "docs" / "SPEC.md").read_text(encoding="utf-8")
    assert "No telemetry (§13)." in spec
    assert 'docs state "no telemetry"' in spec

    threat_model = (REPO / "THREAT-MODEL.md").read_text(encoding="utf-8")
    assert "AC-R.7" in threat_model
    assert "telemetry" in threat_model.lower()

    # The claim must be about the product, not a passing mention of the word: SPEC states it as
    # a negative ("no telemetry"), never as a feature to enable.
    assert "no telemetry" in spec.lower()


def test_ac_r_8_required_files() -> None:
    """The four release policy files exist in the repository root and carry content."""
    for name in ("SECURITY.md", "CODE_OF_CONDUCT.md", "CHANGELOG.md", "THREAT-MODEL.md"):
        path = REPO / name
        assert path.is_file(), f"missing required release file: {name}"
        assert path.stat().st_size > 0, f"required release file is empty: {name}"


def _vendor_copy(tmp_path: Path) -> Path:
    """A writable copy of the vendored payload and MANIFEST, never ``src/`` itself."""
    copy = tmp_path / "_vendor"
    # The imported vendored package leaves __pycache__ here; it is not payload and the
    # production check refuses it, so it must not reach the copied tree.
    shutil.copytree(VENDOR, copy, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    # A Windows checkout may hold CRLF; the committed payload and the MANIFEST hashes are
    # LF, so the copy is normalised to what the repository stores.
    for path in [*(copy / "yaml").glob("*.py"), copy / "LICENSE"]:
        data = path.read_bytes()
        normalised = data.replace(b"\r\n", b"\n")
        if normalised != data:
            path.write_bytes(normalised)
    return copy


def _build_sdist(vendor: Path, dest: Path) -> str:
    """A sdist with the same ``lib/yaml/*.py`` set and LICENSE as the copied vendor tree."""
    root = "pyyaml-6.0.3"
    with tarfile.open(dest, "w:gz") as archive:
        for path in sorted((vendor / "yaml").glob("*.py")):
            archive.add(path, arcname=f"{root}/lib/yaml/{path.name}")
        archive.add(vendor / "LICENSE", arcname=f"{root}/LICENSE")
    return hashlib.sha256(dest.read_bytes()).hexdigest()


def _run_check_vendor(
    tmp_path: Path, vendor: Path, sdist: Path
) -> subprocess.CompletedProcess[str]:
    driver = tmp_path / "run_check_vendor.py"
    driver.write_text(CHECK_VENDOR_DRIVER, encoding="utf-8")
    # Our own driver, run with this interpreter and no shell; nothing here is user input.
    return subprocess.run(  # noqa: S603
        [sys.executable, str(driver), str(CHECK_VENDOR.parent), str(vendor), str(sdist)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )


def test_sec_t16_vendor_manifest_hash_mismatch_fails(tmp_path: Path) -> None:
    """SEC-T16: a tampered vendored file fails the hash check, offline; clean bytes pass."""
    vendor = _vendor_copy(tmp_path)
    sdist = tmp_path / "pyyaml-6.0.3.tar.gz"
    digest = _build_sdist(vendor, sdist)

    manifest = vendor / "MANIFEST"
    lines = manifest.read_text(encoding="utf-8").splitlines(keepends=True)
    rewritten = [
        f"# sdist-sha256: {digest}\n" if line.startswith("# sdist-sha256:") else line
        for line in lines
    ]
    assert rewritten != lines, "MANIFEST must carry the sdist-sha256 header"
    manifest.write_text("".join(rewritten), encoding="utf-8")

    clean = _run_check_vendor(tmp_path, vendor, sdist)
    assert clean.returncode == 0, clean.stderr
    assert "ok:" in clean.stdout
    assert "network access attempted" not in clean.stderr

    tampered = vendor / "yaml" / "reader.py"
    tampered.write_bytes(tampered.read_bytes() + b"\n# tampered\n")

    failed = _run_check_vendor(tmp_path, vendor, sdist)
    assert failed.returncode != 0
    assert "yaml/reader.py" in failed.stderr, failed.stderr
    assert "MANIFEST hash does not match" in failed.stderr, failed.stderr
    assert "network access attempted" not in failed.stderr, failed.stderr
