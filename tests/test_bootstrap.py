import subprocess
import sys


def test_module_starts_and_exits(tmp_path):
    result = subprocess.run(
        [sys.executable, "-m", "jarvis"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )

    assert result.stdout == "JARVIS bootstrap ready.\n"
    assert result.stderr == ""
    assert not list(tmp_path.iterdir())
