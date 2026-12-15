import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from models import db


class Application(db.Model):
    """Scholarship application submitted by a student."""

    __tablename__ = "applications"
    __table_args__ = (
        db.UniqueConstraint(
            "student_id",
            "scholarship_id",
            "academic_year",
            name="uq_student_scholarship_year",
        ),
    )

    application_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    sr_no = db.Column(db.Integer, nullable=True)
    student_id = db.Column(
        db.Integer,
        db.ForeignKey("students.student_id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
    )
    scholarship_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "scholarships.scholarship_id", ondelete="RESTRICT", onupdate="CASCADE"
        ),
        nullable=False,
    )
    academic_year = db.Column(db.String(20), nullable=False, index=True)
    application_date = db.Column(db.Date, nullable=False)
    scholarship_amount = db.Column(db.Numeric(12, 2), nullable=True)
    cgpa = db.Column(db.Numeric(5, 2), nullable=False, default=0)
    percentage_grade = db.Column(db.String(50), nullable=True)
    application_status = db.Column(
        db.String(20), nullable=False, default="Pending", index=True
    )
    admin_remarks = db.Column(db.Text, nullable=True)
    approval_remarks = db.Column(db.Text, nullable=True)
    rejection_reason = db.Column(db.Text, nullable=True)
    reviewed_by_admin_id = db.Column(db.Integer, nullable=True)
    reviewed_by_admin_username = db.Column(db.String(80), nullable=True)
    reviewed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    student = db.relationship("Student", back_populates="applications")
    scholarship = db.relationship("Scholarship", back_populates="applications")
    documents = db.relationship(
        "Document",
        back_populates="application",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    @property
    def formatted_application_id(self) -> str:
        return f"APP-{self.application_id:04d}"

    @property
    def display_percentage_grade(self) -> str:
        grade = self.percentage_grade or (
            str(self.cgpa) if self.cgpa is not None else ""
        )
        match = re.search(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", grade)
        if "%" in grade and match:
            return format(Decimal(match.group()).normalize(), "f")
        if "%" in grade:
            return grade

        try:
            numeric_grade = Decimal(grade)
        except InvalidOperation:
            return grade
        if Decimal("0") < numeric_grade < Decimal("1"):
            return format((numeric_grade * 100).normalize(), "f")
        return grade

    def to_dict(self) -> dict:
        return {
            "application_id": self.application_id,
            "sr_no": self.sr_no if self.sr_no is not None else self.application_id,
            "formatted_application_id": self.formatted_application_id,
            "student_id": self.student_id,
            "scholarship_id": self.scholarship_id,
            "academic_year": self.academic_year,
            "application_date": (
                self.application_date.isoformat() if self.application_date else None
            ),
            "scholarship_amount": (
                float(self.scholarship_amount)
                if self.scholarship_amount is not None
                else None
            ),
            "cgpa": float(self.cgpa) if self.cgpa is not None else None,
            "percentage_grade": self.percentage_grade
            or (f"{float(self.cgpa):g}" if self.cgpa is not None else ""),
            "display_percentage_grade": self.display_percentage_grade,
            "application_status": self.application_status,
            "admin_remarks": self.admin_remarks or "",
            "approval_remarks": self.approval_remarks or "",
            "rejection_reason": self.rejection_reason or "",
            "reviewed_by_admin_id": self.reviewed_by_admin_id,
            "reviewed_by_admin_username": self.reviewed_by_admin_username or "",
            "reviewed_at": self.reviewed_at.isoformat() if self.reviewed_at else None,
            "student": self.student.to_dict() if self.student else None,
            "scholarship": self.scholarship.to_dict() if self.scholarship else None,
            "documents": [doc.to_dict() for doc in self.documents],
        }

    def __repr__(self) -> str:
        return f"<Application {self.formatted_application_id} ({self.application_status})>"
