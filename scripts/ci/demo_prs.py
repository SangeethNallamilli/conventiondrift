#!/usr/bin/env python3
"""Create and maintain the standing T-037 ci-demo PRs (CON-63, AC-N3.11 / AC-R.2 / AC-N2.3 demo).

Three failing-PR demos, each with a passing control:
  * action pin: workflow_dispatch-only workflow with an unpinned GitHub-owned
    action (actions/checkout@v4) -> pin-lint fails. It is never triggered by a PR.
  * dependency pin: appends an unpinned dependency to requirements/mutation.in
    -> lockfile (uv compile compare) fails; nothing installs mutation.in on a PR.
  * DCO: a commit with no Signed-off-by -> dco fails.
The benchmark-slowdown demo comes from the T-N2.3/CON-60 branch supplied with
--benchmark-branch and is labelled, not authored here.

Dry-run is the default and makes zero network calls. --apply uses read/write
GitHub REST calls through the authenticated `gh` CLI: it creates only missing
labels, branches, commits, PRs and missing labels on those PRs. It never
deletes, edits or force-updates an existing branch or PR, never pushes to the
base branch, and never merges. All demo/control PRs carry do-not-merge.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import subprocess
import sys
import urllib.parse
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

REPO_DEFAULT = "SangeethNallamilli/conventiondrift"
BASE_DEFAULT = "release/develop"
LABEL_DEMO = "ci-demo"
LABEL_CONTROL = "ci-demo-control"
LABEL_DO_NOT_MERGE = "do-not-merge"
LABEL_SPECS: dict[str, tuple[str, str]] = {
    LABEL_DEMO: ("b60205", "Intentional failing-PR demo; never merge"),
    LABEL_CONTROL: ("0e8a16", "Passing control for a ci-demo PR; never merge"),
    LABEL_DO_NOT_MERGE: ("5319e7", "Standing demo PR: do not merge"),
}
NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
REF_RE = re.compile(r"^[A-Za-z0-9._][A-Za-z0-9._/-]*$")
PINNED_CHECKOUT = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1"


class DemoError(ValueError):
    """A demo definition or GitHub operation failed."""


@dataclass(frozen=True)
class DemoSpec:
    key: str
    phrase: str
    title: str
    branch: str
    labels: tuple[str, ...]
    commit_message: str
    writes: tuple[tuple[str, str], ...] = ()
    appends: tuple[tuple[str, str], ...] = ()
    signed_off: bool = True
    expected: str = "pass"
    needs_benchmark_branch: bool = False
    body: str = ""


def _workflow(step_uses: str) -> str:
    return (
        "# Standing ci-demo PR (CON-63 / T-037): DO NOT MERGE.\n"
        "# workflow_dispatch only, so a pull request never runs this workflow.\n"
        "name: ci-demo-action-pin\n"
        "on:\n"
        "  workflow_dispatch:\n"
        "permissions:\n"
        "  contents: read\n"
        "jobs:\n"
        "  demo:\n"
        "    runs-on: ubuntu-latest\n"
        "    timeout-minutes: 5\n"
        "    steps:\n"
        f"      - uses: {step_uses}\n"
    )


ACTION_PIN_FAIL = _workflow("actions/checkout@v4")
ACTION_PIN_CONTROL = _workflow(PINNED_CHECKOUT)
DCO_FILE = "ci-demo/dco.txt"
DCO_CONTENT = "Standing ci-demo DCO demo. DO NOT MERGE.\n"


def _body(expected: str, detail: str) -> str:
    return (
        "**DO NOT MERGE.** Standing T-037 failing-PR demo / control. "
        "It is intentionally labelled `do-not-merge`; see `RELEASING.md`.\n\n"
        f"- Expected CI result: {expected}\n"
        f"- What it shows: {detail}\n"
        "- Safety: this PR is a demonstration fixture only; it is safe for "
        "Actions to run (GitHub-owned action in an untriggered workflow, or no "
        "installed dependency changes).\n"
    )


DEMOS: tuple[DemoSpec, ...] = (
    DemoSpec(
        key="action-pin",
        phrase="ci-demo PR 'action pin'",
        title="ci-demo: action pin (expected pin-lint failure, DO NOT MERGE)",
        branch="ci-demo/action-pin",
        labels=(LABEL_DEMO, LABEL_DO_NOT_MERGE),
        commit_message=(
            "ci-demo: add unpinned GitHub-owned action for pin-lint failure\n\n"
            "Standing failing-PR demo (CON-63 / T-037). DO NOT MERGE.\n"
            "The workflow is workflow_dispatch-only and uses the GitHub-owned\n"
            "actions/checkout action by a mutable tag, so pin-lint fails without\n"
            "running anything on this pull request."
        ),
        writes=((".github/workflows/ci-demo-action-pin.yml", ACTION_PIN_FAIL),),
        expected="fail: pin-lint",
        body=_body(
            "fail: `pin-lint` (and the required `ci` aggregate)",
            "an unpinned third-party `uses:` in a workflow_dispatch-only workflow "
            "fails `scripts/ci/check_action_pins.py`; the action is GitHub-owned "
            "and the workflow is never triggered by the PR",
        ),
    ),
    DemoSpec(
        key="action-pin-control",
        phrase="ci-demo PR 'action pin control'",
        title="ci-demo: action pin control (expected pass, DO NOT MERGE)",
        branch="ci-demo/action-pin-control",
        labels=(LABEL_CONTROL, LABEL_DO_NOT_MERGE),
        commit_message=(
            "ci-demo: add SHA-pinned GitHub-owned action control\n\n"
            "Passing control for the action-pin demo (CON-63 / T-037). DO NOT MERGE.\n"
            "Same workflow_dispatch-only workflow, pinned by full commit SHA with a\n"
            "version comment, so pin-lint passes."
        ),
        writes=((".github/workflows/ci-demo-action-pin-control.yml", ACTION_PIN_CONTROL),),
        expected="pass",
        body=_body(
            "pass (all required CI checks)",
            "the same GitHub-owned action pinned to a full 40-character commit SHA "
            "with a version comment passes `pin-lint`, the control for the action-pin demo",
        ),
    ),
    DemoSpec(
        key="dependency-pin",
        phrase="ci-demo PR 'dependency pin'",
        title="ci-demo: dependency pin (expected lockfile failure, DO NOT MERGE)",
        branch="ci-demo/dependency-pin",
        labels=(LABEL_DEMO, LABEL_DO_NOT_MERGE),
        commit_message=(
            "ci-demo: add unpinned dependency to mutation input for lockfile failure\n\n"
            "Standing failing-PR demo (CON-63 / T-037). DO NOT MERGE.\n"
            "requests is appended to requirements/mutation.in without a pin or hash;\n"
            "the lockfile job's uv compile compare fails. PR jobs never install\n"
            "mutation.in, so the demo dependency is never installed."
        ),
        appends=(("requirements/mutation.in", "requests\n"),),
        expected="fail: lockfile",
        body=_body(
            "fail: `lockfile` (and the required `ci` aggregate)",
            "an unpinned dependency in `requirements/mutation.in` does not match "
            "the committed `requirements/mutation.txt` when checked; the mutation "
            "lock is never installed on a PR, so the introduced package is never installed",
        ),
    ),
    DemoSpec(
        key="dependency-pin-control",
        phrase="ci-demo PR 'dependency pin control'",
        title="ci-demo: dependency pin control (expected pass, DO NOT MERGE)",
        branch="ci-demo/dependency-pin-control",
        labels=(LABEL_CONTROL, LABEL_DO_NOT_MERGE),
        commit_message=(
            "ci-demo: add comment-only lockfile input control\n\n"
            "Passing control for the dependency-pin demo (CON-63 / T-037). DO NOT MERGE.\n"
            "requirements/mutation.in gains only a comment, so uv compile output still\n"
            "matches requirements/mutation.txt and the lockfile job passes."
        ),
        appends=(
            (
                "requirements/mutation.in",
                "# ci-demo control: comment only, no dependency change\n",
            ),
        ),
        expected="pass",
        body=_body(
            "pass (all required CI checks)",
            "a comment-only edit to `requirements/mutation.in` keeps the compiled lock "
            "unchanged, so `lockfile` passes; the control for the dependency-pin demo",
        ),
    ),
    DemoSpec(
        key="dco",
        phrase="ci-demo PR 'DCO'",
        title="ci-demo: DCO missing sign-off (expected dco failure, DO NOT MERGE)",
        branch="ci-demo/dco",
        labels=(LABEL_DEMO, LABEL_DO_NOT_MERGE),
        commit_message=(
            "ci-demo: add DCO demo file without a Signed-off-by trailer\n\n"
            "Standing failing-PR demo (CON-63 / T-037). DO NOT MERGE.\n"
            "This commit is intentionally unsigned: the dco job must reject it."
        ),
        writes=((DCO_FILE, DCO_CONTENT),),
        signed_off=False,
        expected="fail: dco",
        body=_body(
            "fail: `dco` (and the required `ci` aggregate)",
            "the commit has no `Signed-off-by:` trailer, so `scripts/ci/check_dco.py` "
            "fails; the control on the same file is signed off",
        ),
    ),
    DemoSpec(
        key="dco-control",
        phrase="ci-demo PR 'DCO control'",
        title="ci-demo: DCO signed-off control (expected pass, DO NOT MERGE)",
        branch="ci-demo/dco-control",
        labels=(LABEL_CONTROL, LABEL_DO_NOT_MERGE),
        commit_message=(
            "ci-demo: add DCO control file with Signed-off-by\n\n"
            "Passing control for the DCO demo (CON-63 / T-037). DO NOT MERGE."
        ),
        writes=((DCO_FILE, DCO_CONTENT),),
        signed_off=True,
        expected="pass",
        body=_body(
            "pass (all required CI checks)",
            "the same file is committed with a `Signed-off-by:` trailer, so `dco` "
            "passes; the control for the DCO demo",
        ),
    ),
    DemoSpec(
        key="benchmark-slowdown",
        phrase="ci-demo PR 'benchmark slowdown'",
        title="ci-demo: benchmark slowdown (expected bench regression failure, DO NOT MERGE)",
        branch="",
        labels=(LABEL_DEMO, LABEL_DO_NOT_MERGE),
        commit_message="",
        expected="fail: bench (regression gate)",
        needs_benchmark_branch=True,
        body=_body(
            "fail: `bench` regression gate (the non-blocking bench workflow; the "
            "required `ci` aggregate is unaffected until RD promotes bench after 5 "
            "green hosted runs)",
            "the production-code slowdown branch from T-N2.3/CON-60 is more than 20% "
            "slower than the last 5 main-run medians on B10k/B500; the branch is "
            "authored by T-N2.3 and only opened/labelled here",
        ),
    ),
)


def _has_signoff(message: str) -> bool:
    return any(line.lower().startswith("signed-off-by:") for line in message.splitlines())


def validate_specs(specs: Sequence[DemoSpec]) -> None:
    """Static safety invariants for the standing demos (fail closed)."""
    keys = [spec.key for spec in specs]
    if len(keys) != len(set(keys)):
        raise DemoError("duplicate demo keys")
    seen_branches: set[str] = set()
    for spec in specs:
        if LABEL_DO_NOT_MERGE not in spec.labels:
            raise DemoError(f"{spec.key}: every demo/control must carry {LABEL_DO_NOT_MERGE}")
        if "DO NOT MERGE" not in spec.body:
            raise DemoError(f"{spec.key}: PR body must say DO NOT MERGE")
        if spec.needs_benchmark_branch:
            if spec.writes or spec.appends:
                raise DemoError(f"{spec.key}: benchmark demo must not author code changes")
            continue
        if not REF_RE.fullmatch(spec.branch) or spec.branch.startswith("/"):
            raise DemoError(f"{spec.key}: invalid branch {spec.branch!r}")
        if spec.branch in seen_branches:
            raise DemoError(f"{spec.key}: duplicate branch {spec.branch}")
        seen_branches.add(spec.branch)
        if spec.key == "action-pin":
            path, content = spec.writes[0]
            if not path.startswith(".github/workflows/"):
                raise DemoError("action-pin demo must add a workflow file")
            if "workflow_dispatch:" not in content or re.search(
                r"^\s*(pull_request|push):", content, re.M
            ):
                raise DemoError("action-pin demo workflow must be workflow_dispatch-only")
            uses = re.findall(r"uses:\s*(\S+)", content)
            if not uses or not all(u.startswith("actions/") for u in uses):
                raise DemoError("action-pin demo must use only GitHub-owned actions")
            if any(re.search(r"@[0-9a-f]{40}$", u) for u in uses):
                raise DemoError("action-pin demo must contain an unpinned action")
        if spec.key == "action-pin-control":
            _, content = spec.writes[0]
            if "workflow_dispatch:" not in content or re.search(
                r"^\s*(pull_request|push):", content, re.M
            ):
                raise DemoError("action-pin control workflow must be workflow_dispatch-only")
            uses = re.findall(r"uses:\s*(\S+)", content)
            if len(uses) != 1 or not re.search(r"^actions/[^@]+@[0-9a-f]{40}$", uses[0]):
                raise DemoError("action-pin control must pin one GitHub-owned action to 40 hex")
            line = next(line for line in content.splitlines() if "uses:" in line)
            if "#" not in line or not line.split("#", 1)[1].strip():
                raise DemoError("action-pin control pin needs a version comment")
        if spec.key == "dependency-pin":
            paths = [p for p, _ in spec.appends]
            if paths != ["requirements/mutation.in"]:
                raise DemoError("dependency-pin demo may only edit requirements/mutation.in")
            if any(p.endswith(".txt") for p in paths):
                raise DemoError("dependency-pin demo must never edit an installed lockfile")
            if not any("requests" in addition for _, addition in spec.appends):
                raise DemoError("dependency-pin demo must add an unpinned dependency")
        if spec.key == "dependency-pin-control":
            if [p for p, _ in spec.appends] != ["requirements/mutation.in"]:
                raise DemoError("dependency-pin control may only edit requirements/mutation.in")
            if any(
                line.strip() and not line.lstrip().startswith("#")
                for _, addition in spec.appends
                for line in addition.splitlines()
            ):
                raise DemoError("dependency-pin control must add only comments")
        if spec.key == "dco":
            if spec.signed_off or _has_signoff(spec.commit_message):
                raise DemoError("DCO failing demo must not have Signed-off-by")
        if spec.key == "dco-control":
            if not spec.signed_off:
                raise DemoError("DCO control must be signed off")
        if not spec.signed_off and spec.key != "dco":
            raise DemoError(f"{spec.key}: only the DCO demo may be unsigned")


def plan_text(repo: str, base: str, benchmark_branch: str | None) -> str:
    lines = [
        "DRY RUN: no GitHub API calls and no public changes. Re-run with --apply to create.",
        f"repo: {repo}  base: {base}",
        "Labels to ensure: " + ", ".join(LABEL_SPECS),
    ]
    for spec in DEMOS:
        if spec.needs_benchmark_branch and not benchmark_branch:
            lines.append(f"  [pending] {spec.phrase}: supply --benchmark-branch from T-N2.3/CON-60")
            continue
        branch = benchmark_branch if spec.needs_benchmark_branch else spec.branch
        lines.append(
            f"  [plan] {spec.phrase}: branch {branch} -> PR into {base} "
            f"labels={','.join(spec.labels)} expected={spec.expected}"
        )
    return "\n".join(lines)


def _gh(args: Sequence[str], stdin: bytes | None = None) -> bytes:
    try:
        completed = subprocess.run(["gh", *args], input=stdin, capture_output=True, check=False)
    except OSError as exc:
        raise DemoError(f"cannot run gh: {exc}") from exc
    if completed.returncode != 0:
        detail = completed.stderr.decode("utf-8", "replace").strip()[:300]
        raise DemoError(f"gh {' '.join(args[:3])} failed (exit {completed.returncode}): {detail}")
    return completed.stdout


def _api(method: str, endpoint: str, payload: Mapping[str, object] | None = None) -> object:
    args = ["api"]
    if method != "GET":
        args += ["-X", method]
    args += ["-H", "Accept: application/vnd.github+json"]
    stdin: bytes | None = None
    if payload is not None:
        args += ["--input", "-"]
        stdin = json.dumps(payload).encode("utf-8")
    args.append(endpoint)
    raw = _gh(args, stdin=stdin)
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DemoError(f"GitHub API returned invalid JSON for {endpoint}: {exc}") from exc


def _api_dict(
    method: str, endpoint: str, payload: Mapping[str, object] | None = None
) -> dict[str, object]:
    data = _api(method, endpoint, payload)
    if not isinstance(data, dict):
        raise DemoError(f"GitHub API {endpoint} did not return an object")
    return data


def _api_list(method: str, endpoint: str) -> list[object]:
    data = _api(method, endpoint)
    if not isinstance(data, list):
        raise DemoError(f"GitHub API {endpoint} did not return a list")
    return data


def _api_optional_dict(method: str, endpoint: str) -> dict[str, object] | None:
    try:
        return _api_dict(method, endpoint)
    except DemoError as exc:
        if "HTTP 404" in str(exc):
            return None
        raise


LABEL_PAGE_SIZE = 100
MAX_LIST_PAGES = 1000


def _api_paginated_list(endpoint: str) -> list[object]:
    items: list[object] = []
    separator = "&" if "?" in endpoint else "?"
    for page in range(1, MAX_LIST_PAGES + 1):
        batch = _api_list("GET", f"{endpoint}{separator}page={page}")
        items.extend(batch)
        if len(batch) < LABEL_PAGE_SIZE:
            return items
    raise DemoError(f"GitHub API list exceeded {MAX_LIST_PAGES} pages: {endpoint}")


def _ensure_labels(repo: str) -> list[str]:
    existing = _api_paginated_list(f"/repos/{repo}/labels?per_page={LABEL_PAGE_SIZE}")
    names = {str(item.get("name")) for item in existing if isinstance(item, dict)}
    created: list[str] = []
    for name, (color, description) in LABEL_SPECS.items():
        if name in names:
            continue
        created_label = _api(
            "POST",
            f"/repos/{repo}/labels",
            {"name": name, "color": color, "description": description},
        )
        if not isinstance(created_label, (dict, list)):
            raise DemoError(f"cannot create label {name}")
        created.append(name)
    return created


def _read_base_file(repo: str, base: str, path: str) -> str:
    encoded = urllib.parse.quote(path, safe="/")
    data = _api_dict(
        "GET", f"/repos/{repo}/contents/{encoded}?ref={urllib.parse.quote(base, safe='')}"
    )
    content = data.get("content")
    encoding = data.get("encoding")
    if not isinstance(content, str) or encoding != "base64":
        raise DemoError(f"cannot read base file {path}")
    try:
        return base64.b64decode(content).decode("utf-8")
    except (ValueError, UnicodeDecodeError) as exc:
        raise DemoError(f"base file {path} is not UTF-8 text: {exc}") from exc


def _commit_message(spec: DemoSpec, author_name: str, author_email: str) -> str:
    message = spec.commit_message
    if spec.signed_off:
        message += f"\n\nSigned-off-by: {author_name} <{author_email}>"
    return message


def _create_branch(
    repo: str,
    base: str,
    base_sha: str,
    base_tree: str,
    spec: DemoSpec,
    author_name: str,
    author_email: str,
) -> str:
    blobs: list[dict[str, object]] = []
    for path, content in spec.writes:
        blob = _api_dict(
            "POST", f"/repos/{repo}/git/blobs", {"content": content, "encoding": "utf-8"}
        )
        blobs.append({"path": path, "mode": "100644", "type": "blob", "sha": blob["sha"]})
    for path, addition in spec.appends:
        old = _read_base_file(repo, base, path)
        if old and not old.endswith("\n"):
            old += "\n"
        new_content = old + addition
        blob = _api_dict(
            "POST", f"/repos/{repo}/git/blobs", {"content": new_content, "encoding": "utf-8"}
        )
        blobs.append({"path": path, "mode": "100644", "type": "blob", "sha": blob["sha"]})
    tree = _api_dict(
        "POST",
        f"/repos/{repo}/git/trees",
        {"base_tree": base_tree, "tree": blobs},
    )
    commit = _api_dict(
        "POST",
        f"/repos/{repo}/git/commits",
        {
            "message": _commit_message(spec, author_name, author_email),
            "tree": tree["sha"],
            "parents": [base_sha],
            "author": {"name": author_name, "email": author_email},
            "committer": {"name": author_name, "email": author_email},
        },
    )
    _api_dict(
        "POST",
        f"/repos/{repo}/git/refs",
        {"ref": f"refs/heads/{spec.branch}", "sha": commit["sha"]},
    )
    return str(commit["sha"])


def _ensure_pr(repo: str, base: str, spec: DemoSpec, head: str) -> tuple[int, str, bool]:
    owner = repo.split("/", 1)[0]
    query = urllib.parse.urlencode({"state": "open", "head": f"{owner}:{head}", "base": base})
    pulls = _api_list("GET", f"/repos/{repo}/pulls?{query}")
    for item in pulls:
        if isinstance(item, dict) and isinstance(item.get("number"), int):
            number = int(str(item["number"]))
            url = str(item.get("html_url", ""))
            created = False
            break
    else:
        pr = _api_dict(
            "POST",
            f"/repos/{repo}/pulls",
            {"title": spec.title, "head": head, "base": base, "body": spec.body},
        )
        number = int(str(pr["number"]))
        url = str(pr.get("html_url", ""))
        created = True
    current = _api_list("GET", f"/repos/{repo}/issues/{number}/labels?per_page=100")
    present = {str(item.get("name")) for item in current if isinstance(item, dict)}
    missing = [label for label in spec.labels if label not in present]
    if missing:
        labelled = _api("POST", f"/repos/{repo}/issues/{number}/labels", {"labels": missing})
        if not isinstance(labelled, (dict, list)):
            raise DemoError(f"cannot label PR #{number}")
    return number, url, created


def apply_demos(
    repo: str,
    base: str,
    *,
    author_name: str,
    author_email: str,
    benchmark_branch: str | None = None,
) -> list[str]:
    if not NAME_RE.fullmatch(repo):
        raise DemoError(f"invalid repository {repo!r}; expected OWNER/NAME")
    if not REF_RE.fullmatch(base) or base.startswith("/"):
        raise DemoError(f"invalid base branch {base!r}")
    if not author_name.strip() or not author_email.strip() or "@" not in author_email:
        raise DemoError("--author-name and a valid --author-email are required with --apply")
    if benchmark_branch is not None and (
        not REF_RE.fullmatch(benchmark_branch) or benchmark_branch.startswith("/")
    ):
        raise DemoError(f"invalid benchmark branch {benchmark_branch!r}")
    validate_specs(DEMOS)
    results: list[str] = []
    created_labels = _ensure_labels(repo)
    results.append(
        "labels: " + (f"created {', '.join(created_labels)}" if created_labels else "all present")
    )
    base_ref = _api_dict("GET", f"/repos/{repo}/git/ref/heads/{base}")
    base_obj = base_ref.get("object")
    if not isinstance(base_obj, dict) or not isinstance(base_obj.get("sha"), str):
        raise DemoError(f"cannot resolve base branch {base}")
    base_sha = str(base_obj["sha"])
    base_commit = _api_dict("GET", f"/repos/{repo}/git/commits/{base_sha}")
    base_tree_obj = base_commit.get("tree")
    if not isinstance(base_tree_obj, dict) or not isinstance(base_tree_obj.get("sha"), str):
        raise DemoError("cannot resolve base tree")
    base_tree = str(base_tree_obj["sha"])

    for spec in DEMOS:
        if spec.needs_benchmark_branch:
            if not benchmark_branch:
                results.append(f"{spec.phrase}: pending T-N2.3/CON-60 branch (skipped)")
                continue
            ref = _api_optional_dict("GET", f"/repos/{repo}/git/ref/heads/{benchmark_branch}")
            if ref is None:
                raise DemoError(f"benchmark branch {benchmark_branch} does not exist")
            head = benchmark_branch
            branch_status = f"existing benchmark branch {head}"
        else:
            existing = _api_optional_dict("GET", f"/repos/{repo}/git/ref/heads/{spec.branch}")
            if existing is not None:
                head = spec.branch
                branch_status = f"existing branch {head} (left untouched)"
            else:
                commit_sha = _create_branch(
                    repo, base, base_sha, base_tree, spec, author_name, author_email
                )
                head = spec.branch
                branch_status = f"created branch {head} at {commit_sha[:12]}"
        number, url, created = _ensure_pr(repo, base, spec, head)
        pr_status = "created PR" if created else "existing PR"
        results.append(f"{spec.phrase}: {branch_status}; {pr_status} #{number} {url}".rstrip())
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", default=REPO_DEFAULT)
    parser.add_argument("--base", default=BASE_DEFAULT)
    parser.add_argument("--author-name", default="")
    parser.add_argument("--author-email", default="")
    parser.add_argument(
        "--benchmark-branch",
        default=None,
        help="existing T-N2.3/CON-60 branch to open the benchmark-slowdown demo from",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="create missing labels, branches, PRs and PR labels (default: dry-run)",
    )
    args = parser.parse_args(argv)
    try:
        validate_specs(DEMOS)
        if not args.apply:
            print(plan_text(args.repo, args.base, args.benchmark_branch))
            return 0
        if not NAME_RE.fullmatch(args.repo):
            raise DemoError(f"invalid repository {args.repo!r}; expected OWNER/NAME")
        if not REF_RE.fullmatch(args.base) or args.base.startswith("/"):
            raise DemoError(f"invalid base branch {args.base!r}")
        results = apply_demos(
            args.repo,
            args.base,
            author_name=args.author_name,
            author_email=args.author_email,
            benchmark_branch=args.benchmark_branch,
        )
    except DemoError as exc:
        print(f"demo-prs: error: {exc}", file=sys.stderr)
        return 1
    for line in results:
        print(f"demo-prs: {line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
