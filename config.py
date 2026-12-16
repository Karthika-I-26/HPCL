import os
import tempfile
from urllib.parse import quote_plus
from dotenv import load_dotenv

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))
IS_VERCEL = os.environ.get("VERCEL") == "1"
RUNTIME_DIR = (
    os.path.join(tempfile.gettempdir(), "hpcl") if IS_VERCEL else BASE_DIR
)


def build_mysql_uri() -> str:
    """Build the SQLAlchemy MySQL connection URI from environment variables."""
    explicit_uri = os.environ.get("DATABASE_URL")
    if explicit_uri:
        return explicit_uri

    db_user = os.environ.get("DB_USER", "root")
    db_password = quote_plus(os.environ.get("DB_PASSWORD", ""))
    db_host = os.environ.get("DB_HOST", "localhost")
    db_port = os.environ.get("DB_PORT", "3306")
    db_name = os.environ.get("DB_NAME", "student_scholarship_db")

    auth = f"{db_user}:{db_password}" if db_password else db_user
    return f"mysql+pymysql://{auth}@{db_host}:{db_port}/{db_name}?charset=utf8mb4"


class Config:
    """Application configuration for Student Scholarship Management System."""

    SECRET_KEY = os.environ.get("SECRET_KEY", "change-me-in-production-ssms-secret-key-2026")
    SQLALCHEMY_DATABASE_URI = build_mysql_uri()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        "pool_recycle": 280,
    }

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

    DEFAULT_ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
    DEFAULT_ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "Admin@123")


class TestConfig(Config):
    """Configuration used by automated tests."""

    TESTING = True
    SQLALCHEMY_DATABASE_URI = os.environ.get("TEST_DATABASE_URL", "sqlite:///:memory:")
    SQLALCHEMY_ENGINE_OPTIONS = {}
    WTF_CSRF_ENABLED = False
