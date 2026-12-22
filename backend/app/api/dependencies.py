from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.db.database import session_scope


def get_session(request: Request) -> Iterator[Session]:
    factory = request.app.state.session_factory
    with session_scope(factory) as session:
        yield session


DatabaseSession = Annotated[Session, Depends(get_session)]
