import os
import shutil

import pytest
from helpers import build_template, load_evaluation


@pytest.fixture(autouse=True)
def clean_git_env(monkeypatch):
    """Git hooks export GIT_DIR and friends, which would point test repos at the real one."""
    for name in [n for n in os.environ if n.startswith("GIT_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)


@pytest.fixture(scope="session")
def template(tmp_path_factory):
    return build_template(tmp_path_factory.mktemp("evaluation"))


@pytest.fixture
def ev(template, tmp_path):
    shutil.copytree(template, tmp_path, dirs_exist_ok=True)
    return load_evaluation(tmp_path)
