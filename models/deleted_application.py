from datetime import datetime, timezone

from models import db


class DeletedApplication(db.Model):
    """A snapshot of an application removed from the active dashboard."""

    __tablename__ = "deleted_applications"

    deleted_record_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    original_application_id = db.Column(db.Integer, nullable=False, index=True)
    academic_year = db.Column(db.String(20), nullable=False, index=True)
    snapshot = db.Column(db.JSON, nullable=False)
    deleted_by = db.Column(db.String(80), nullable=True)
    deleted_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    def to_dict(self) -> dict:
        student = self.snapshot.get("student") or {}
        scholarship = self.snapshot.get("scholarship") or {}
        return {
            "deleted_record_id": self.deleted_record_id,
            "application_id": self.original_application_id,
            "academic_year": self.academic_year,
            "student_name": student.get("student_name") or "Unknown Student",
            "college_name": student.get("college_name") or "",
            "scholarship_name": scholarship.get("scholarship_name") or "",
            "application_status": self.snapshot.get("application_status") or "",
            "deleted_by": self.deleted_by or "—",
            "deleted_at": self.deleted_at.isoformat() if self.deleted_at else None,
        }
