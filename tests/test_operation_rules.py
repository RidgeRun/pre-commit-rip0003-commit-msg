"""Exercise RIP 3 operations through real Git hooks and repositories."""

from test_hook_integration import VALID_BREAKING_MESSAGE, HookTestCase


class OperationRuleTests(HookTestCase):
    def test_develop_accepts_either_format_without_source_refs(self):
        for source in (
            "feature/add-decoder",
            "hotfix/decoder-crash",
            "release/1.4.1",
            "unclassified-topic",
        ):
            for title in (
                "fix: Prevent decoder crash",
                "feat: Add decoder",
                "Release 1.4.1",
            ):
                with self.subTest(source=source, title=title):
                    repo = self.merge_candidate(source, "develop")
                    sha = self.run_cmd(
                        ["git", "rev-parse", source], cwd=repo
                    ).stdout.strip()
                    self.run_cmd(["git", "branch", "-D", source], cwd=repo)
                    self.assert_passes(self.git_merge(repo, sha, title + "\n"))

    def test_develop_accepts_ambiguous_source_refs(self):
        repo = self.merge_candidate("feature/add-decoder", "develop")
        self.run_cmd(
            ["git", "branch", "release/1.4.1", "feature/add-decoder"], cwd=repo
        )
        self.assert_passes(
            self.git_merge(repo, "feature/add-decoder", "fix: Prevent decoder crash\n")
        )

    def test_pre_push_accepts_history_after_source_branch_advances(self):
        repo = self.make_pre_push_repo()
        self.run_cmd(["git", "checkout", "-b", "develop"], cwd=repo)
        before = self.run_cmd(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()
        self.create_branch_commit(repo, branch="topic", start_point="develop")
        self.run_cmd(["git", "checkout", "develop"], cwd=repo)
        self.assert_passes(self.git_merge(repo, "topic", "Release 1.4.1\n"))
        after = self.run_cmd(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()
        self.run_cmd(["git", "checkout", "topic"], cwd=repo)
        self.stage_change(repo)
        self.assert_passes(self.git_commit(repo, "Continue development\n"))
        self.assert_passes(
            self.run_pre_push(
                repo,
                remote_branch="refs/heads/develop",
                local_branch="refs/heads/develop",
                from_ref=before,
                to_ref=after,
            )
        )

    def test_regular_hotfix_commits_are_unprefixed_for_any_files(self):
        for paths in (
            ("decoder.c",),
            ("VERSION", "CHANGELOG.md"),
            ("decoder.c", "VERSION"),
            ("config/version.txt", "docs/CHANGELOG.md"),
        ):
            with self.subTest(paths=paths):
                repo = self.hotfix_repo()
                for path in paths:
                    self.stage_change(repo, path=path)
                self.assert_fails_with(
                    self.git_commit(repo, "fix: Prevent decoder crash\n"), "must not"
                )
                self.assert_passes(self.git_commit(repo, "Prevent decoder crash\n"))

    def test_regular_hotfix_rejects_breaking_footer(self):
        repo = self.hotfix_repo()
        self.stage_change(repo)
        self.assert_fails_with(
            self.git_commit(repo, VALID_BREAKING_MESSAGE.removeprefix("fix: ")),
            "must not contain",
        )

    def test_release_branch_regular_commit_uses_plain_title(self):
        repo = self.make_consumer_repo()
        self.run_cmd(["git", "checkout", "-b", "release/1.4.1"], cwd=repo)
        self.stage_change(repo, path="VERSION", content="1.4.1\n")
        self.stage_change(repo, path="CHANGELOG.md", content="Release notes\n")
        self.assert_fails_with(
            self.git_commit(repo, "fix: Prepare release 1.4.1\n"), "must not"
        )
        self.assert_passes(self.git_commit(repo, "Prepare release 1.4.1\n"))

    def test_stable_merges_require_exact_release_title(self):
        for source, target in (
            ("release/1.4.1", "main"),
            ("release/1.4.1", "master"),
            ("hotfix/decoder-crash", "main"),
            ("hotfix/decoder-crash", "master"),
        ):
            with self.subTest(source=source, target=target):
                repo = self.merge_candidate(source, target)
                for title in (
                    "fix: Release 1.4.1",
                    "feat: Release 1.4.1",
                    "Merge release 1.4.1",
                    "Release skills 1.4.1",
                    "Release v1.4.1",
                    "Release 1.4",
                    "Release 01.4.1",
                ):
                    self.assert_fails_with(
                        self.git_merge(repo, source, title + "\n"), "Release <version>"
                    )
                    self.run_cmd(["git", "merge", "--abort"], cwd=repo)
                self.assert_passes(self.git_merge(repo, source, "Release 1.4.1\n"))

    def test_develop_merges_reject_invalid_titles(self):
        for source in ("feature/add-decoder", "hotfix/decoder-crash"):
            with self.subTest(source=source):
                repo = self.merge_candidate(source, "develop")
                for title in (
                    "Prevent decoder crash",
                    "Release 1.4",
                    "Release v1.4.1",
                    "Release 01.4.1",
                    "Release skills 1.4.1",
                    "Merge decoder fix",
                    "fixup! Correct decoder",
                    "squash! Correct decoder",
                    "amend! Correct decoder",
                    "Revert decoder fix",
                    "fix(decoder): Prevent crash",
                    "chore: Update decoder",
                ):
                    self.assert_fails_with(
                        self.git_merge(repo, source, title + "\n"),
                        "Conventional Commit",
                    )
                    self.run_cmd(["git", "merge", "--abort"], cwd=repo)
                self.assert_passes(
                    self.git_merge(repo, source, "fix: Prevent decoder crash\n")
                )

    def test_breaking_hotfix_merge_into_develop(self):
        for marker in ("fix:", "fix!:"):
            with self.subTest(marker=marker):
                repo = self.merge_candidate("hotfix/decoder-crash", "develop")
                self.assert_passes(
                    self.git_merge(
                        repo,
                        "hotfix/decoder-crash",
                        VALID_BREAKING_MESSAGE.replace("fix:", marker),
                    )
                )

    def test_breaking_marker_requires_footer(self):
        repo = self.merge_candidate("hotfix/decoder-crash", "develop")
        self.assert_fails_with(
            self.git_merge(repo, "hotfix/decoder-crash", "fix!: Rename decoder API\n"),
            "footer",
        )

    def test_release_merges_reject_breaking_footers(self):
        for target in ("main", "master", "develop"):
            for footer in ("BREAKING CHANGE", "BREAKING-CHANGE"):
                with self.subTest(target=target, footer=footer):
                    repo = self.merge_candidate("release/2.0.0", target)
                    self.assert_fails_with(
                        self.git_merge(
                            repo,
                            "release/2.0.0",
                            f"Release 2.0.0\n\n{footer}: Use the new decoder API.\n",
                        ),
                        "must not contain",
                    )

    def test_release_merge_keeps_body_format_checks(self):
        repo = self.merge_candidate("release/1.4.1", "develop")
        self.assert_fails_with(
            self.git_merge(
                repo, "release/1.4.1", "Release 1.4.1\n\n" + "A" * 73 + "\n"
            ),
            "Line exceeds max length",
        )

    def test_initial_commit_on_main_or_master(self):
        for target in ("main", "master"):
            with self.subTest(target=target):
                repo = self.make_configured_consumer_repo(
                    hook_ids=("rip0003-commit-msg",),
                    install_hook_types=("commit-msg",),
                    seed_message=None,
                )
                if target == "master":
                    self.run_cmd(
                        ["git", "symbolic-ref", "HEAD", "refs/heads/master"], cwd=repo
                    )
                self.assert_fails_with(
                    self.git_commit(repo, "feat: Initialize project\n"),
                    "Initialize project",
                )
                self.assert_passes(self.git_commit(repo, "Initialize project\n"))

    def test_initial_develop_push_needs_no_extra_commit(self):
        repo = self.make_pre_push_repo()
        self.run_cmd(["git", "checkout", "-b", "develop"], cwd=repo)
        remote = repo / "remote.git"
        self.run_cmd(["git", "init", "--bare", str(remote)], cwd=repo)
        self.run_cmd(["git", "remote", "add", "origin", str(remote)], cwd=repo)
        self.assert_passes(
            self.run_cmd(
                ["git", "push", "--set-upstream", "origin", "develop"],
                cwd=repo,
                check=False,
            )
        )

    def test_regular_hotfix_history_uses_intended_branch(self):
        repo = self.make_pre_push_repo()
        self.create_branch_commit(
            repo, branch="hotfix/decoder-crash", start_point="main"
        )
        sha = self.run_cmd(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()
        self.stage_change(repo, path="VERSION")
        self.assert_passes(
            self.run_cmd(
                [
                    "gitlint",
                    "--config",
                    str(self.hook_repo_root / ".gitlint"),
                    "--extra-path",
                    str(self.hook_repo_root / "gitlint"),
                    "--ignore-stdin",
                    "--commit",
                    sha,
                ],
                cwd=repo,
                check=False,
            )
        )

    def hotfix_repo(self):
        repo = self.make_consumer_repo()
        self.run_cmd(["git", "checkout", "-b", "hotfix/decoder-crash"], cwd=repo)
        return repo

    def merge_candidate(self, source, target, *, message="Implement change\n"):
        # Install the hook after constructing history so each case tests the
        # merge independently of the source commit's message convention.
        repo = self.make_configured_consumer_repo(
            hook_ids=("rip0003-commit-msg", "rip0003-mainline-pre-push"),
            install_hook_types=(),
            seed_message="Initialize project",
        )
        if target != "main":
            self.run_cmd(["git", "checkout", "-b", target], cwd=repo)
        self.create_branch_commit(
            repo, branch=source, start_point=target, message=message
        )
        self.run_cmd(["git", "checkout", target], cwd=repo)
        self.run_cmd(["pre-commit", "install", "--hook-type", "commit-msg"], cwd=repo)
        return repo

    def test_pre_push_uses_target_even_from_feature_checkout(self):
        repo = self.make_pre_push_repo()
        before = self.run_cmd(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()
        self.create_branch_commit(repo, branch="release/1.4.1", start_point="main")
        self.run_cmd(["git", "checkout", "main"], cwd=repo)
        self.assert_passes(self.git_merge(repo, "release/1.4.1", "Release 1.4.1\n"))
        after = self.run_cmd(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()
        self.run_cmd(["git", "checkout", "-b", "feature/unrelated"], cwd=repo)
        self.assert_passes(
            self.run_pre_push(
                repo,
                remote_branch="refs/heads/main",
                local_branch="refs/heads/main",
                from_ref=before,
                to_ref=after,
            )
        )

    def test_pre_push_rejects_typed_release_from_feature_checkout(self):
        repo = self.make_pre_push_repo()
        before = self.run_cmd(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()
        self.create_branch_commit(repo, branch="release/1.4.1", start_point="main")
        self.run_cmd(["git", "checkout", "main"], cwd=repo)
        self.assert_passes(
            self.git_merge(repo, "release/1.4.1", "fix: Release changes\n")
        )
        after = self.run_cmd(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()
        self.run_cmd(["git", "checkout", "-b", "feature/unrelated"], cwd=repo)
        result = self.run_pre_push(
            repo,
            remote_branch="refs/heads/main",
            local_branch="refs/heads/main",
            from_ref=before,
            to_ref=after,
        )
        self.assert_fails_with(result, "Release <version>")

    def test_pre_push_accepts_history_after_source_branches_deleted(self):
        repo = self.make_pre_push_repo()
        self.run_cmd(["git", "checkout", "-b", "develop"], cwd=repo)
        before = self.run_cmd(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()
        for source, title in [
            ("feature/add-decoder", "feat: Add decoder support"),
            ("release/1.4.1", "Release 1.4.1"),
            ("hotfix/decoder-crash", "fix: Prevent decoder crash"),
        ]:
            self.create_branch_commit(repo, branch=source, start_point="develop")
            self.run_cmd(["git", "checkout", "develop"], cwd=repo)
            self.assert_passes(self.git_merge(repo, source, title + "\n"))
            self.run_cmd(["git", "branch", "-d", source], cwd=repo)
        after = self.run_cmd(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()
        self.run_cmd(["git", "checkout", "main"], cwd=repo)
        self.assert_passes(
            self.run_pre_push(
                repo,
                remote_branch="refs/heads/develop",
                local_branch="refs/heads/develop",
                from_ref=before,
                to_ref=after,
            )
        )

    def test_direct_mainline_commits_are_not_misclassified_as_merges(self):
        for branch in ("main", "master", "develop"):
            with self.subTest(branch=branch):
                result = self.commit_on_mainline_branch(branch, "fix: Prevent crash\n")
                self.assert_fails_with(result, "Direct commits")

    def test_pre_push_works_from_detached_head(self):
        repo = self.make_pre_push_repo()
        before = self.run_cmd(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()
        self.create_branch_commit(repo, branch="release/1.4.1", start_point="main")
        self.run_cmd(["git", "checkout", "main"], cwd=repo)
        self.assert_passes(self.git_merge(repo, "release/1.4.1", "Release 1.4.1\n"))
        after = self.run_cmd(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()
        self.run_cmd(["git", "checkout", "--detach", before], cwd=repo)
        self.assert_passes(
            self.run_pre_push(
                repo,
                remote_branch="refs/heads/main",
                local_branch="refs/heads/main",
                from_ref=before,
                to_ref=after,
            )
        )
