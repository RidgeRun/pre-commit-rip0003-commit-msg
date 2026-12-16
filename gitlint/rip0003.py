# Copyright (C) 2026 RidgeRun, LLC (http://www.ridgerun.com)
# All Rights Reserved.
#
# The contents of this software are proprietary and confidential to
# RidgeRun, LLC. No part of this program may be photocopied,
# reproduced or translated into another programming language without
# prior written consent of RidgeRun, LLC. The user is free to modify
# the source code after obtaining a software license from RidgeRun.
# All source code changes must be provided back to RidgeRun without
# any encumbrance.
"""Custom gitlint rules that enforce RIP-0003 commit message conventions."""

from __future__ import annotations

import os
import re
import subprocess
from functools import cache
from pathlib import Path
from typing import Protocol

from gitlint.rules import CommitRule, RuleViolation

MAINLINE_BRANCHES = {"main", "develop", "master"}
CONVENTIONAL_TITLE = re.compile(r"^(feat|fix)(!)?: (.+)$")
TYPE_PREFIX = re.compile(r"^[A-Za-z][A-Za-z0-9-]*(?:\([^)]*\))?!?:")
RELEASE_TITLE = re.compile(
    r"Release (?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
)
BREAKING_FOOTER = re.compile(r"^BREAKING(?: CHANGE|-CHANGE)")


class _CommitMessage(Protocol):
    title: str | None
    full: str | None


class _Commit(Protocol):
    sha: str | None
    message: _CommitMessage
    context: object


def _git(repository: str, *args: str, optional: bool = False) -> str:
    result = subprocess.run(
        ["git", "-C", repository, *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        if optional and result.returncode in (1, 128):
            return ""
        raise ValueError(f"Cannot determine commit context: {result.stderr.strip()}")
    return result.stdout


def _normalize_branch(branch: str) -> str:
    if branch.startswith("refs/heads/"):
        return branch.removeprefix("refs/heads/")
    if branch.startswith("refs/remotes/"):
        return branch.removeprefix("refs/remotes/").partition("/")[2]
    return branch


@cache
def _operation(repository: str, sha: str | None, message: str) -> tuple[str, str]:
    """Return the operation or a diagnostic; cache only within this lint run."""
    try:
        branch = _normalize_branch(os.environ.get("RIP0003_BRANCH", ""))
        if not branch:
            branch = _git(
                repository, "symbolic-ref", "--quiet", "--short", "HEAD", optional=True
            ).strip()
        if not branch:
            raise ValueError(
                "Detached HEAD: set RIP0003_BRANCH to the intended target branch"
            )

        if sha:
            parents = _git(repository, "show", "-s", "--format=%P", sha).split()
        else:
            parents = _git(
                repository, "rev-parse", "--verify", "HEAD", optional=True
            ).split()
            merge_path = Path(
                _git(repository, "rev-parse", "--git-path", "MERGE_HEAD").strip()
            )
            if not merge_path.is_absolute():
                merge_path = Path(repository) / merge_path
            if merge_path.exists():
                parents += merge_path.read_text().split()

        title = message.splitlines()[0] if message else ""
        if len(parents) > 1:
            if branch in {"main", "master"}:
                return "release", ""
            if branch == "develop":
                if len(parents) != 2:
                    raise ValueError(
                        "Develop integrations require a single merge source"
                    )
                # Source branch names are not retained in Git commits. Validate
                # either permitted title format without relying on mutable refs.
                return (
                    "release" if RELEASE_TITLE.fullmatch(title) else "conventional"
                ), ""
            return "plain", ""

        if branch in MAINLINE_BRANCHES:
            # The initial stable commit is also in develop's first-parent history.
            if not parents:
                if title == "Initialize project" and (
                    sha or branch in {"main", "master"}
                ):
                    return "plain", ""
                raise ValueError("Initial stable commit must use 'Initialize project'")
            raise ValueError(
                "Direct commits to mainline branches are forbidden after initialization"
            )

        return "plain", ""
    except (OSError, ValueError) as error:
        return "invalid", str(error)


def _context(commit: _Commit) -> tuple[str, str]:
    repository = str(getattr(commit.context, "repository_path", None) or Path.cwd())
    return _operation(repository, commit.sha, commit.message.full or "")


class OperationContextRule(CommitRule):
    """Reject missing or ambiguous operation context instead of guessing."""

    id = "UC04"
    name = "rip0003-operation-context"

    def validate(self, commit: _Commit) -> list[RuleViolation] | None:
        operation, error = _context(commit)
        if operation == "invalid":
            return [RuleViolation(self.id, error, line_nr=1)]
        return None


class RegularTitleRule(CommitRule):
    """Validate regular titles and versioned release merge titles."""

    id = "UC00"
    name = "rip0003-regular-title"

    def validate(self, commit: _Commit) -> list[RuleViolation] | None:
        operation, _ = _context(commit)
        if operation not in {"plain", "release"}:
            return None
        title = commit.message.title or ""
        if operation == "release":
            if not RELEASE_TITLE.fullmatch(title):
                return [
                    RuleViolation(
                        self.id,
                        "Release merges must use 'Release <version>' without a type prefix",
                        line_nr=1,
                    )
                ]
        elif TYPE_PREFIX.match(title):
            return [
                RuleViolation(
                    self.id,
                    "Regular commits must not start with 'feat: ' or 'fix: ' or another type prefix",
                    line_nr=1,
                )
            ]
        elif not title[:1].isupper():
            return [
                RuleViolation(
                    self.id, "Title must start with a capital letter", line_nr=1
                )
            ]
        return None


class RegularBodyNoBreakingChange(CommitRule):
    """Reject Conventional Commit footers on regular and release messages."""

    id = "UC01"
    name = "rip0003-regular-body-no-breaking-change"

    def validate(self, commit: _Commit) -> list[RuleViolation] | None:
        if _context(commit)[0] not in {"plain", "release"}:
            return None
        for line_nr, line in enumerate((commit.message.full or "").splitlines(), 1):
            if BREAKING_FOOTER.match(line):
                return [
                    RuleViolation(
                        self.id,
                        "Regular commits must not contain 'BREAKING CHANGE: ...'",
                        line_nr=line_nr,
                    )
                ]
        return None


class MergeTitleRule(CommitRule):
    """Validate Conventional Commit titles for develop merges."""

    id = "UC02"
    name = "rip0003-merge-title"

    def validate(self, commit: _Commit) -> list[RuleViolation] | None:
        if _context(commit)[0] != "conventional":
            return None
        match = CONVENTIONAL_TITLE.fullmatch(commit.message.title or "")
        if not match:
            return [
                RuleViolation(
                    self.id,
                    "Develop merges must use a Conventional Commit ('feat: ' or "
                    "'fix: ', optional !, no scope) or 'Release <version>'",
                    line_nr=1,
                )
            ]
        if not match[3][:1].isupper():
            return [
                RuleViolation(
                    self.id,
                    "Title text after the type must start with a capital letter",
                    line_nr=1,
                )
            ]
        return None


class MergeBreakingChangeFooter(CommitRule):
    """Validate breaking-change metadata where release tooling consumes it."""

    id = "UC03"
    name = "rip0003-merge-breaking-change-footer"

    def validate(self, commit: _Commit) -> list[RuleViolation] | None:
        if _context(commit)[0] != "conventional":
            return None
        lines = (commit.message.full or "").splitlines()
        footers = [
            (i, line) for i, line in enumerate(lines, 1) if BREAKING_FOOTER.match(line)
        ]
        title = CONVENTIONAL_TITLE.fullmatch(commit.message.title or "")
        if not footers:
            if title and title[2]:
                return [
                    RuleViolation(
                        self.id,
                        "A ! marker requires a BREAKING CHANGE footer describing migration",
                        line_nr=1,
                    )
                ]
            return None
        if len(footers) > 1:
            return [
                RuleViolation(
                    self.id,
                    "Only one 'BREAKING CHANGE: ...' footer line is allowed",
                    line_nr=footers[1][0],
                )
            ]
        line_nr, footer = footers[0]
        if (
            not footer.startswith("BREAKING CHANGE: ")
            or not footer.removeprefix("BREAKING CHANGE: ").strip()
        ):
            return [
                RuleViolation(
                    self.id,
                    "Use exactly 'BREAKING CHANGE: <description>' (colon, space and description required)",
                    line_nr=line_nr,
                )
            ]
        last_nonempty = max(i for i, line in enumerate(lines, 1) if line.strip())
        if line_nr != last_nonempty:
            return [
                RuleViolation(
                    self.id,
                    "'BREAKING CHANGE: ...' must be the last non-empty line",
                    line_nr=line_nr,
                )
            ]
        if line_nr > 1 and lines[line_nr - 2].strip():
            return [
                RuleViolation(
                    self.id,
                    "'BREAKING CHANGE: ...' must be preceded by a blank line",
                    line_nr=line_nr,
                )
            ]
        return None
