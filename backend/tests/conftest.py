"""Shared immutable evidence for the offline machine learning tests."""

import pytest


@pytest.fixture(scope="session")
def learning_blocks():
    from app.learning.data import dataset

    return dataset()


@pytest.fixture(scope="session")
def optimisation_blocks():
    from decimal import Context, localcontext

    from app.learning.data import _block
    from app.optimisation.schedule import tape

    with localcontext(Context(prec=80)):
        return tuple(_block(8 + i, tape(i)) for i in range(8))
