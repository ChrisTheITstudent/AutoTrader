"""Shared immutable evidence for the offline machine learning tests."""

import pytest


@pytest.fixture(scope="session")
def learning_blocks():
    from app.learning.data import dataset

    return dataset()
