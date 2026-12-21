"""Keep temporary document versions and broker messages local to each test."""

from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from local_data import isolated_broker


@pytest.fixture
def tmp_path():
    with TemporaryDirectory(prefix="knowhub-test-") as directory:
        yield Path(directory)


@pytest.fixture
def clean_queue(sessions):
    with isolated_broker():
        yield
