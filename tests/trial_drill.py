"""Run this file explicitly in each checkout with isolated acceptance settings."""

import subprocess
import sys

import acceptance

isolated_database = acceptance.isolated_database
isolated_stack = acceptance.isolated_stack


def test_restore(isolated_stack):
    subprocess.run(
        [sys.executable, "-m", "pytest", "tests/test_trial_restore.py", "-q", "-s", "--tb=short"],
        check=True,
    )
