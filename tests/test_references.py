#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Lufox Digital GmbH
"""Run the commands and check the examples of the reference documents.

- update-from-last-release.md: the two commands that show whether TYPO3 still
  used the service container of the old release, against a copied cache layout.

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


if __name__ == "__main__":
    unittest.main()
