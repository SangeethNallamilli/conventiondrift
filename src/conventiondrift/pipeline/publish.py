"""S5: C12 lookup, then render, then the sinks (T-028; C12 ruling 1)."""

from __future__ import annotations

import sys
from collections.abc import Mapping
from dataclasses import dataclass

from conventiondrift.components import Components, GitHubClient, PublishOutcome, Sinks
from conventiondrift.model import Outputs, SinkStatus
from conventiondrift.pipeline.assemble import Assembled
from conventiondrift.pipeline.wiring import default_components
from conventiondrift.render.default import DefaultRenderer
from conventiondrift.render.jsonreport import write_report_json
from conventiondrift.sinks import (
    ANNOTATIONS_INCOMPLETE,
    OUTPUTS_INCOMPLETE,
    SUMMARY_INCOMPLETE,
)

__all__ = ["Published", "publish"]


@dataclass(frozen=True, slots=True, kw_only=True)
class Published:
    """What S5 did, for the run's notes and exit status."""

    outcome: PublishOutcome
    note: str | None
    rendered_comment: str | None


def publish(
    assembled: Assembled,
    *,
    env: Mapping[str, str],
    repo: str,
    pr_number: int,
    run_head_sha: str,
    sarif_commit_sha: str,
    sarif_ref: str,
    components: Components | None = None,
    client: GitHubClient | None = None,
    sinks: Sinks | None = None,
    previous_comment_file: str | None = None,
) -> Published:
    """Look up our comment, render, then write through the sinks.

    The lookup is a separate step before any render (C12 ruling 1), so the renderer knows
    whether it updates or creates; it is never folded into the publish call.

    Only a compare run has a PR comment to write: head-only and scan modes produce the summary,
    the artifacts and the outputs, and emit no comment and no annotations (AC-F4.11, AC-E.8).
    """
    seam = components or default_components(assembled.context)
    policy = assembled.result.policy
    # The Action inputs can turn the comment and the SARIF upload off (I-5, I-6). A run must
    # never create or update a comment the caller opted out of, and never upload a SARIF body.
    # AC-N3.6 / AC-E.6 / AC-E.24: a read-only run writes nothing to GitHub at all — no
    # comment lookup, no comment and no SARIF upload — while the artifacts, the outputs,
    # the summary and the annotations are still produced below.
    read_only = assembled.context.read_only_reason is not None
    posts_comment = assembled.result.mode == "compare" and policy.comment and not read_only
    uploads_sarif = assembled.result.mode == "compare" and policy.sarif and not read_only
    # Annotations are the workflow warnings for findings, not part of the comment: they follow
    # the mode, so opting out of the comment does not silence them (AC-F5.2, AC-F5.3).
    posts_annotations = assembled.result.mode == "compare"
    # CLI mode: read the previous comment file (if provided); fall back to GitHub lookup.
    github = client if client is not None else _client(seam, env)
    if previous_comment_file is not None:
        # CLI mode: file was validated in _publish; read it here.
        previous = True  # we have a previous comment to comment-out
        _note = None
    else:
        lookup = github.lookup(repo=repo, pr_number=pr_number) if posts_comment else (False, None)
        previous, _note = lookup
    sink = sinks if sinks is not None else (seam.sinks or _sinks(seam, env, github))
    streams_json = bool(getattr(sink, "streams_json", False))
    artifact_stream = getattr(sink, "artifact_stream", None)
    reporter = getattr(sink, "report", None)
    # The eager JSON string can be skipped only when every ``.json`` consumer is streamed:
    # the artifact (``artifact_stream``) and, when the sink has one, ``report`` (which
    # needs ``streams_json``). A sink with only one of the two keeps the eager path, so it
    # can never publish an empty ``report.json`` (CON-87 review B3).
    stream_json = (
        seam.renderer is None and callable(artifact_stream) and (reporter is None or streams_json)
    )
    renderer = seam.renderer or DefaultRenderer(assembled.context, include_json=not stream_json)
    rendered = renderer.render(assembled.result, previous_comment=previous)
    outcome: PublishOutcome = "skipped"
    note: str | None = None
    if posts_comment or uploads_sarif:
        outcome, note = sink.publish(
            repo=repo,
            pr_number=pr_number,
            run_head_sha=run_head_sha,
            comment=rendered.comment if posts_comment else None,
            sarif=rendered.sarif if uploads_sarif else None,
            sarif_commit_sha=sarif_commit_sha,
            sarif_ref=sarif_ref,
        )
    # The two artifacts and the four GITHUB_OUTPUT values (I-9, AC-N3.13). An unwritten artifact
    # reports "" into its output rather than omitting the output, so a run always sets all four.
    if stream_json and callable(artifact_stream):
        report = artifact_stream(
            name="report.json",
            write=lambda write: write_report_json(assembled.result, write),
        )
    else:
        report = sink.artifact(name="report.json", data=rendered.json.encode("utf-8"))
    sarif_file = (
        sink.artifact(name="results.sarif", data=rendered.sarif.encode("utf-8"))
        if rendered.sarif is not None
        else None
    )
    outputs = Outputs(
        stale_count=assembled.result.counts.stale,
        new_stale_count=assembled.result.counts.new_stale,
        report_path=str(report) if report is not None else "",
        sarif_path=str(sarif_file) if sarif_file is not None else "",
    )
    # CON-102: a configured destination that refuses a write must not fail silently. The
    # summary may already hold a truncated section from the refused append, so the warning
    # goes to stderr and no exit status changes. "unavailable" (nothing configured, the
    # normal CLI and opt-out case) stays quiet.
    _warn_if_refused(sink.outputs(outputs), OUTPUTS_INCOMPLETE)
    _warn_if_refused(sink.summary_section(rendered.summary), SUMMARY_INCOMPLETE)
    if posts_annotations:
        _warn_if_refused(sink.annotations(rendered.annotations), ANNOTATIONS_INCOMPLETE)
    # CLI sinks implement ``report(rendered)``: write the chosen format to
    # stdout and (when ``--output`` is given) to the output file.  Other
    # sinks (ActionSinks) do not implement ``report`` — the duck-typing
    # guard keeps this branch a no-op for action entries.
    if reporter is not None:
        if stream_json:
            reporter(
                rendered,
                json_writer=lambda write: write_report_json(assembled.result, write),
            )
        else:
            reporter(rendered)
    return Published(outcome=outcome, note=note, rendered_comment=rendered.comment)


def _warn_if_refused(status: SinkStatus, message: str) -> None:
    """Write ``message`` to stderr once when a configured sink refused its write (CON-102)."""
    if status == "refused":
        sys.stderr.write(message + "\n")


def _client(components: Components, env: Mapping[str, str]) -> GitHubClient:
    from conventiondrift.github import client_from_env

    if components.github_client is not None:
        return components.github_client(
            components.github_base_url or env.get("GITHUB_API_URL", ""),
            env.get("GITHUB_TOKEN", ""),
        )
    # ``None`` here means "no override": client_from_env then honours GITHUB_API_URL. Passing
    # "" instead would read as an override and install the skipping client, silently disabling
    # the comment lookup, the PR comment and the SARIF write on the normal Action path.
    return client_from_env(env, base_url_override=components.github_base_url)


def _sinks(components: Components, env: Mapping[str, str], client: GitHubClient) -> Sinks:
    from conventiondrift.sinks import ActionSinks

    return ActionSinks(env, client)
