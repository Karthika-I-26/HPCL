from flask_login import LoginManager
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()
login_manager = LoginManager()
login_manager.login_view = "auth.login"
login_manager.login_message = "Please sign in as administrator to access this page."
login_manager.login_message_category = "warning"

from models.admin import Admin  # noqa: E402, F401
from models.college import College  # noqa: E402, F401
from models.student import Student  # noqa: E402, F401
from models.scholarship import Scholarship  # noqa: E402, F401
from models.application import Application  # noqa: E402, F401
from models.document import Document  # noqa: E402, F401
from models.export_report import ExportReport  # noqa: E402, F401
from models.verification_history import VerificationHistory  # noqa: E402, F401
from models.deleted_application import DeletedApplication  # noqa: E402, F401
from models.change_history import ChangeHistory  # noqa: E402, F401
