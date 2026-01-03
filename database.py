import os

from sqlmodel import Session, create_engine

# Database Setup
# Use POSTGRES_URL from Vercel/Neon, fallback to local sqlite for development
DATABASE_URL = os.environ.get("POSTGRES_URL", "sqlite:///./blog.db")
# Fix for Vercel/Neon using 'postgres://' instead of 'postgresql://'
if DATABASE_URL and DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

engine = create_engine(DATABASE_URL, echo=False)


def get_session():
    with Session(engine) as session:
        yield session
