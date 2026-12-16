from datetime import datetime, timezone

from flask_login import current_user

from models import db

SENSITIVE_HISTORY_FIELDS = {"account_no", "mobile_number", "email", "address"}

HISTORY_SECTIONS = (
    "deleted_records",
    "edited_records",
    "duplicates",
    "needs_review",
)


def resolve_admin_username(performed_by: str | None = None) -> str:
    """Resolve the administrator username responsible for a change."""
    if performed_by and str(performed_by).strip():
        return str(performed_by).strip()
    try:
        if current_user and getattr(current_user, "is_authenticated", False):
            username = getattr(current_user, "username", None)
            if username:
                return str(username)
    except RuntimeError:
        pass
    return "system"


def sanitize_history_value(value, field_name: str | None = None) -> str | None:
    """Convert values for audit storage while redacting sensitive PII fields."""
    if value is None:
        return None
    if field_name and field_name in SENSITIVE_HISTORY_FIELDS:
        return "[REDACTED]" if str(value).strip() else ""
    return str(value)


class ChangeHistory(db.Model):
    """Section-wise audit history of administrator changes."""

    __tablename__ = "change_history"

    change_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    section = db.Column(db.String(40), nullable=False, index=True)
    action = db.Column(db.String(50), nullable=False)
    academic_year = db.Column(db.String(20), nullable=True, index=True)
    student_id = db.Column(db.Integer, nullable=True, index=True)
    application_id = db.Column(db.Integer, nullable=True, index=True)
    record_label = db.Column(db.String(200), nullable=False)
    field_or_target = db.Column(db.String(200), nullable=False)
    previous_value = db.Column(db.Text, nullable=True)
    new_value = db.Column(db.Text, nullable=True)
    details = db.Column(db.Text, nullable=True)
    performed_by = db.Column(db.String(80), nullable=False, index=True)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )

    def to_dict(self) -> dict:
        created_at = self.created_at
        if created_at and created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        return {
            "change_id": self.change_id,
            "section": self.section,
            "action": self.action,
            "academic_year": self.academic_year or "",
            "student_id": self.student_id,
            "application_id": self.application_id,
            "record_label": self.record_label,
            "field_or_target": self.field_or_target,
            "previous_value": self.previous_value,
            "new_value": self.new_value,
            "details": self.details or "",
            "performed_by": self.performed_by,
            "created_at": created_at.isoformat() if created_at else None,
        }


def record_change_history(
    *,
    section: str,
    action: str,
    record_label: str,
    field_or_target: str,
    academic_year: str | None = None,
    student_id: int | None = None,
    application_id: int | None = None,
    previous_value=None,
    new_value=None,
    details: str | None = None,
    performed_by: str | None = None,
    field_name: str | None = None,
    skip_if_unchanged: bool = False,
) -> ChangeHistory | None:
    """Create a ChangeHistory row if valid and (optionally) changed."""
    if skip_if_unchanged and previous_value == new_value:
        return None

    entry = ChangeHistory(
        section=section,
        action=action,
        academic_year=(str(academic_year).strip() or None) if academic_year else None,
        student_id=student_id,
        application_id=application_id,
        record_label=str(record_label)[:200],
        field_or_target=str(field_or_target)[:200],
        previous_value=sanitize_history_value(previous_value, field_name),
        new_value=sanitize_history_value(new_value, field_name),
        details=str(details) if details else None,
        performed_by=resolve_admin_username(performed_by)[:80],
    )
    db.session.add(entry)
    return entry
