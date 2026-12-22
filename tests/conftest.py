import os
import shutil

import pytest
from helpers import build_template, load_evaluation


def pytest_configure():
    """Git hooks export GIT_DIR and friends, which would point test repos at the real one.

    Done before anything runs, because shared fixtures start before any per-test one.
    """
    for name in [n for n in os.environ if n.startswith("GIT_")]:
        del os.environ[name]
    os.environ["GIT_CONFIG_GLOBAL"] = os.environ["GIT_CONFIG_SYSTEM"] = os.devnull


@pytest.fixture(scope="session")
def template(tmp_path_factory):
    return build_template(tmp_path_factory.mktemp("evaluation"))


@pytest.fixture
def ev(template, tmp_path):
    shutil.copytree(template, tmp_path, dirs_exist_ok=True)
    return load_evaluation(tmp_path)
