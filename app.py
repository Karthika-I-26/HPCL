import os
from flask import Flask, jsonify, request

from config import Config
from models import Admin, db, login_manager
from routes.applications import applications_bp
from routes.auth import auth_bp
from routes.colleges import colleges_bp
from routes.dashboard import dashboard_bp
from routes.helpers import (
    ensure_history_schema,
    get_csrf_token,
    seed_initial_data,
    validate_csrf,
)
from routes.reports import reports_bp
from routes.students import students_bp
from routes.verification import verification_bp


def _local_server_host() -> str:
    return os.environ.get("HOST") or "127.0.0.1"


def create_app(config_object=Config, init_db: bool | None = None) -> Flask:
    """Application factory for the Student Scholarship Management System."""
    if os.environ.get("VERCEL") == "1":
        required_environment = (
            "DATABASE_URL",
            "SECRET_KEY",
            "ADMIN_USERNAME",
            "ADMIN_PASSWORD",
        )
        missing_environment = [
            name for name in required_environment if not os.environ.get(name)
        ]
        if missing_environment:
            missing = ", ".join(missing_environment)
            raise RuntimeError(
                f"Missing required Vercel environment variables: {missing}"
            )
        if len(os.environ["SECRET_KEY"]) < 32:
            raise RuntimeError("SECRET_KEY must be at least 32 characters on Vercel.")

    static_folder = os.path.join(
        os.path.dirname(__file__), "public", "static"
    )
    app = Flask(__name__, static_folder=static_folder)
    app.config.from_object(config_object)

    secret_key = app.config.get("SECRET_KEY")
    if not isinstance(secret_key, str) or len(secret_key) < 32:
        raise RuntimeError("SECRET_KEY must be at least 32 characters.")
    admin_username = app.config.get("DEFAULT_ADMIN_USERNAME")
    if not isinstance(admin_username, str) or not admin_username.strip():
        raise RuntimeError("ADMIN_USERNAME must be configured.")
    if len(admin_username.strip()) > 80:
        raise RuntimeError("ADMIN_USERNAME must be 80 characters or fewer.")
    admin_password = app.config.get("DEFAULT_ADMIN_PASSWORD")
    if not isinstance(admin_password, str) or not admin_password:
        raise RuntimeError("ADMIN_PASSWORD must be configured.")
    if len(admin_password) < 12:
        raise RuntimeError("ADMIN_PASSWORD must be at least 12 characters.")

    os.makedirs(app.config["PHOTO_UPLOAD_FOLDER"], exist_ok=True)
    os.makedirs(app.config["DOCUMENT_UPLOAD_FOLDER"], exist_ok=True)
    os.makedirs(app.config["REPORTS_FOLDER"], exist_ok=True)

    db.init_app(app)
    login_manager.init_app(app)

    @login_manager.user_loader
    def load_user(admin_id: str):
        try:
            return db.session.get(Admin, int(admin_id))
        except (TypeError, ValueError):
            return None

    @login_manager.unauthorized_handler
    def unauthorized():
        if request.path.startswith("/api/"):
            return jsonify({"error": "Authentication required."}), 401
        from flask import flash, redirect, url_for

        flash(login_manager.login_message, login_manager.login_message_category)
        return redirect(url_for("auth.login", next=request.url))

    @app.context_processor
    def inject_globals():
        return {"csrf_token": get_csrf_token}

    @app.before_request
    def ensure_runtime_history_schema():
        if request.endpoint == "static":
            return
        ensure_history_schema(app)

    @app.before_request
    def check_csrf():
        validate_csrf()

    @app.errorhandler(403)
    def forbidden(err):
        if request.path.startswith("/api/"):
            return jsonify({"error": str(err.description or "Forbidden.")}), 403
        return str(err), 403

    @app.errorhandler(413)
    def file_too_large(err):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Uploaded file exceeds the 10 MB size limit."}), 413
        return "Uploaded file is too large (max 10 MB).", 413

    @app.errorhandler(500)
    def internal_server_error(err):
        original = getattr(err, "original_exception", err)
        app.logger.exception("Unhandled 500 error on %s", request.path, exc_info=original)
        try:
            db.session.rollback()
        except Exception:
            pass
        if request.path.startswith("/api/"):
            return jsonify({"error": "Internal server error."}), 500
        return "Internal server error.", 500

    app.register_blueprint(auth_bp)
    app.register_blueprint(colleges_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(students_bp)
    app.register_blueprint(applications_bp)
    app.register_blueprint(reports_bp)
    app.register_blueprint(verification_bp)

    if init_db is None:
        init_db = (
            os.environ.get("VERCEL") != "1"
            or os.environ.get("VERCEL_DB_INIT") == "1"
        )

    if init_db:
        with app.app_context():
            db.create_all()
            seed_initial_data(app)

    return app

if __name__ == "__main__":
    application = create_app()
    application.run(
        host=_local_server_host(),
        port=int(os.environ.get("PORT", 5000)),
        debug=os.environ.get("FLASK_DEBUG", "").lower() in {"1", "true"},
    )
