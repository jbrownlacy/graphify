#!/usr/bin/env python
"""Quick test runner for Slice 2.13 tests."""
from __future__ import annotations

import subprocess
import sys

def main():
    cmd = [
        "uv", "run", "--frozen",
        "pytest",
        "tests/test_cross_scope_affected.py",
        "-v", "--tb=short"
    ]
    result = subprocess.run(cmd, cwd="D:\\Repos\\graphify")
    sys.exit(result.returncode)

if __name__ == "__main__":
    main()
