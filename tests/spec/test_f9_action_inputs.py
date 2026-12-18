"""AC-F9.1 to F9.5, F9.7, F9.8 and F9.11 through the Action entrypoint (CON-41 S2).

The Action's inputs and outputs are the user contract, so every case drives
``conventiondrift.action.main`` over a real-git fixture with the runner environment
emulated by ``unit.action_support`` and the GitHub API served by the stateful
``FakeGitHub``. The CLI's own flags are not the subject here.

AC-F9.7's ``config`` override is covered here: ``action.yml`` declares the ``config``
input, the Action branch of ``pipeline.runner._inputs`` sets ``Inputs.config`` from
``INPUT_CONFIG``, and ``_Run._config_path`` resolves it through ``checked_config_path``,
so ``test_ac_f9_7_action_config_input_selects_file`` below proves a chosen file changes the
run while an empty input keeps the root ``.conventiondrift.yml``. AC-F9.6 stays in
``test_ac_f9_config.py`` and is not duplicated.
"""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pytest

from conventiondrift import action
from conventiondrift_testkit.fake_gh import FakeGitHub
from conventiondrift_testkit.report_sites import decode_sites
from fixtures import builders as fx
from fixtures.gitrepo import GitRepo
from spec import output_support as out
from unit import action_support


def _run(
    workdir: Path,
    repo: Path,
    pr: Any,
    inputs: dict[str, str],
    *,
    fake: FakeGitHub | None = None,
) -> tuple[int, str, dict[str, Any], str, dict[str, str], dict[str, bytes], FakeGitHub]:
    """One Action run; returns exit, summary, report, stdout, outputs, artifacts, fake."""
    fake = fake or FakeGitHub(head_sha=pr.head, pr_number=pr.number)
    stdout = io.BytesIO()
    env = action_support.runner_env(
        workdir,
        repo,
        inputs=inputs,
        payload=pr.event_payload(repo_full_name="octo/demo"),
    )
    code = action.main(env=env, components=fake.components(env=env, stdout=stdout))
    artifacts = action_support.artifacts(env)
    report = json.loads(artifacts["report.json"]) if "report.json" in artifacts else {}
    return (
        code,
        action_support.summary(env),
        report,
        stdout.getvalue().decode("utf-8"),
        action_support.outputs(env),
        artifacts,
        fake,
    )


def _repo(
    tmp_path: Path,
    name: str,
    *,
    base: dict[str, str],
    head: dict[str, str] | None = None,
) -> tuple[Path, Any]:
    """A two-commit PR over ``base``; the default PR head is docs-only."""
    repo = GitRepo.init(tmp_path / name)
    repo.commit_files("base", base, date=fx.days_before(fx.T, 200))
    repo.start_pr_branch("feature", "main")
    repo.commit_files("PR head", head or {"docs/pr.md": "PR docs\n"}, date=fx.T)
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=fx.days_before(fx.T, 2))
    pr = repo.pull_request(number=1, base_branch="main", head_branch="feature")
    return repo.path, pr


def _http(package: str, count: int) -> str:
    return f"import {package}\n" + "".join(
        f"{package}.get('http://example.test/{index}')\n" for index in range(count)
    )


def _prints(count: int) -> str:
    return "import logging\n" + "".join(f"print('line {index}')\n" for index in range(count))


def _unittest(count: int) -> str:
    return "import unittest\n" + "".join(
        f"class Case{index}(unittest.TestCase):\n    def test_ok(self):\n        pass\n"
        for index in range(count)
    )


def _head_rules(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Rules analysed at the head; a removed rule has ``head: null``."""
    return {key: rule for key, rule in out.rules(report).items() if rule.get("head") is not None}


# --- AC-F9.1 ---------------------------------------------------------------------------------


def test_ac_f9_1_default_and_bogus_fail_on(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """AC-F9.1: no fail-on behaves as none; a bogus value is a usage error naming all three."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path / "fixture")
    assert fixture.pr is not None

    runs = []
    for name, inputs in (
        ("absent", {"comment": "true", "sarif": "false"}),
        ("empty", {"comment": "true", "sarif": "false", "fail-on": ""}),
        ("explicit", {"comment": "true", "sarif": "false", "fail-on": "none"}),
    ):
        fake = out.fake_for(fixture)
        fake.expect_write("POST", "/comments")
        code, summary, report, stdout, _outputs, _artifacts, _fake = _run(
            tmp_path / name, fixture.repo.path, fixture.pr, inputs, fake=fake
        )
        warnings = [item for item in out.commands(stdout) if item[0] == "warning"]
        runs.append((code, summary, fake.comment_bodies(), warnings, report))

    for code, summary, bodies, warnings, _report in runs:
        assert code == 0, summary
        assert len(bodies) == 1
        assert len(warnings) == 1
    assert runs[0][2] == runs[1][2] == runs[2][2], (
        "absent and empty fail-on must behave exactly as an explicit none"
    )

    fake = out.fake_for(fixture)
    capsys.readouterr()
    code, summary, _report, stdout, outputs, artifacts, fake = _run(
        tmp_path / "bogus",
        fixture.repo.path,
        fixture.pr,
        {"fail-on": "bogus", "comment": "true", "sarif": "false"},
        fake=fake,
    )
    captured = capsys.readouterr()

    assert code == 2, summary
    assert stdout == ""
    assert captured.out == ""
    error_lines = [line for line in captured.err.splitlines() if line.strip()]
    assert error_lines, captured.err
    assert all(line.startswith("conventiondrift: error:") for line in error_lines), captured.err
    for value in ("none", "new-stale", "any-stale"):
        assert value in captured.err, captured.err
    assert fake.requests == [], "an invalid input must be rejected before any GitHub call"
    assert fake.comments == []
    assert artifacts == {}
    assert outputs == {}


# --- AC-F9.2 ---------------------------------------------------------------------------------


def test_ac_f9_2_paths_input(tmp_path: Path) -> None:
    """AC-F9.2: paths names only that instruction file, but checks the whole repository."""
    repo, pr = _repo(
        tmp_path,
        "paths",
        base={
            "AGENTS.md": "- Use requests for HTTP calls.\n",
            "docs/RULES.md": "- Use logging, not print.\n",
            "src/app.py": _prints(10),
        },
    )

    code, summary, report, _stdout, _outputs, _artifacts, _fake = _run(
        tmp_path / "named",
        repo,
        pr,
        {"comment": "false", "sarif": "false", "paths": "docs/RULES.md"},
    )
    assert code == 0, summary
    head = _head_rules(report)
    assert set(head) == {"docs/RULES.md:1"}, "only the named file is analysed at the head"
    rule = head["docs/RULES.md:1"]
    assert rule["head"]["verdict"] == "Stale"
    sites = decode_sites(rule["head"]["sites"])
    assert len(sites) == 10
    assert {row[1] for row in sites} == {"src/app.py"}, "code outside docs/ is checked"
    # The wiring, not just the helper: AGENTS.md still exists at the head, but the
    # narrowed scope means the head policy stopped analysing it.
    assert out.rules(report)["AGENTS.md:1"]["case"] == "excluded"
    assert "## Excluded" in summary
    assert "## Removed" not in summary

    code, summary, report, _stdout, _outputs, _artifacts, _fake = _run(
        tmp_path / "auto",
        repo,
        pr,
        {"comment": "false", "sarif": "false"},
    )
    assert code == 0, summary
    head = _head_rules(report)
    assert set(head) == {"AGENTS.md:1"}, "without paths, AC-F1.1 auto-detection applies"
    assert "docs/RULES.md:1" not in out.rules(report)
    assert head["AGENTS.md:1"]["head"]["verdict"] == "Insufficient data"


# --- AC-F9.3 ---------------------------------------------------------------------------------


def _exclude_repo(tmp_path: Path) -> tuple[Path, Any]:
    repo, pr = _repo(
        tmp_path,
        "exclude",
        base={
            "AGENTS.md": "- Use requests for HTTP calls.\n",
            ".conventiondrift.yml": 'version: 1\nexclude: ["gen/"]\n',
            "src/app.py": _http("requests", 5),
            "legacy/old.py": _http("httpx", 5),
            "vendor/lib.py": _http("httpx", 5),
            "gen/old.py": _http("httpx", 5),
            "node_modules/pkg/mod.py": _http("httpx", 5),
        },
    )
    # A real file inside .git makes the always-excluded assertion non-vacuous; git
    # will not track it, so it is written directly rather than through the fixture.
    (repo / ".git" / "ignored.py").write_text("print('ignored')\n", encoding="utf-8")
    return repo, pr


def test_ac_f9_3_exclude_input(tmp_path: Path) -> None:
    """AC-F9.3: the input replaces the defaults, config excludes are added on top."""
    repo, pr = _exclude_repo(tmp_path)

    code, summary, report, _stdout, _outputs, _artifacts, _fake = _run(
        tmp_path / "defaults",
        repo,
        pr,
        {"comment": "false", "sarif": "false"},
    )
    assert code == 0, summary
    sites = {row[1] for row in decode_sites(out.rules(report)["AGENTS.md:1"]["head"]["sites"])}
    assert sites == {"src/app.py", "legacy/old.py"}
    assert {"vendor/lib.py", "gen/old.py", "node_modules/pkg/mod.py"}.isdisjoint(sites)

    code, summary, report, _stdout, _outputs, _artifacts, _fake = _run(
        tmp_path / "replaced",
        repo,
        pr,
        {"comment": "false", "sarif": "false", "exclude": "legacy/**"},
    )
    assert code == 0, summary
    sites = {row[1] for row in decode_sites(out.rules(report)["AGENTS.md:1"]["head"]["sites"])}
    assert "legacy/old.py" not in sites, "the exclude input drops legacy/"
    assert "vendor/lib.py" in sites, "the input replaces the default excludes"
    assert "gen/old.py" not in sites, "a config exclude is added to the input"
    assert "node_modules/pkg/mod.py" not in sites


def test_ac_f9_3_git_and_node_modules_always_excluded(tmp_path: Path) -> None:
    """AC-F9.3/SC-2.43: .git/ and node_modules/ stay excluded whatever exclude says."""
    repo, pr = _exclude_repo(tmp_path)
    for name in (".git/ignored.py", "node_modules/pkg/mod.py"):
        code, summary, _report, _stdout, _outputs, _artifacts, _fake = _run(
            tmp_path / name.replace("/", "_"),
            repo,
            pr,
            {"comment": "false", "sarif": "false", "exclude": "legacy/**", "paths": name},
        )
        assert code == 0, summary
        assert f"`{name}` is always excluded" in summary, summary


def test_ac_f9_3_moved_rule_under_excluded_directory_is_excluded(tmp_path: Path) -> None:
    """AC-F9.3: a rule moved into an excluded head directory is excluded, never fixed."""
    # 5 logging calls follow the logging rule (Holds); 6 urllib calls contradict the
    # requests rule (Stale). Both need enough sites to clear the min-sites threshold,
    # otherwise they read Insufficient data and the excluded assertions prove nothing.
    logging_calls = "".join(f"logger.info('line {index}')\n" for index in range(5))
    urllib_calls = "".join(
        f"urllib.request.urlopen('http://example.test/{index}')\n" for index in range(6)
    )
    repo = GitRepo.init(tmp_path / "moved")
    repo.commit_files(
        "base",
        {
            "AGENTS.md": "- Use logging, not print.\n- Use requests for HTTP calls.\n",
            "src/app.py": (
                "import logging\nimport urllib.request\n\n"
                f"logger = logging.getLogger(__name__)\n{logging_calls}{urllib_calls}"
            ),
        },
        date=fx.days_before(fx.T, 200),
    )
    repo.start_pr_branch("feature", "main")
    repo.move("AGENTS.md", "legacy/AGENTS.md")
    repo.write(".conventiondrift.yml", 'version: 1\nexclude: ["legacy/**"]\n')
    repo.commit("PR head", date=fx.T)
    repo.advance_base("main", {"docs/base.md": "base moved on\n"}, date=fx.days_before(fx.T, 2))
    pr = repo.pull_request(number=1, base_branch="main", head_branch="feature")

    fake = FakeGitHub(head_sha=pr.head, pr_number=pr.number)
    fake.expect_write("POST", "/comments")
    code, summary, report, _stdout, _outputs, _artifacts, fake = _run(
        tmp_path / "run",
        repo.path,
        pr,
        {"comment": "true", "sarif": "false"},
        fake=fake,
    )

    assert code == 0, summary
    rules = out.rules(report)
    base_holds = rules["AGENTS.md:1"]
    assert base_holds["base"]["verdict"] == "Holds", "5 logging calls follow the logging rule"
    assert base_holds["base"]["overall"]["following"] == 5
    assert base_holds["case"] == "excluded", "the moved Holds rule is not removed"
    base_stale = rules["AGENTS.md:2"]
    assert base_stale["base"]["verdict"] == "Stale", "6 urllib calls contradict the requests rule"
    assert base_stale["base"]["overall"]["contradicting"] == 6
    assert base_stale["case"] == "excluded", "the moved Stale rule is not fixed"
    assert "## Excluded" in summary
    assert "## Removed" not in summary
    assert " — fixed" not in summary
    assert "now holds" not in summary
    assert fake.comments == [], "an excluded rule must not post a false 'the rule now holds'"


# --- AC-F9.4 ---------------------------------------------------------------------------------


def test_ac_f9_4_comment_false(tmp_path: Path) -> None:
    """AC-F9.4: comment false suppresses the comment only; annotation and summary remain."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    assert fixture.pr is not None
    fake = out.fake_for(fixture)

    code, summary, _report, stdout, _outputs, _artifacts, _fake = _run(
        tmp_path / "run",
        fixture.repo.path,
        fixture.pr,
        {"comment": "false", "sarif": "false"},
        fake=fake,
    )

    assert code == 0, summary
    assert fake.comments == []
    fake.assert_no_writes()
    warnings = [item for item in out.commands(stdout) if item[0] == "warning"]
    assert len(warnings) == 1
    assert "AGENTS.md" in summary and "Stale" in summary


# --- AC-F9.5 ---------------------------------------------------------------------------------


@pytest.mark.parametrize("sarif", ["true", "false"])
def test_ac_f9_5_sarif_toggle(sarif: str, tmp_path: Path) -> None:
    """AC-F9.5: false writes and uploads nothing; true (the default) writes at sarif-path."""
    fixture = fx.f5_1_requests_to_httpx(tmp_path)
    assert fixture.pr is not None
    fake = out.fake_for(fixture)
    if sarif == "true":
        fake.expect_write("POST", "/code-scanning/sarifs")

    code, summary, _report, _stdout, outputs, artifacts, _fake = _run(
        tmp_path / sarif,
        fixture.repo.path,
        fixture.pr,
        {"comment": "false", "sarif": sarif},
        fake=fake,
    )

    assert code == 0, summary
    if sarif == "false":
        assert outputs["sarif-path"] == ""
        assert "results.sarif" not in artifacts
        assert fake.sarifs == []
    else:
        assert len(fake.sarifs) == 1
        assert "results.sarif" in artifacts
        path = Path(outputs["sarif-path"])
        assert path.is_file()
        assert path.read_bytes() == artifacts["results.sarif"]


# --- AC-F9.7 ---------------------------------------------------------------------------------


def test_ac_f9_7_config_default_override_missing(tmp_path: Path) -> None:
    """AC-F9.7: the root config is applied and a missing default file means defaults.

    The ``config`` override half is covered separately by
    ``test_ac_f9_7_action_config_input_selects_file``.
    """
    custom = fx.f4_10_custom_config(tmp_path / "custom")
    assert custom.pr is not None
    code, summary, report, _stdout, _outputs, _artifacts, _fake = _run(
        tmp_path / "custom-run",
        custom.repo.path,
        custom.pr,
        {"comment": "false", "sarif": "false"},
    )
    assert code == 0, summary
    rule = out.rules(report)["AGENTS.md:1"]
    assert rule["head"]["verdict"] == "Stale", "the root .conventiondrift.yml threshold applies"
    assert rule["head"]["overall"]["relevant"] == custom.facts["overall"][1]

    default = fx.f4_7_four_vs_five_sites(tmp_path / "default", sites=4)
    assert default.pr is not None
    code, summary, report, _stdout, _outputs, _artifacts, _fake = _run(
        tmp_path / "default-run",
        default.repo.path,
        default.pr,
        {"comment": "false", "sarif": "false"},
    )
    assert code == 0, summary
    assert out.rules(report)["AGENTS.md:1"]["head"]["verdict"] == "Insufficient data"
    assert report["policy"]["notes"] == []
    assert "error" not in summary.lower()


def test_ac_f9_7_action_config_input_selects_file(tmp_path: Path) -> None:
    """AC-F9.7: the Action config input chooses the file; empty keeps the root default."""
    repo, pr = _repo(
        tmp_path,
        "config-input",
        base={
            "AGENTS.md": "- Use logging, not print.\n",
            ".conventiondrift.yml": 'version: 1\nexclude: ["gen/"]\n',
            "ci/cd.yml": 'version: 1\nexclude: ["legacy/"]\n',
            "src/app.py": _prints(5),
            "gen/old.py": _prints(5),
            "legacy/old.py": _prints(5),
        },
    )

    def analysed(inputs: dict[str, str], name: str) -> set[str]:
        code, summary, report, _stdout, _outputs, _artifacts, _fake = _run(
            tmp_path / name,
            repo,
            pr,
            {"comment": "false", "sarif": "false", **inputs},
        )
        assert code == 0, summary
        return {row[1] for row in decode_sites(out.rules(report)["AGENTS.md:1"]["head"]["sites"])}

    chosen = analysed({"config": "ci/cd.yml"}, "chosen")
    assert "legacy/old.py" not in chosen, "the config input file's exclude applies"
    assert "gen/old.py" in chosen, "the root default config was not read"

    default = analysed({"config": ""}, "empty")
    assert "gen/old.py" not in default, "an empty config keeps the root default"
    assert "legacy/old.py" in default, "the named config file was not read"


# --- AC-F9.8 ---------------------------------------------------------------------------------


def test_ac_f9_8_step_outputs(tmp_path: Path) -> None:
    """AC-F9.8: one new Stale plus two pre-existing give 3/1 and both artifact paths."""
    repo, pr = _repo(
        tmp_path,
        "outputs",
        base={
            "AGENTS.md": (
                "- Use logging, not print.\n"
                "- Use requests for HTTP calls.\n"
                "- Use pytest, not unittest.\n"
            ),
            "src/log.py": _prints(10),
            "src/http.py": _http("requests", 5),
            "tests/test_app.py": _unittest(10),
        },
        head={"src/http.py": _http("httpx", 5)},
    )
    fake = FakeGitHub(head_sha=pr.head, pr_number=pr.number)
    fake.expect_write("POST", "/code-scanning/sarifs")

    code, summary, report, _stdout, outputs, artifacts, _fake = _run(
        tmp_path / "run",
        repo,
        pr,
        {"comment": "false"},
        fake=fake,
    )

    assert code == 0, summary
    assert report["counts"]["stale"] == 3
    assert report["counts"]["new_stale"] == 1
    assert outputs["stale-count"] == "3"
    assert outputs["new-stale-count"] == "1"
    report_path = Path(outputs["report-path"])
    sarif_path = Path(outputs["sarif-path"])
    assert report_path.is_file()
    assert sarif_path.is_file()
    assert report_path.read_bytes() == artifacts["report.json"]
    assert sarif_path.read_bytes() == artifacts["results.sarif"]


# --- AC-F9.11 --------------------------------------------------------------------------------


@pytest.mark.parametrize("fail_on", [None, "none", "new-stale", "any-stale"])
def test_ac_f9_11_invalid_config_all_modes(fail_on: str | None, tmp_path: Path) -> None:
    """AC-F9.11: an unknown key and a 150 threshold never crash or fail a mode."""
    repo, pr = _repo(
        tmp_path,
        "invalid",
        base={
            "AGENTS.md": "- Use requests for HTTP calls.\n",
            ".conventiondrift.yml": (
                "version: 1\nunknown-key: 1\nthresholds:\n  stale: { overall: 150 }\n"
            ),
            "src/app.py": _http("requests", 10),
        },
    )
    inputs = {"comment": "false", "sarif": "false"}
    if fail_on is not None:
        inputs["fail-on"] = fail_on

    code, summary, report, _stdout, _outputs, _artifacts, _fake = _run(
        tmp_path / (fail_on or "default"),
        repo,
        pr,
        inputs,
    )

    assert code == 0, summary
    assert out.rules(report)["AGENTS.md:1"]["head"]["verdict"] == "Holds"
    notes = report["policy"]["notes"]
    assert 'Unknown config key "unknown-key" was ignored' in notes
    assert any(
        "thresholds.stale.overall" in note and "the default 20 is used" in note for note in notes
    )
    # AC-F9.11's summary contract: both invalid settings are named. Presence only,
    # because the summary prints each note once per side.
    assert 'Unknown config key "unknown-key" was ignored' in summary
    assert "thresholds.stale.overall" in summary and "the default 20 is used" in summary
    assert "Internal error" not in summary
