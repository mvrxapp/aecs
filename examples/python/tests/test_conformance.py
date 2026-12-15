import os
import re
import shutil
import subprocess
import sys
import unittest

import support


class ConformanceRunner(unittest.TestCase):
    """Runs the repository's language-neutral runner against driver.py."""

    def test_runner_passes_with_every_fixture_claimed(self):
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is not installed")
        driver = os.path.join(support.PACKAGE_ROOT, "driver.py")
        result = subprocess.run(
            [node, "conformance/run.mjs", "--", sys.executable, driver],
            cwd=support.REPO_ROOT, capture_output=True, text=True, timeout=300,
        )
        summary = re.search(r"(\d+) passed, (\d+) failed, (\d+) not claimed", result.stdout)
        self.assertIsNotNone(summary, result.stdout + result.stderr)
        passed, failed, unclaimed = map(int, summary.groups())
        self.assertGreater(passed, 0)
        self.assertEqual(failed, 0, result.stdout)
        self.assertEqual(unclaimed, 0, result.stdout)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("[FAIL]", result.stdout)


if __name__ == "__main__":
    unittest.main()
