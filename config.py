import os
import secrets
import tempfile
from sqlalchemy.engine import make_url
from urllib.parse import quote_plus
from dotenv import load_dotenv

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))
IS_VERCEL = os.environ.get("VERCEL") == "1"
RUNTIME_DIR = (
    os.path.join(tempfile.gettempdir(), "hpcl") if IS_VERCEL else BASE_DIR
)


def build_database_uri(is_vercel: bool | None = None) -> str:
    """Build a SQLAlchemy URI from environment variables."""
    on_vercel = IS_VERCEL if is_vercel is None else is_vercel
    explicit_uri = os.environ.get("DATABASE_URL")
    if explicit_uri:
        url = make_url(explicit_uri)
        if url.drivername in {"postgres", "postgresql"}:
            query = dict(url.query)
            if on_vercel and query.get("sslmode") in {
                None,
                "disable",
                "allow",
                "prefer",
            }:
                query["sslmode"] = "require"
            url = url.set(
                drivername="postgresql+psycopg",
                query=query,
            )
        return url.render_as_string(hide_password=False)

    db_user = os.environ.get("DB_USER", "root")
    db_password = quote_plus(os.environ.get("DB_PASSWORD", ""))
    db_host = os.environ.get("DB_HOST", "localhost")
    db_port = os.environ.get("DB_PORT", "3306")
    db_name = os.environ.get("DB_NAME", "student_scholarship_db")

    auth = f"{db_user}:{db_password}" if db_password else db_user
    return f"mysql+pymysql://{auth}@{db_host}:{db_port}/{db_name}?charset=utf8mb4"


def build_engine_options(
    database_uri: str, is_vercel: bool | None = None
) -> dict:
    """Configure SQLAlchemy pooling for local and serverless deployments."""
    on_vercel = IS_VERCEL if is_vercel is None else is_vercel
    options = {
        "pool_pre_ping": True,
        "pool_recycle": 280,
    }
    if on_vercel:
        options.update(pool_size=1, max_overflow=0)

    url = make_url(database_uri)
    if (
        url.drivername == "postgresql+psycopg"
        and url.port == 6543
        and url.host
        and url.host.endswith(".pooler.supabase.com")
    ):
        options["connect_args"] = {"prepare_threshold": None}

    return options


DATABASE_URI = build_database_uri()


class Config:
    """Application configuration for Student Scholarship Management System."""

    SECRET_KEY = os.environ.get("SECRET_KEY")
    SQLALCHEMY_DATABASE_URI = DATABASE_URI
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = build_engine_options(DATABASE_URI)

    UPLOAD_FOLDER = os.path.join(RUNTIME_DIR, "uploads")
    PHOTO_UPLOAD_FOLDER = os.path.join(UPLOAD_FOLDER, "photos")
    DOCUMENT_UPLOAD_FOLDER = os.path.join(UPLOAD_FOLDER, "documents")
    REPORTS_FOLDER = (
        os.path.join(RUNTIME_DIR, "reports")
        if IS_VERCEL
        else os.path.join(BASE_DIR, "instance", "reports")
    )
    MAX_CONTENT_LENGTH = 10 * 1024 * 1024  # 10 MB max upload

    ALLOWED_DOCUMENT_EXTENSIONS = {"pdf", "png", "jpg", "jpeg"}
    ALLOWED_PHOTO_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = IS_VERCEL

    DEFAULT_ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME")
    DEFAULT_ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD")


class TestConfig(Config):
    """Configuration used by automated tests."""

    TESTING = True
    SECRET_KEY = secrets.token_urlsafe(32)
    DEFAULT_ADMIN_USERNAME = "admin"
    DEFAULT_ADMIN_PASSWORD = secrets.token_urlsafe(24)
    SQLALCHEMY_DATABASE_URI = os.environ.get("TEST_DATABASE_URL", "sqlite:///:memory:")
    SQLALCHEMY_ENGINE_OPTIONS = {}
    WTF_CSRF_ENABLED = False
