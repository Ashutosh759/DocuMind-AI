from sqlalchemy.orm import Session, sessionmaker

from app.db.bootstrap import ensure_default_workspace
from app.db.database import create_database_engine, create_session_factory
from app.db.models import Workspace


def provision_default_workspace(
    session_factory: sessionmaker[Session],
) -> Workspace:
    with session_factory.begin() as session:
        workspace = ensure_default_workspace(session)
    return workspace


def main() -> None:
    engine = create_database_engine()
    try:
        workspace = provision_default_workspace(create_session_factory(engine))
        print(f"Default workspace ready: {workspace.id}")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
