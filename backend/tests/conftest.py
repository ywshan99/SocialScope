import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db import Base, make_engine, session
from app.main import app


@pytest.fixture
def client(tmp_path):
    engine = make_engine(tmp_path / "test.db")
    Base.metadata.create_all(engine)

    def temporary_session():
        with Session(engine) as db:
            yield db

    original_engine = app.state.engine
    app.state.engine = engine
    app.dependency_overrides[session] = temporary_session
    try:
        with TestClient(app) as c:
            yield c
    finally:
        app.dependency_overrides.clear()
        app.state.engine = original_engine
        engine.dispose()




