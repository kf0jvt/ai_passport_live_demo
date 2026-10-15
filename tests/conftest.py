"""Shared fixtures: every test works on its own freshly built seed, never data/erphero.db."""
import pytest

from erphero import seed
from erphero.config import settings
from erphero.db import connect


@pytest.fixture
def seeded_db(tmp_path):
    """Build a pristine seed in tmp_path and point the app's settings at it for the test."""
    originals = (settings.seed_db_path, settings.db_path)
    seed_path, db_path = tmp_path / "seed.db", tmp_path / "erphero.db"
    # Settings is a frozen dataclass; bypass that for the duration of the test only.
    object.__setattr__(settings, "seed_db_path", seed_path)
    object.__setattr__(settings, "db_path", db_path)
    try:
        seed.build_seed()
        seed.reset_demo_data()
        yield db_path
    finally:
        object.__setattr__(settings, "seed_db_path", originals[0])
        object.__setattr__(settings, "db_path", originals[1])


@pytest.fixture
def conn(seeded_db):
    connection = connect()
    yield connection
    connection.close()
