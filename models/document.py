from datetime import datetime, timezone
from models import db


class Document(db.Model):
    """Uploaded supporting documents for an application."""

    __tablename__ = "documents"

    document_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    application_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "applications.application_id", ondelete="CASCADE", onupdate="CASCADE"
        ),
        nullable=False,
        index=True,
    )
    document_name = db.Column(db.String(120), nullable=False)
    document_path = db.Column(db.String(255), nullable=False)
    upload_date = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )

    application = db.relationship("Application", back_populates="documents")

    def to_dict(self) -> dict:
        return {
            "document_id": self.document_id,
            "application_id": self.application_id,
            "document_name": self.document_name,
            "document_path": self.document_path,
            "upload_date": (
                self.upload_date.strftime("%Y-%m-%d %H:%M")
                if self.upload_date
                else None
            ),
        }

    def __repr__(self) -> str:
        return f"<Document {self.document_name} (app={self.application_id})>"
