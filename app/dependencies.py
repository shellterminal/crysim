from fastapi import Depends, Request
from sqlalchemy.orm import Session


def get_db_session(request: Request) -> Session:
    session = request.app.state.session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


DbSession = Depends(get_db_session)
