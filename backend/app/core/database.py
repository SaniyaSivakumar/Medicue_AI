from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from sqlalchemy import event
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker

from app.core.config import settings
from app.models.base import Base


_SUPPORTED_SSLMODES = frozenset(
    {"disable", "allow", "prefer", "require", "verify-ca", "verify-full"}
)


def normalize_database_url(url: str) -> str:
    """Ensure PostgreSQL URLs use asyncpg and translate libpq sslmode for asyncpg."""
    cleaned = (url or "").strip()
    if cleaned.startswith("postgres://"):
        cleaned = "postgresql+asyncpg://" + cleaned[len("postgres://") :]
    elif cleaned.startswith("postgresql://"):
        cleaned = "postgresql+asyncpg://" + cleaned[len("postgresql://") :]

    if cleaned.startswith("postgresql+asyncpg://") and "?" in cleaned:
        parsed = urlparse(cleaned)
        params = parse_qsl(parsed.query, keep_blank_values=True)
        has_ssl = any(k.lower() == "ssl" for k, _ in params)
        new_params: list[tuple[str, str]] = []
        for k, v in params:
            if k.lower() == "sslmode":
                mode = v.strip().lower()
                if mode not in _SUPPORTED_SSLMODES:
                    raise ValueError(
                        f"Unsupported sslmode value '{v}'. Expected one of: "
                        "disable, allow, prefer, require, verify-ca, verify-full."
                    )
                if not has_ssl:
                    new_params.append(("ssl", mode))
                    has_ssl = True
            else:
                new_params.append((k, v))
        cleaned = urlunparse(parsed._replace(query=urlencode(new_params)))
    return cleaned


def is_sqlite_url(url: str) -> bool:
    """Return True when the database URL targets SQLite."""
    return (url or "").strip().lower().startswith("sqlite")


DATABASE_URL = normalize_database_url(settings.DATABASE_URL)

engine = create_async_engine(
    DATABASE_URL,
    echo=settings.BACKEND_ENV == "development",
    pool_pre_ping=True,
)


def _set_sqlite_pragma(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


if engine.dialect.name == "sqlite":
    event.listen(engine.sync_engine, "connect", _set_sqlite_pragma)


AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_db() -> AsyncSession:
    async with AsyncSessionLocal() as session:
        yield session
