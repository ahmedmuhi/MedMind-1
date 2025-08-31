from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
import os

# Allow overriding the DB URL via env for tests or deployment
SQLALCHEMY_DATABASE_URL = os.environ.get("MEDMIND_DB_URL", "sqlite:///./medmind_history.db")

# For SQLite, check_same_thread must be False when using it with FastAPI
engine = create_engine(
    SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False}
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
