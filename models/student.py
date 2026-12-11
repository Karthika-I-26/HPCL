from datetime import datetime, timezone
from models import db


class Student(db.Model):
    """Student master record."""

    __tablename__ = "students"

    student_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    register_number = db.Column(db.String(50), unique=True, nullable=True, index=True)
    student_name = db.Column(db.String(150), nullable=False, index=True)
    location = db.Column(db.String(150), nullable=True, index=True)
    date_of_birth = db.Column(db.Date, nullable=True)
    gender = db.Column(db.String(20), nullable=True)
    mobile_number = db.Column(db.String(20), nullable=False, index=True)
    account_no = db.Column(db.String(30), nullable=True, index=True)
    bank_name = db.Column(db.String(150), nullable=True)
    bank_branch = db.Column(db.String(150), nullable=True)
    ifsc_code = db.Column(db.String(30), nullable=True)
    email = db.Column(db.String(150), nullable=True)
    address = db.Column(db.Text, nullable=True)
    department = db.Column(db.String(120), nullable=True, index=True)
    college_name = db.Column(db.String(200), nullable=False)
    course = db.Column(db.String(120), nullable=True)
    degree = db.Column(db.String(100), nullable=True)
    current_year = db.Column(db.String(30), nullable=False)
    community = db.Column(db.String(80), nullable=True)
    community_certificate_attached = db.Column(db.String(30), nullable=True)
    income = db.Column(db.String(60), nullable=True)
    income_certificate_attached = db.Column(db.String(30), nullable=True)
    photo_path = db.Column(db.String(255), nullable=True)
    created_at = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    applications = db.relationship(
        "Application",
        back_populates="student",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    def to_dict(self) -> dict:
        return {
            "student_id": self.student_id,
            "register_number": self.register_number or "",
            "student_name": self.student_name,
            "location": self.location or "",
            "date_of_birth": self.date_of_birth.isoformat() if self.date_of_birth else "",
            "gender": self.gender or "",
            "mobile_number": self.mobile_number,
            "account_no": self.account_no or "",
            "bank_name": self.bank_name or "",
            "bank_branch": self.bank_branch or "",
            "ifsc_code": self.ifsc_code or "",
            "email": self.email or "",
            "address": self.address or "",
            "department": self.department or (self.course or ""),
            "college_name": self.college_name,
            "course": self.course or (self.degree or ""),
            "degree": self.degree or (self.course or ""),
            "current_year": self.current_year,
            "community": self.community or "",
            "community_certificate_attached": self.community_certificate_attached or "No",
            "income": self.income or "",
            "income_certificate_attached": self.income_certificate_attached or "No",
            "photo_path": self.photo_path,
            "application_count": len(self.applications),
        }

    def __repr__(self) -> str:
        return f"<Student {self.student_name}>"
