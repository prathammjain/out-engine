import zipfile
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

import out_engine.lab.models  # noqa: F401
import out_engine.warehouse.models  # noqa: F401
from out_engine.db import Base, create_db_engine

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def db_session(tmp_path: Path):
    engine = create_db_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


@pytest.fixture
def fixture_archive(tmp_path: Path) -> Path:
    """A zip shaped like a Cricsheet download, built from the fixture match files."""
    archive = tmp_path / "archive.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        for f in sorted((FIXTURES / "cricsheet").glob("*.json")):
            zf.write(f, f.name)
        zf.writestr("README.txt", "fixture")
    return archive


@pytest.fixture(scope="session")
def catalog():
    from out_engine.catalog import Catalog
    from out_engine.settings import get_settings

    path = get_settings().bundle_path
    if not path.exists():
        pytest.skip("profile bundle not built; run `uv run out-engine data build-bundle`")
    return Catalog.from_path(path)


@pytest.fixture(scope="session")
def engine(catalog):
    from out_engine.sim import Engine

    return Engine(catalog)
