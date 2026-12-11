from models import db


class Scholarship(db.Model):
    """Scholarship scheme definition."""

    __tablename__ = "scholarships"

    scholarship_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    scholarship_name = db.Column(db.String(150), unique=True, nullable=False)
    scholarship_category = db.Column(db.String(100), nullable=False)
    scholarship_description = db.Column(db.Text, nullable=True)

    applications = db.relationship(
        "Application", back_populates="scholarship", lazy="select"
    )

    def to_dict(self) -> dict:
        return {
            "scholarship_id": self.scholarship_id,
            "scholarship_name": self.scholarship_name,
            "scholarship_category": self.scholarship_category,
            "scholarship_description": self.scholarship_description or "",
        }

    def __repr__(self) -> str:
        return f"<Scholarship {self.scholarship_name}>"
