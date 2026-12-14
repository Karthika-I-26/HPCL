from datetime import datetime, timezone

from models import db


class VerificationHistory(db.Model):
    """Audit history for manual verification and student-record corrections."""

    __tablename__ = "verification_history"

    history_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    student_id = db.Column(db.Integer, nullable=False, index=True)
    issue = db.Column(db.String(500), nullable=False)
    previous_value = db.Column(db.Text, nullable=True)
    corrected_value = db.Column(db.Text, nullable=True)
    action = db.Column(db.String(30), nullable=False)
    performed_by = db.Column(db.String(80), nullable=False)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )


def add_student_correction_history(
    student_id, field, previous_value, corrected_value, performed_by
):
    if previous_value == corrected_value:
        return

    sensitive_fields = {"account_no", "mobile_number", "email", "address"}

    def safe_value(value):
        if value is None:
            return None
        if field in sensitive_fields:
            return "[REDACTED]"
        return str(value)

    db.session.add(
        VerificationHistory(
            student_id=student_id,
            issue=f"Updated {field.replace('_', ' ')}",
            previous_value=safe_value(previous_value),
            corrected_value=safe_value(corrected_value),
            action="corrected",
            performed_by=performed_by,
        )
    )
