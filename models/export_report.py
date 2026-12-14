from datetime import datetime, timezone

from models import db


class ExportReport(db.Model):
    """A saved Excel export available from the Reports page."""

    __tablename__ = "export_reports"

    report_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    filename = db.Column(db.String(180), nullable=False, unique=True)
    record_count = db.Column(db.Integer, nullable=False)
    filters = db.Column(db.JSON, nullable=False, default=dict)
    created_by = db.Column(db.String(80), nullable=False)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
