"""Tests for tools/gen_bench_repo.py (T-052): composition, determinism, E.12 labels."""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from types import ModuleType

import pytest

from bench import benchlib

GEN = benchlib.GENERATOR


def _gen(profile: str, seed: int, out: Path) -> dict:
    proc = subprocess.run(  # noqa: S603 - argv list, no shell
        [
            sys.executable,
            str(GEN),
            "--profile",
            profile,
            "--seed",
            str(seed),
            "--out",
            str(out),
        ],
        check=False,
        capture_output=True,
    )
    # CON-11: a failure shows the generator's stderr (e.g. its composition errors).
    assert proc.returncode == 0, proc.stderr.decode(errors="replace")
    return json.loads(out.with_name(out.name + ".manifest.json").read_text(encoding="utf-8"))


def test_failed_generator_call_shows_its_stderr(tmp_path: Path) -> None:
    """CON-11: a failing `_gen` names the generator's stderr, not just the exit code."""
    with pytest.raises(AssertionError, match=r"invalid choice: .?no-such-profile") as exc:
        _gen("no-such-profile", 7, tmp_path / "out")
    # The message itself is the stderr (argparse's usage line), not only pytest's
    # introspection of the CompletedProcess repr.
    assert str(exc.value).startswith("usage: gen_bench_repo.py")


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(  # noqa: S603 - argv list, no shell
        ["git", *args],  # noqa: S607 - git from PATH by design
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout


@pytest.fixture(scope="module")
def b500_pair(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict, Path, dict]:
    d = tmp_path_factory.mktemp("gen")
    a, b = d / "b500_a", d / "b500_b"
    return a, _gen("b500", benchlib.BENCH_SEED, a), b, _gen("b500", benchlib.BENCH_SEED, b)


@pytest.fixture(scope="module")
def smoke(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict]:
    out = tmp_path_factory.mktemp("gen") / "smoke"
    return out, _gen("smoke", 7, out)


def test_git_env_isolates_config_and_keeps_windows_runtime() -> None:
    """The generator's git env is isolated and keeps Windows runtime variables."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("gen_bench_repo", GEN)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    env = mod.git_env()
    assert env["GIT_CONFIG_NOSYSTEM"] == "1"
    cfg = Path(env["GIT_CONFIG_GLOBAL"])
    assert cfg.is_file()
    assert cfg.read_text(encoding="utf-8") == ""
    assert cfg != Path(os.devnull)
    assert env["USERPROFILE"] == env["HOME"]
    assert env["PATH"] == os.environ.get("PATH", os.defpath)


def test_git_env_ignores_poisoned_shared_gitconfig() -> None:
    """A planted config in the old shared cd-bench-git-home location has no effect."""
    import importlib.util

    old_home = Path(tempfile.gettempdir()) / "cd-bench-git-home"
    old_home.mkdir(parents=True, exist_ok=True)
    poison = old_home / "isolated.gitconfig"
    previous = poison.read_text(encoding="utf-8") if poison.exists() else None
    poison.write_text("[user]\n\tname = poison\n[alias]\n\tident = !echo pwned\n", encoding="utf-8")
    try:
        spec = importlib.util.spec_from_file_location("gen_bench_repo", GEN)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        env = mod.git_env()
        cfg = Path(env["GIT_CONFIG_GLOBAL"])
        assert cfg.resolve() != poison.resolve()
        assert Path(env["HOME"]).resolve() != old_home.resolve()
        assert cfg.read_text(encoding="utf-8") == ""
        # --global + a non-repo cwd, so this worktree's config cannot leak in.
        empty = Path(tempfile.mkdtemp())
        try:
            got_name = subprocess.run(
                ["git", "config", "--global", "--get", "user.name"],  # noqa: S607 - git from PATH by design
                env=env,
                cwd=empty,
                capture_output=True,
                text=True,
                check=False,
            )
            assert "poison" not in got_name.stdout
            assert got_name.returncode != 0
            alias = subprocess.run(
                ["git", "ident"],  # noqa: S607 - git from PATH by design
                env=env,
                cwd=empty,
                capture_output=True,
                text=True,
                check=False,
            )
            assert "pwned" not in alias.stdout
            assert alias.returncode != 0
        finally:
            shutil.rmtree(empty, ignore_errors=True)
    finally:
        if previous is None:
            try:
                poison.unlink()
            except OSError:
                pass
        else:
            poison.write_text(previous, encoding="utf-8")


def test_b500_composition_matches_spec(b500_pair: tuple) -> None:
    _, m, _, _ = b500_pair
    assert m["composition_errors"] == []
    c = m["composition"]
    assert c["py_files"] == 500
    assert 0.9 * 16384 <= c["size_bytes"]["mean"] <= 1.1 * 16384
    assert c["size_bytes"]["files_512k_to_1m"] >= 2
    assert c["size_bytes"]["max"] <= 1_048_576
    assert c["commits"]["total"] == 500
    assert c["commits"]["merges"] == 50
    assert c["commits"]["span_days"] == 730.0
    assert 2.5 <= c["commits"]["files_per_commit_mean_excl_root"] <= 3.5
    assert c["prs"]["bench-pr"]["py_files_changed"] == 10
    assert len(m["rules"]) >= 10
    default_checkers = {
        "logging",
        "http-client",
        "test-framework",
        "string-format",
        "exceptions",
        "type-hints",
        "package-manager",
    }
    assert {r["checker"] for r in m["rules"]} == default_checkers


def test_b500_same_seed_identical_shas_and_trees(b500_pair: tuple) -> None:
    a, ma, b, mb = b500_pair
    assert ma == mb  # manifest is byte-for-byte content-identical (no timings in it)
    assert (
        a.with_name(a.name + ".manifest.json").read_bytes()
        == b.with_name(b.name + ".manifest.json").read_bytes()
    )
    assert _git(a, "for-each-ref") == _git(b, "for-each-ref")
    assert _git(a, "rev-list", "--all") == _git(b, "rev-list", "--all")
    assert ma["composition"]["refs"] == mb["composition"]["refs"]
    assert _git(a, "rev-parse", "main^{tree}") == _git(b, "rev-parse", "main^{tree}")


def test_manifest_records_seed_and_script_hash(b500_pair: tuple) -> None:
    _, m, _, _ = b500_pair
    assert m["seed"] == benchlib.BENCH_SEED
    assert m["script_sha256"] == hashlib.sha256(GEN.read_bytes()).hexdigest()


def test_different_seed_different_repo(tmp_path: Path, smoke: tuple) -> None:
    _, m7 = smoke
    m8 = _gen("smoke", 8, tmp_path / "smoke8")
    assert m7["composition"]["refs"]["main"] != m8["composition"]["refs"]["main"]


def test_every_py_file_parses_and_is_not_generated_marked(b500_pair: tuple) -> None:
    repo = b500_pair[0]
    for p in repo.rglob("*.py"):
        text = p.read_text(encoding="utf-8")
        ast.parse(text, filename=str(p))
        head = "".join(text.splitlines(True)[:5]).lower()
        assert not ("generated" in head and "do not edit" in head), p  # AC-F3.11 exclude


def test_no_default_excluded_paths(b500_pair: tuple) -> None:
    files = _git(b500_pair[0], "ls-tree", "-r", "--name-only", "main").splitlines()
    banned = (
        "venv/",
        "env/",
        ".tox/",
        "vendor/",
        "third_party/",
        "build/",
        "dist/",
        "migrations/",
        "site-packages/",
        "node_modules/",
        "__pycache__/",
    )
    assert not [f for f in files if any(f"/{b}" in f"/{f}" for b in banned)]


def test_e12_labels_hold_by_construction(smoke: tuple) -> None:
    """The E.12 label (one case-1 finding on the requests rule) needs: no HTTP line changes after
    the root commit, every requests site changed in bench-pr-5000, and no requests left."""
    repo, m = smoke
    root = _git(repo, "rev-list", "--max-parents=0", "main").strip()
    hist = _git(repo, "log", "-p", "-U0", "--format=", f"{root}..main")
    changed = [
        ln for ln in hist.splitlines() if ln[:1] in "+-" and not ln.startswith(("+++", "---"))
    ]
    assert not [ln for ln in changed if "requests" in ln or "httpx" in ln]
    pr = m["composition"]["prs"]["bench-pr-5000"]
    assert pr["py_files_changed"] == m["profile_spec"]["large_pr_files"]
    grep = subprocess.run(
        ["git", "grep", "-l", "requests.get(", "bench-pr-5000"],  # noqa: S607 - git from PATH by design
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert grep.stdout == ""
    exp = m["expected_findings"]["bench-pr-5000"]
    assert [(e["text"], e["case"]) for e in exp] == [
        ("Use requests for HTTP calls.", "made-stale-by-code")
    ]
    share = m["oracle_http_sites_base"]
    pct = 100 * share["requests"] / (share["requests"] + share["httpx"])
    assert 20 <= pct < 80  # base Contested on overall alone, whatever recent says
    assert m["expected_findings"]["bench-pr"] == []


def test_root_commit_dated_at_start_of_span(b500_pair: tuple) -> None:
    """D-PM-27 (2): the root commit carries the first date of the 730-day span."""
    repo, m, _, _ = b500_pair
    root = _git(repo, "rev-list", "--max-parents=0", "main").split()
    assert len(root) == 1
    root_ct = int(_git(repo, "show", "-s", "--format=%ct", root[0]))
    all_ct = [int(x) for x in _git(repo, "log", "--format=%ct", "main").split()]
    assert root_ct == min(all_ct)
    assert max(all_ct) - root_ct == 730 * 86400
    assert (
        m["composition"]["root_commit"]["date_utc"] == m["composition"]["commits"]["first_date_utc"]
    )


def test_pr_changed_files_counts_every_path_and_rename_once(smoke: tuple) -> None:
    """I-12: counts.changed_files = every path of changed_files(base, head), any type."""
    repo, m = smoke
    for ref, pr in m["composition"]["prs"].items():
        mb = _git(repo, "merge-base", "main", ref).strip()
        status = _git(repo, "diff", "--name-status", "-M", mb, ref).splitlines()
        renames = [line for line in status if line.startswith("R")]
        assert len(renames) == 1, ref
        assert renames[0].split("\t")[1:] == ["docs/README.md", "docs/OVERVIEW.md"]
        assert pr["files_changed"] == len(status) == pr["py_files_changed"] + 1
        assert pr["non_py_paths_changed"] == 1


def _except_census(repo: Path, ref: str) -> dict[str, int]:
    """Independent recount with ast (the generator uses git grep on its templates)."""
    counts = {"bare": 0, "Exception": 0, "all": 0}
    paths = [
        p for p in _git(repo, "ls-tree", "-r", "--name-only", ref).split() if p.endswith(".py")
    ]
    for path in paths:
        tree = ast.parse(_git(repo, "show", f"{ref}:{path}"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                counts["all"] += 1
                if node.type is None:
                    counts["bare"] += 1
                elif isinstance(node.type, ast.Name) and node.type.id == "Exception":
                    counts["Exception"] += 1
    return counts


def test_exceptions_rules_have_separate_expected_verdicts(smoke: tuple) -> None:
    """D-PM-27 (5): the paired exceptions rules are not a conflict; each has its own verdict."""
    repo, m = smoke
    verdicts = m["exception_rule_verdicts"]
    narrow, wide = "Do not use bare except.", "Do not use bare except or catch Exception."
    assert set(verdicts) == {narrow, wide}
    for ref in ("main", *m["composition"]["prs"]):
        c = _except_census(repo, ref)
        assert c["Exception"] > 0, "the two rules must be distinguishable"
        n, w = verdicts[narrow][ref], verdicts[wide][ref]
        assert (n["relevant"], n["contradicting"]) == (c["all"], c["bare"])
        assert (w["relevant"], w["contradicting"]) == (c["all"], c["bare"] + c["Exception"])
        for v in (n, w):
            assert v["following"] * 100 >= 80 * v["relevant"]
            assert v["expected_verdict"] == "Holds"
    findings = [f for per_ref in m["expected_findings"].values() for f in per_ref]
    assert not {f["text"] for f in findings} & {narrow, wide}


def _load_generator() -> ModuleType:
    spec = importlib.util.spec_from_file_location("gen_bench_repo", GEN)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_init_without_dash_b_for_old_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """git < 2.28 has no `git init -b`; the generator falls back to symbolic-ref."""
    from fixtures import gitrepo

    gen = _load_generator()
    calls: list[tuple[str, ...]] = []
    real_git = gen.git

    def wrapped(repo: Path, *args: str) -> str:
        calls.append(args)
        return real_git(repo, *args)

    monkeypatch.setattr(gitrepo, "git_version", lambda: (2, 27, 0))
    monkeypatch.setattr(gen, "git", wrapped)
    out = tmp_path / "smoke"
    gen.generate(gen.PROFILES["smoke"], 7, out)
    assert _git(out, "rev-parse", "--abbrev-ref", "HEAD").strip() == "main"
    init_calls = [c for c in calls if c and c[0] == "init"]
    assert init_calls == [("init", "-q", ".")]
    assert any(c[:2] == ("symbolic-ref", "HEAD") for c in calls)
    assert not any("-b" in c for c in init_calls)


@pytest.fixture(scope="module")
def b10k_pair(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict, Path, dict]:
    d = tmp_path_factory.mktemp("gen10k")
    a, b = d / "b10k_a", d / "b10k_b"
    return a, _gen("b10k", benchlib.BENCH_SEED, a), b, _gen("b10k", benchlib.BENCH_SEED, b)


def test_b10k_same_seed_identical_manifest_and_refs(b10k_pair: tuple) -> None:
    """Same seed yields a byte-identical manifest and the same refs (and trees)."""
    a, ma, b, mb = b10k_pair
    assert ma == mb
    assert (
        a.with_name(a.name + ".manifest.json").read_bytes()
        == b.with_name(b.name + ".manifest.json").read_bytes()
    )
    assert _git(a, "for-each-ref") == _git(b, "for-each-ref")
    assert ma["composition"]["refs"] == mb["composition"]["refs"]
    assert _git(a, "rev-parse", "main^{tree}") == _git(b, "rev-parse", "main^{tree}")


# ------------------------------------------------------------- near-cap bench overlay (CON-82)
# Windows has no dir_fd for os.open and os.mkdir, so there the deep tests run with 0 levels:
# no deep tree is built, and the pattern and cleanup checks still run (no skip).
_DIR_FD = os.open in os.supports_dir_fd and os.mkdir in os.supports_dir_fd


def _bare_checkout(tmp_path: Path) -> Path:
    repo = tmp_path / "r"
    (repo / ".git" / "info").mkdir(parents=True)
    (repo / "keep.py").write_bytes(b"")
    return repo


def _listed(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if ".git" not in p.parts)


# #77 CR1 B1: the unit tests build 25 folders of 201 characters, about 5k characters: past
# PATH_MAX (4096), so they still prove the dir_fd build and cleanup, but under the ~8k
# the git-minimum container's filesystem allows. The bench keeps DEEP_LEVELS (60).
_UNIT_DEEP_LEVELS = 25


@pytest.mark.parametrize("pattern_set", ["te", "cr", "sr", "cr-deep", "sr-l761"])
def test_near_cap_overlay_writes_2000_patterns_in_two_files(
    pattern_set: str, tmp_path: Path
) -> None:
    """docs/PLAN.md D-TL-75 #3 near-cap overlay: 2,000 patterns (the cap), 1,000 per file,
    each under 64 KiB."""
    gen = benchlib.load_generator()
    repo = _bare_checkout(tmp_path)
    levels = _UNIT_DEEP_LEVELS if _DIR_FD else 0
    info = gen.write_near_cap(repo, pattern_set, untracked_py=200, deep_levels=levels)
    files = [repo / ".gitignore", repo / ".git" / "info" / "exclude"]
    counts = [len(f.read_text(encoding="utf-8").splitlines()) for f in files]
    assert counts == [1_000, 1_000]
    assert all(f.stat().st_size < 64 * 1024 for f in files)
    assert info["patterns"] == 2_000
    assert info["untracked_py"] == 200 + ((levels + 1) * 3 if levels else 0)
    if levels:
        assert info["deep_depth"] == levels + 2  # near_cap/deep/ + the folders
        assert 4096 < info["deep_max_path"] <= 5_200  # past PATH_MAX, about 5k characters
    assert info["ignored_py"] == []


def test_near_cap_bench_keeps_the_deep_tree_at_depth_62() -> None:
    gen = benchlib.load_generator()
    assert gen.DEEP_LEVELS == 60  # + near_cap/deep/: depth 62, inside the 64 walk depth cap
    assert gen.DEEP_LEVELS * (gen.DEEP_NAME_LEN + 1) > 12_000  # paths of about 12k characters


def test_near_cap_sr_l761_is_1999_lines_then_negate_all(tmp_path: Path) -> None:
    """D-TL-76 L-76-1: 1,999 x `[q]N` and `!*` last (tried first, matches every path)."""
    gen = benchlib.load_generator()
    repo = _bare_checkout(tmp_path)
    info = gen.write_near_cap(repo, "sr-l761", untracked_py=100, deep_levels=0)
    exclude = (repo / ".git" / "info" / "exclude").read_text(encoding="utf-8").splitlines()
    ignore = (repo / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert exclude == [f"[q]{i}" for i in range(1_000)]
    assert ignore == [f"[q]{i}" for i in range(1_000, 1_999)] + ["!*"]
    assert info["patterns"] == 2_000


def test_near_cap_python_overlay_is_the_stock_template(tmp_path: Path) -> None:
    gen = benchlib.load_generator()
    repo = _bare_checkout(tmp_path)
    info = gen.write_near_cap(repo, "python", walk_target=18 * 200 + 1)
    stock = gen.PYTHON_GITIGNORE.read_text(encoding="utf-8")
    assert hashlib.sha256(stock.split("\n\n", 1)[1].encode()).hexdigest() == (
        "8fe7404f26a2e8f0e52705c80563152d8a5b9ef15663053c4e408aa027f1545f"
    )  # github/gitignore Python.gitignore, unmodified below the provenance header
    assert (repo / ".gitignore").read_text(encoding="utf-8") == stock
    assert (repo / ".git" / "info" / "exclude").read_bytes() == b""
    assert info["patterns"] == 97
    assert info["untracked_py"] == 600
    assert len(info["ignored_py"]) == 4  # packages 0 and 100
    # Listed walk entries (names the walk lists, not inside __pycache__/ or build/):
    # .gitignore, keep.py, near_cap, s0, pkg0-pkg3, then per package its folder, 3 .py, 13 .txt and
    # __pycache__, and build + local_settings.py in packages 0 and 100.
    listed = [p for p in _listed(repo) if "__pycache__/" not in p and "/build/" not in p]
    assert len(listed) == 1 + 1 + 1 + 1 + 4 + 200 * 18 + 2 * 2


def test_near_cap_clear_removes_the_overlay_even_past_path_max(tmp_path: Path) -> None:
    gen = benchlib.load_generator()
    repo = _bare_checkout(tmp_path)
    levels = _UNIT_DEEP_LEVELS if _DIR_FD else 0
    info = gen.write_near_cap(repo, "cr-deep", untracked_py=100, deep_levels=levels)
    if levels:
        assert info["deep_max_path"] > 4096  # past PATH_MAX: needs the fd-based rmtree
    gen.clear_near_cap(repo)
    assert _listed(repo) == ["keep.py"]
    assert not (repo / ".git" / "info" / "exclude").exists()


def test_near_cap_cli_rejects_an_unknown_set(tmp_path: Path) -> None:
    proc = subprocess.run(  # noqa: S603 - argv list, no shell
        [
            sys.executable,
            str(GEN),
            "--profile",
            "b10k",
            "--seed",
            "1",
            "--out",
            str(tmp_path),
            "--near-cap",
            "nope",
        ],
        check=False,
        capture_output=True,
    )
    assert proc.returncode == 2
    assert b"invalid choice" in proc.stderr


@pytest.mark.parametrize("k", [90, 100, 150])
def test_near_cap_mid_size_overlay_is_k_patterns_split_in_two(k: int, tmp_path: Path) -> None:
    """D-TL-74/75: the mid-size sets near the per-path allowance, k/2 + k/2 lines."""
    gen = benchlib.load_generator()
    repo = _bare_checkout(tmp_path)
    info = gen.write_near_cap(repo, f"cr-k{k}", untracked_py=100, deep_levels=0)
    files = [repo / ".git" / "info" / "exclude", repo / ".gitignore"]
    lines = [f.read_text(encoding="utf-8").splitlines() for f in files]
    assert [len(x) for x in lines] == [k // 2, k // 2]
    assert lines[0][0] == "[x]*0*q" and lines[1][-1] == f"[x]*{k - 1}*q"
    assert info["patterns"] == k
