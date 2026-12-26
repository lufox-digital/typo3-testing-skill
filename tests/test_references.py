#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Lufox Digital GmbH
"""Run the commands and check the examples of the reference documents.

- update-from-last-release.md: the two commands that show whether TYPO3 still
  used the service container of the old release, against a copied cache layout;
- mutation-testing.md: the merge queue section names a base for both events and
  leaves no event with two mutation runs or none.

Standard library only; run with ``python3 tests/test_references.py``.
"""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

REFERENCES = (
    Path(__file__).resolve().parent.parent / "skills" / "typo3-testing" / "references"
)


def section(name: str, heading: str) -> str:
    """Return the text of one `##` or `###` section, code fences included."""
    text = (REFERENCES / name).read_text(encoding="utf-8")
    level = heading.split(" ", 1)[0]
    body = text.split(f"\n{heading}\n", 1)[1]
    return re.split(rf"\n#{{2,{len(level)}}} ", body, maxsplit=1)[0]


def fences(text: str, language: str) -> list[str]:
    return re.findall(rf"```{language}\n(.*?)```", text, re.DOTALL)


def applies(condition: str, event: str) -> bool:
    """Decide an `if:` of comparisons of github.event_name with one operator."""
    any_of = " || " in condition
    results = []
    for term in re.split(r" \|\| | && ", condition):
        name, operator, value = term.split(" ")
        if name != "github.event_name" or operator not in ("==", "!="):
            raise AssertionError(f"unexpected term: {term}")
        results.append((event == value.strip("'")) == (operator == "=="))
    return any(results) if any_of else all(results)


class ContainerControlTest(unittest.TestCase):
    OLD = "DependencyInjectionContainer_1c5b7a2f9d3e4680.php"

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.cache = self.root / "typo3temp/var/cache/code/di"
        self.cache.mkdir(parents=True)
        self.record, self.compare = fences(
            section(
                "update-from-last-release.md",
                "## Prove That the Old Container Was in Use",
            ),
            "bash",
        )

    def shell(self, script: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", "-c", script],
            cwd=self.root,
            env={**os.environ, "TMPDIR": str(self.root)},
            capture_output=True,
            text=True,
            check=False,
        )

    def assert_invalid(self) -> None:
        result = self.shell(self.compare)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("was in use", result.stdout)

    def test_the_kept_container_is_confirmed(self) -> None:
        (self.cache / self.OLD).write_text("<?php // 0.1.5", encoding="utf-8")
        self.shell(self.record)
        result = self.shell(self.compare)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("the old container was in use", result.stdout)

    def test_a_second_container_is_reported(self) -> None:
        (self.cache / self.OLD).write_text("<?php // 0.1.5", encoding="utf-8")
        self.shell(self.record)
        (self.cache / self.OLD.replace("1c5b", "9e0d")).write_text(
            "<?php // 0.2.0", encoding="utf-8"
        )
        self.assert_invalid()

    def test_an_empty_cache_is_no_proof(self) -> None:
        self.shell(self.record)
        self.assert_invalid()


class MergeQueueExampleTest(unittest.TestCase):
    EVENTS = ("pull_request", "merge_group", "push", "schedule", "workflow_dispatch")

    def test_each_event_starts_exactly_one_mutation_run(self) -> None:
        (example,) = fences(
            section("mutation-testing.md", "### In a Merge Queue"), "yaml"
        )
        conditions = re.findall(r"^\s+if: (.+)$", example, re.MULTILINE)
        self.assertEqual(len(conditions), 2, conditions)
        for event in self.EVENTS:
            is_diff = event in ("pull_request", "merge_group")
            self.assertEqual(
                [applies(condition, event) for condition in conditions],
                [is_diff, not is_diff],
                event,
            )

    def test_the_base_comes_from_the_queue_before_the_target_branch(self) -> None:
        text = section("mutation-testing.md", "### In a Merge Queue")
        self.assertIn(
            "DIFF_BASE: ${{ github.event.merge_group.base_sha"
            " || format('origin/{0}', github.base_ref) }}",
            text,
        )
        self.assertIn('--git-diff-base="$DIFF_BASE"', text)


if __name__ == "__main__":
    unittest.main()
