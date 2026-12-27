from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from textwrap import dedent

import pytest

import init_evidence

TESTS = Path(__file__).parent


@pytest.mark.parametrize("variable", ["XDG_STATE_HOME", "FACTORY_HOME_OVERRIDE"])
def test_the_benchmark_environment_drops_every_redirect_the_suite_clears(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    monkeypatch.setenv(variable, "/real/location")

    environment = init_evidence.isolated_environment(tmp_path / "home")

    assert variable not in environment
    assert environment["HOME"] == str(tmp_path / "home")


def _run_pytest(
    directory: Path, source: str, **environment: str
) -> subprocess.CompletedProcess[str]:
    shutil.copyfile(TESTS / "conftest.py", directory / "conftest.py")
    (directory / "test_probe.py").write_text(dedent(source))
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-vv", "--showlocals"],
        cwd=directory,
        env={
            **os.environ,
            "PYTHONPATH": str(TESTS.resolve()),
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            **environment,
        },
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


@pytest.mark.integration
def test_fixture_commits_ignore_inherited_git_configuration(tmp_path: Path) -> None:
    config = tmp_path / "inherited.gitconfig"
    config.write_text("[commit]\n\tgpgSign = true\n[gpg]\n\tprogram = missing-test-signer\n")
    result = _run_pytest(
        tmp_path,
        """
        import subprocess

        def test_commit(tmp_path):
            git = ["git", "-C", str(tmp_path), "-c", "user.name=Fixture",
                   "-c", "user.email=fixture@example.invalid"]
            subprocess.run([*git, "init", "-q"], check=True)
            subprocess.run([*git, "commit", "-qm", "fixture", "--allow-empty"], check=True)
            subject = subprocess.check_output([*git, "log", "-1", "--format=%s"], text=True)
            assert subject.strip() == "fixture"
        """,
        GIT_CONFIG_GLOBAL=str(config),
        GIT_CONFIG_COUNT="1",
        GIT_CONFIG_KEY_0="commit.gpgSign",
        GIT_CONFIG_VALUE_0="true",
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "1 passed" in result.stdout


@pytest.mark.integration
def test_failed_subprocess_reports_omit_inherited_credentials(tmp_path: Path) -> None:
    marker = "synthetic-credential-for-isolation-test"
    result = _run_pytest(
        tmp_path,
        """
        import os
        import subprocess
        import sys

        def test_child_failure():
            subprocess.run(
                [sys.executable, "-c",
                 "import os; print(os.getenv('FAKE_CREDENTIAL', 'child did not receive marker'));"
                 "raise SystemExit(23)"],
                check=True,
                env=dict(os.environ),
            )
        """,
        FAKE_CREDENTIAL=marker,
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert "1 failed" in result.stdout
    assert "CalledProcessError" in result.stdout
    assert "returned non-zero exit status 23" in result.stdout
    assert "child did not receive marker\n" in result.stdout
    assert marker not in result.stdout + result.stderr
