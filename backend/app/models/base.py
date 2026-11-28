from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Single ORM metadata shared by all models and Alembic."""
