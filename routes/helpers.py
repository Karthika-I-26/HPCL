import os
import re
import secrets
import uuid
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from urllib.parse import urljoin, urlparse

from flask import abort, current_app, request, session
from sqlalchemy import case, func, inspect, text
from sqlalchemy.schema import CreateIndex, CreateTable
from werkzeug.utils import secure_filename

from models import (
    Admin,
    Application,
    ChangeHistory,
    DeletedApplication,
    Document,
    Scholarship,
    Student,
    VerificationHistory,
    db,
)

EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
MOBILE_REGEX = re.compile(r"^[0-9+\-\s()]{7,20}$")
ALLOWED_GENDERS = {"Male", "Female", "Other"}
ALLOWED_STATUSES = {"Pending", "Approved", "Rejected", "Correction Required"}


def has_missing_certificate(student_or_dict) -> bool:
    """Return True when Community or Income certificate attachment is marked 'No'."""
    if isinstance(student_or_dict, dict):
        comm = student_or_dict.get("community_certificate_attached")
        inc = student_or_dict.get("income_certificate_attached")
    else:
        comm = getattr(student_or_dict, "community_certificate_attached", None)
        inc = getattr(student_or_dict, "income_certificate_attached", None)

    def is_no(val) -> bool:
        return str(val or "").strip().lower() in {"no", "n", "false", "0"}

    return is_no(comm) or is_no(inc)


def is_truthy_flag(val) -> bool:
    """Return True if a request flag represents explicit confirmation."""
    return str(val or "").strip().lower() in {"true", "1", "yes", "on"}

EXCEL_COLUMNS = [
    "Sr.No.",
    "Location",
    "College",
    "Student Name",
    "Course",
    "Year",
    "Community",
    "Community Certificate Attached",
    "Income",
    "Income Certifcate Attached",
    "Percentage / Grade (CGPA)",
    "Bank Name",
    "Bank Location/ Branch",
    "Account No.",
    "IFSCCode",
    "Mobile number",
]


def get_csrf_token() -> str:
    """Return or generate a per-session CSRF token."""
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def validate_csrf() -> None:
    """Verify CSRF token on state-changing requests unless disabled for tests."""
    if not current_app.config.get("WTF_CSRF_ENABLED", True):
        return
    if request.method in ("GET", "HEAD", "OPTIONS", "TRACE"):
        return

    session_token = session.get("_csrf_token")
    req_token = request.headers.get("X-CSRFToken") or request.form.get("csrf_token")
    if not req_token and request.is_json:
        payload = request.get_json(silent=True) or {}
        req_token = payload.get("csrf_token")

    if not session_token or not req_token or not secrets.compare_digest(
        str(session_token), str(req_token)
    ):
        abort(403, description="Invalid or missing CSRF token.")


def is_safe_url(target: str) -> bool:
    """Ensure redirect targets stay within the same host."""
    if not target:
        return False
    ref_url = urlparse(request.host_url)
    test_url = urlparse(urljoin(request.host_url, target))
    return test_url.scheme in ("http", "https") and ref_url.netloc == test_url.netloc


def parse_date(value: str, field_label: str) -> tuple[date | None, str | None]:
    if not value:
        return None, f"{field_label} is required."
    try:
        return datetime.strptime(str(value).strip(), "%Y-%m-%d").date(), None
    except ValueError:
        return None, f"{field_label} must be in YYYY-MM-DD format."


def validate_student_data(
    data: dict, *, strict: bool = True
) -> tuple[dict, list[str]]:
    """Validate and sanitize student input fields."""
    errors: list[str] = []
    cleaned: dict = {}

    normalized = dict(data)
    if not normalized.get("college_name") and normalized.get("college"):
        normalized["college_name"] = normalized["college"]
    if not normalized.get("current_year") and normalized.get("year"):
        normalized["current_year"] = normalized["year"]

    required_text = {
        "student_name": ("Student Name", 150),
        "college_name": ("College", 200),
        "current_year": ("Year", 30),
    }
    for key, (label, max_len) in required_text.items():
        val = str(normalized.get(key, "") or "").strip()
        if not val:
            if strict:
                errors.append(f"{label} is required.")
        elif len(val) > max_len:
            if strict:
                errors.append(f"{label} must be at most {max_len} characters.")
            else:
                val = val[:max_len]
        cleaned[key] = val

    optional_text = {
        "register_number": ("Register Number", 50),
        "location": ("Location", 150),
        "course": ("Course", 120),
        "degree": ("Degree", 100),
        "department": ("Department", 120),
        "address": ("Residential Address", 1000),
        "community": ("Community", 80),
        "community_certificate_attached": ("Community Certificate Attached", 30),
        "income": ("Income", 60),
        "income_certificate_attached": ("Income Certificate Attached", 30),
        "bank_name": ("Bank Name", 150),
        "bank_branch": ("Bank Location/ Branch", 150),
    }
    for key, (label, max_len) in optional_text.items():
        val = str(normalized.get(key, "") or "").strip()
        if val and len(val) > max_len:
            if strict:
                errors.append(f"{label} must be at most {max_len} characters.")
            else:
                val = val[:max_len]
        cleaned[key] = val or None

    if not cleaned["course"] and cleaned["degree"]:
        cleaned["course"] = cleaned["degree"]
    if not cleaned["degree"] and cleaned["course"]:
        cleaned["degree"] = cleaned["course"]
    if not cleaned["department"] and cleaned["course"]:
        cleaned["department"] = cleaned["course"]

    raw_dob = str(normalized.get("date_of_birth", "") or "").strip()
    if raw_dob:
        dob, dob_err = parse_date(raw_dob, "Date of Birth")
        if dob_err and strict:
            errors.append(dob_err)
        elif dob and dob > date.today():
            if strict:
                errors.append("Date of Birth cannot be in the future.")
                dob = None
        cleaned["date_of_birth"] = dob
    else:
        cleaned["date_of_birth"] = None

    gender = str(normalized.get("gender", "") or "").strip()
    if gender and gender not in ALLOWED_GENDERS:
        if strict:
            errors.append("Gender must be Male, Female, or Other.")
        else:
            gender = gender[:20]
    cleaned["gender"] = gender or None

    mobile = str(normalized.get("mobile_number", "") or "").strip()
    digits_only = re.sub(r"\D", "", mobile)
    if strict and (
        not mobile or not MOBILE_REGEX.match(mobile) or not (10 <= len(digits_only) <= 15)
    ):
        errors.append("Mobile Number must contain 10 to 15 digits.")
    cleaned["mobile_number"] = mobile[:20] if not strict else mobile

    account_no = str(normalized.get("account_no", "") or "").strip()
    if strict and account_no and not re.fullmatch(r"[A-Za-z0-9\-]{6,30}", account_no):
        errors.append("Account Number must be 6 to 30 alphanumeric characters.")
    cleaned["account_no"] = (account_no if strict else account_no[:30]) or None

    ifsc_code = str(normalized.get("ifsc_code", "") or "").strip()
    if strict:
        ifsc_code = ifsc_code.upper()
    if strict and ifsc_code and not re.fullmatch(r"[A-Z0-9]{11}", ifsc_code):
        errors.append("IFSC Code must be exactly 11 alphanumeric characters.")
    cleaned["ifsc_code"] = (ifsc_code if strict else ifsc_code[:30]) or None

    email = str(normalized.get("email", "") or "").strip()
    if strict and email and (len(email) > 150 or not EMAIL_REGEX.match(email)):
        errors.append("Email Address format is invalid.")
    cleaned["email"] = (email if strict else email[:150]) or None

    return cleaned, errors


def validate_application_data(
    data: dict, *, enforce_grade_range: bool = True
) -> tuple[dict, list[str]]:
    """Validate and sanitize scholarship application input fields."""
    errors: list[str] = []
    cleaned: dict = {}

    raw_sr = str(data.get("sr_no", "") or "").strip()
    if raw_sr:
        try:
            sr_val = int(raw_sr)
            if sr_val <= 0:
                raise ValueError
            cleaned["sr_no"] = sr_val
        except ValueError:
            errors.append("Sr.No. must be a positive integer.")
            cleaned["sr_no"] = None
    else:
        cleaned["sr_no"] = None

    raw_scholarship_id = str(data.get("scholarship_id") or "").strip()
    if not raw_scholarship_id:
        cleaned["scholarship_id"] = None
    else:
        try:
            scholarship_id = int(raw_scholarship_id)
            if scholarship_id <= 0:
                raise ValueError
            cleaned["scholarship_id"] = scholarship_id
        except ValueError:
            errors.append("Please select a valid Scholarship.")
            cleaned["scholarship_id"] = None

    academic_year = str(data.get("academic_year", "") or "").strip()
    if not academic_year:
        errors.append("Academic Year is required.")
    elif academic_year not in {"I", "II", "III", "IV", "V", "VI"} and not re.fullmatch(
        r"\d{4}(?:-\d{2,4})?", academic_year
    ):
        errors.append(
            "Academic Year must be a four-digit year, a year range, or I, II, III, IV, V, or VI."
        )
    cleaned["academic_year"] = academic_year

    app_date_raw = data.get("application_date") or date.today().isoformat()
    app_date, date_err = parse_date(app_date_raw, "Application Date")
    if date_err:
        errors.append(date_err)
    cleaned["application_date"] = app_date

    raw_amount = str(data.get("scholarship_amount", "") or "").strip()
    if raw_amount == "":
        cleaned["scholarship_amount"] = None
    else:
        try:
            amt = Decimal(raw_amount)
            if amt < 0:
                errors.append("Scholarship Amount cannot be negative.")
            cleaned["scholarship_amount"] = amt.quantize(Decimal("0.01"))
        except (InvalidOperation, ValueError):
            errors.append("Scholarship Amount must be a valid number.")
            cleaned["scholarship_amount"] = None

    raw_grade = str(data.get("percentage_grade") or data.get("cgpa") or "").strip()
    if not raw_grade:
        errors.append("Percentage / Grade (CGPA) is required.")
        cleaned["cgpa"] = Decimal("0.00")
        cleaned["percentage_grade"] = None
    else:
        cleaned["percentage_grade"] = raw_grade[:50]
        num_match = re.search(r"(\d+(?:\.\d+)?)", raw_grade)
        if num_match:
            try:
                cgpa_num = Decimal(num_match.group(1))
                if enforce_grade_range and (cgpa_num < 0 or cgpa_num > 100):
                    errors.append("Percentage / CGPA value must be between 0 and 100.")
                cleaned["cgpa"] = cgpa_num.quantize(Decimal("0.01"))
            except (InvalidOperation, ValueError):
                cleaned["cgpa"] = Decimal("0.00")
        else:
            cleaned["cgpa"] = Decimal("0.00")

    status = str(data.get("application_status", "Pending") or "Pending").strip()
    if status not in ALLOWED_STATUSES:
        errors.append("Status must be Pending, Approved, Rejected, or Correction Required.")
    cleaned["application_status"] = status

    remarks = str(data.get("admin_remarks", "") or "").strip()
    if len(remarks) > 2000:
        errors.append("Admin Remarks must be under 2000 characters.")
    cleaned["admin_remarks"] = remarks or None

    return cleaned, errors


def allowed_file(filename: str, allowed_extensions: set[str]) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in allowed_extensions


def save_uploaded_file(
    file_storage, subfolder: str, prefix: str, allowed_extensions: set[str]
) -> tuple[str | None, str | None]:
    """Validate and save an uploaded file inside the configured upload folder."""
    if not file_storage or not file_storage.filename:
        return None, None

    original_name = secure_filename(file_storage.filename)
    if not original_name or not allowed_file(original_name, allowed_extensions):
        allowed_list = ", ".join(sorted(allowed_extensions))
        return None, f"Invalid file type for '{file_storage.filename}'. Allowed: {allowed_list}."

    ext = original_name.rsplit(".", 1)[1].lower()
    unique_name = f"{prefix}_{uuid.uuid4().hex[:12]}.{ext}"
    upload_root = current_app.config["UPLOAD_FOLDER"]
    target_dir = os.path.join(upload_root, subfolder)
    os.makedirs(target_dir, exist_ok=True)

    abs_target = os.path.abspath(os.path.join(target_dir, unique_name))
    abs_root = os.path.abspath(upload_root)
    if not abs_target.startswith(abs_root + os.sep):
        return None, "Invalid upload path."

    file_storage.save(abs_target)
    return f"{subfolder}/{unique_name}", None


def safe_resolve_upload(relative_path: str) -> str | None:
    """Safely resolve a relative upload path inside UPLOAD_FOLDER."""
    if not relative_path:
        return None
    upload_root = os.path.abspath(current_app.config["UPLOAD_FOLDER"])
    cleaned = relative_path.replace("\\", "/").lstrip("/")
    candidate = os.path.abspath(os.path.join(upload_root, cleaned))
    if not candidate.startswith(upload_root + os.sep):
        return None
    return candidate


def delete_upload_file(relative_path: str | None) -> None:
    """Delete a file inside UPLOAD_FOLDER if it exists."""
    abs_path = safe_resolve_upload(relative_path or "")
    if abs_path and os.path.isfile(abs_path):
        try:
            os.remove(abs_path)
        except OSError:
            pass


def get_dashboard_statistics(academic_year: str | None = None) -> dict:
    """Calculate summary application statistics dynamically from the database."""
    query = db.session.query(
        func.count(Application.application_id).label("total"),
        func.coalesce(
            func.sum(case((Application.application_status == "Approved", 1), else_=0)), 0
        ).label("approved"),
        func.coalesce(
            func.sum(
                case((Application.application_status == "Correction Required", 1), else_=0)
            ),
            0,
        ).label("correction_required"),
        func.coalesce(
            func.sum(case((Application.application_status == "Pending", 1), else_=0)), 0
        ).label("pending"),
        func.coalesce(
            func.sum(case((Application.application_status == "Rejected", 1), else_=0)), 0
        ).label("rejected"),
    )
    if academic_year:
        query = query.filter(Application.academic_year == academic_year)
    row = query.one()

    return {
        "total_applications": int(row.total or 0),
        "approved_applications": int(row.approved or 0),
        "correction_required_applications": int(row.correction_required or 0),
        "pending_applications": int(row.pending or 0),
        "rejected_applications": int(row.rejected or 0),
    }


def get_available_academic_years() -> list[str]:
    """Return four-digit calendar years that currently have application records."""
    return [
        year
        for (year,) in db.session.query(Application.academic_year)
        .filter(Application.academic_year.isnot(None), Application.academic_year != "")
        .distinct()
        .order_by(Application.academic_year.desc())
        .all()
        if re.fullmatch(r"\d{4}", year)
    ]


def get_current_academic_year(academic_years: list[str] | None = None) -> str | None:
    """Return the latest uploaded or available calendar year for year-scoped pages."""
    if academic_years is None:
        academic_years = get_available_academic_years()
    latest_uploaded_year = session.get("latest_uploaded_academic_year")
    if latest_uploaded_year in academic_years:
        return latest_uploaded_year
    return max(academic_years, key=int) if academic_years else None


def parse_application_id_search(query_str: str) -> tuple[int | None, str]:
    """Parse searches like 'APP-0003', '3', or '003' into numeric ID if exact."""
    cleaned = query_str.strip().upper()
    match = re.fullmatch(r"(?:APP-)?0*(\d+)", cleaned)
    if match:
        return int(match.group(1)), cleaned
    return None, cleaned


def _create_sample_pdf(file_path: str, title: str, lines: list[str]) -> None:
    """Create a valid minimal single-page PDF file for seeded sample documents."""
    os.makedirs(os.path.dirname(file_path), exist_ok=True)
    if os.path.exists(file_path):
        return

    def pdf_escape(text: str) -> str:
        return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    content_lines = [
        "BT",
        "/F1 16 Tf",
        "50 760 Td",
        f"({pdf_escape(title)}) Tj",
        "/F1 11 Tf",
        "0 -28 Td",
    ]
    for line in lines:
        content_lines.append(f"({pdf_escape(line)}) Tj")
        content_lines.append("0 -18 Td")
    content_lines.append("ET")
    stream_bytes = "\n".join(content_lines).encode("latin-1", errors="replace")

    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n",
        f"4 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
        + stream_bytes
        + b"\nendstream\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]

    pdf_parts = [b"%PDF-1.4\n"]
    offsets = [0]
    for obj in objects:
        offsets.append(sum(len(p) for p in pdf_parts))
        pdf_parts.append(obj)

    xref_pos = sum(len(p) for p in pdf_parts)
    xref_lines = [f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii")]
    for offset in offsets[1:]:
        xref_lines.append(f"{offset:010d} 00000 n \n".encode("ascii"))
    trailer = (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n"
    ).encode("ascii")

    with open(file_path, "wb") as f:
        f.writelines(pdf_parts + xref_lines + [trailer])


def ensure_schema_columns() -> None:
    """Ensure newly added columns exist and optional fields are nullable on existing DBs."""
    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())

    if "students" in tables:
        cols = {col["name"] for col in inspector.get_columns("students")}
        new_student_cols = {
            "location": "VARCHAR(150) NULL",
            "course": "VARCHAR(120) NULL",
            "community": "VARCHAR(80) NULL",
            "community_certificate_attached": "VARCHAR(30) NULL",
            "income": "VARCHAR(60) NULL",
            "income_certificate_attached": "VARCHAR(30) NULL",
            "bank_name": "VARCHAR(150) NULL",
            "bank_branch": "VARCHAR(150) NULL",
            "account_no": "VARCHAR(30) NULL",
            "ifsc_code": "VARCHAR(30) NULL",
        }
        for col_name, col_def in new_student_cols.items():
            if col_name not in cols:
                db.session.execute(
                    text(f"ALTER TABLE students ADD COLUMN {col_name} {col_def}")
                )

        if db.engine.dialect.name == "mysql":
            nullable_alterations = [
                "MODIFY COLUMN register_number VARCHAR(50) NULL",
                "MODIFY COLUMN date_of_birth DATE NULL",
                "MODIFY COLUMN gender ENUM('Male', 'Female', 'Other') NULL",
                "MODIFY COLUMN email VARCHAR(150) NULL",
                "MODIFY COLUMN address TEXT NULL",
                "MODIFY COLUMN department VARCHAR(120) NULL",
                "MODIFY COLUMN degree VARCHAR(100) NULL",
            ]
            for mod_stmt in nullable_alterations:
                db.session.execute(text(f"ALTER TABLE students {mod_stmt}"))
        db.session.commit()

    if "applications" in tables:
        app_cols = {col["name"] for col in inspector.get_columns("applications")}
        if "sr_no" not in app_cols:
            db.session.execute(
                text("ALTER TABLE applications ADD COLUMN sr_no INT NULL")
            )
        if "percentage_grade" not in app_cols:
            db.session.execute(
                text("ALTER TABLE applications ADD COLUMN percentage_grade VARCHAR(50) NULL")
            )
        approval_columns = {
            "approval_remarks": "TEXT NULL",
            "rejection_reason": "TEXT NULL",
            "reviewed_by_admin_id": "INTEGER NULL",
            "reviewed_by_admin_username": "VARCHAR(80) NULL",
            "reviewed_at": "DATETIME NULL",
        }
        for col_name, col_def in approval_columns.items():
            if col_name not in app_cols:
                db.session.execute(
                    text(f"ALTER TABLE applications ADD COLUMN {col_name} {col_def}")
                )
        db.session.commit()

        scholarship_column = next(
            col
            for col in inspect(db.engine).get_columns("applications")
            if col["name"] == "scholarship_id"
        )
        if not scholarship_column["nullable"]:
            if db.engine.dialect.name == "mysql":
                db.session.execute(
                    text("ALTER TABLE applications MODIFY COLUMN scholarship_id INT NULL")
                )
                db.session.commit()
            elif db.engine.dialect.name == "sqlite":
                connection = db.engine.connect()
                try:
                    connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
                    connection.exec_driver_sql("PRAGMA legacy_alter_table=ON")
                    connection.commit()
                    with connection.begin():
                        connection.exec_driver_sql(
                            "ALTER TABLE applications RENAME TO applications_before_nullable"
                        )
                        connection.execute(CreateTable(Application.__table__))
                        column_names = [
                            column.name for column in Application.__table__.columns
                        ]
                        columns = ", ".join(f'"{name}"' for name in column_names)
                        connection.exec_driver_sql(
                            f"INSERT INTO applications ({columns}) "
                            f"SELECT {columns} FROM applications_before_nullable"
                        )
                        connection.exec_driver_sql(
                            "DROP TABLE applications_before_nullable"
                        )
                        for index in Application.__table__.indexes:
                            connection.execute(CreateIndex(index))
                    connection.exec_driver_sql("PRAGMA foreign_keys=ON")
                    connection.exec_driver_sql("PRAGMA legacy_alter_table=OFF")
                    connection.commit()
                finally:
                    if connection.in_transaction():
                        connection.rollback()
                    connection.exec_driver_sql("PRAGMA foreign_keys=ON")
                    connection.exec_driver_sql("PRAGMA legacy_alter_table=OFF")
                    connection.commit()
                    connection.close()

    if "colleges" in tables:
        college_cols = {
            col["name"] for col in inspector.get_columns("colleges")
        }
        if "college_key" not in college_cols:
            db.session.execute(
                text("ALTER TABLE colleges ADD COLUMN college_key VARCHAR(200)")
            )
            college_rows = db.session.execute(
                text("SELECT college_id, college_name FROM colleges")
            ).all()
            for college_id, college_name in college_rows:
                db.session.execute(
                    text(
                        "UPDATE colleges SET college_key = :college_key "
                        "WHERE college_id = :college_id"
                    ),
                    {
                        "college_key": str(college_name or "").strip().casefold(),
                        "college_id": college_id,
                    },
                )
            db.session.commit()

    if "deleted_applications" in tables:
        deleted_cols = {
            col["name"] for col in inspector.get_columns("deleted_applications")
        }
        if "deleted_by" not in deleted_cols:
            db.session.execute(
                text("ALTER TABLE deleted_applications ADD COLUMN deleted_by VARCHAR(80) NULL")
            )
            db.session.commit()


def ensure_history_schema(app=None) -> None:
    """Lazily ensure history tables and columns exist on existing databases (e.g. Vercel)."""
    target_app = app or current_app
    if target_app.extensions.get("history_schema_ready"):
        return

    with db.engine.begin() as conn:
        VerificationHistory.__table__.create(bind=conn, checkfirst=True)
        DeletedApplication.__table__.create(bind=conn, checkfirst=True)
        ChangeHistory.__table__.create(bind=conn, checkfirst=True)

        if conn.dialect.name == "postgresql":
            conn.execute(
                text(
                    "ALTER TABLE deleted_applications "
                    "ADD COLUMN IF NOT EXISTS deleted_by VARCHAR(80)"
                )
            )
        else:
            inspector = inspect(conn)
            if "deleted_applications" in inspector.get_table_names():
                deleted_cols = {
                    col["name"] for col in inspector.get_columns("deleted_applications")
                }
                if "deleted_by" not in deleted_cols:
                    conn.execute(
                        text("ALTER TABLE deleted_applications ADD COLUMN deleted_by VARCHAR(80)")
                    )

    target_app.extensions["history_schema_ready"] = True


def seed_initial_data(app) -> None:
    """Seed default admin, scholarships, and realistic sample applications if DB is empty."""
    with app.app_context():
        ensure_schema_columns()
        app.extensions["history_schema_ready"] = True
        os.makedirs(app.config["PHOTO_UPLOAD_FOLDER"], exist_ok=True)
        os.makedirs(app.config["DOCUMENT_UPLOAD_FOLDER"], exist_ok=True)

        if Admin.query.count() == 0:
            admin = Admin(username=app.config["DEFAULT_ADMIN_USERNAME"])
            admin.set_password(app.config["DEFAULT_ADMIN_PASSWORD"])
            db.session.add(admin)
            db.session.commit()

        scholarships_seed = [
            (
                "Merit Excellence Scholarship",
                "Merit-Based",
                "Awarded to top academic performers maintaining CGPA above 8.5.",
            ),
            (
                "Post-Matric Financial Aid",
                "Need-Based",
                "Financial support for students from economically weaker backgrounds.",
            ),
            (
                "STEM Innovation Grant",
                "Research & Technical",
                "Supports engineering and science undergraduates pursuing technical innovation.",
            ),
            (
                "First Graduate Tuition Waiver",
                "Government / State",
                "Tuition assistance for first-generation college graduates.",
            ),
            (
                "Women in Engineering Fellowship",
                "Diversity & Inclusion",
                "Encourages women pursuing undergraduate and postgraduate STEM degrees.",
            ),
            (
                "Sports & Cultural Achievers Award",
                "Extracurricular",
                "Recognizes state and national level student athletes and artists.",
            ),
        ]

        existing_scholarships = {
            s.scholarship_name: s for s in Scholarship.query.all()
        }
        for name, category, desc in scholarships_seed:
            if name not in existing_scholarships:
                sch = Scholarship(
                    scholarship_name=name,
                    scholarship_category=category,
                    scholarship_description=desc,
                )
                db.session.add(sch)
        db.session.commit()

        # Remove records created by the former demo seed. This is intentionally
        # targeted so later real records are not deleted on restart.
        demo_register_numbers = {
            "22CSE1042",
            "23ECE2018",
            "22MEC3055",
            "24IT4011",
            "21CIV5009",
            "22EEE6031",
            "23CSE1087",
            "23MEC3090",
        }
        demo_students = Student.query.filter(
            Student.register_number.in_(demo_register_numbers)
        ).all()
        if demo_students:
            for demo_student in demo_students:
                db.session.delete(demo_student)
            db.session.commit()

        documents_dir = app.config["DOCUMENT_UPLOAD_FOLDER"]
        if os.path.isdir(documents_dir):
            for filename in os.listdir(documents_dir):
                if filename.startswith("sample_app"):
                    delete_upload_file(os.path.join("documents", filename))

        return

        sample_extra = {
            "22CSE1042": {
                "sr_no": 1,
                "location": "Bengaluru",
                "course": "B.Tech CSE",
                "community": "General",
                "community_certificate_attached": "Yes",
                "income": "4,50,000",
                "income_certificate_attached": "Yes",
                "bank_name": "State Bank of India",
                "bank_branch": "Indiranagar, Bengaluru",
                "account_no": "304810294811",
                "ifsc_code": "SBIN0003301",
            },
            "23ECE2018": {
                "sr_no": 2,
                "location": "Kochi",
                "course": "B.E. ECE",
                "community": "OBC",
                "community_certificate_attached": "Yes",
                "income": "2,80,000",
                "income_certificate_attached": "Yes",
                "bank_name": "Federal Bank",
                "bank_branch": "Marine Drive, Kochi",
                "account_no": "501928374650",
                "ifsc_code": "FDRL0001024",
            },
            "22MEC3055": {
                "sr_no": 3,
                "location": "Pune",
                "course": "B.E. Mechanical",
                "community": "OBC",
                "community_certificate_attached": "Yes",
                "income": "1,60,000",
                "income_certificate_attached": "Yes",
                "bank_name": "Bank of Maharashtra",
                "bank_branch": "Shivajinagar, Pune",
                "account_no": "620194857302",
                "ifsc_code": "MAHB0000041",
            },
            "24IT4011": {
                "sr_no": 4,
                "location": "Chennai",
                "course": "B.Tech IT",
                "community": "BC",
                "community_certificate_attached": "Yes",
                "income": "1,95,000",
                "income_certificate_attached": "Yes",
                "bank_name": "Indian Bank",
                "bank_branch": "Guindy, Chennai",
                "account_no": "410982736451",
                "ifsc_code": "IDIB000G028",
            },
            "21CIV5009": {
                "sr_no": 5,
                "location": "Jaipur",
                "course": "B.Tech Civil",
                "community": "General",
                "community_certificate_attached": "No",
                "income": "5,20,000",
                "income_certificate_attached": "Yes",
                "bank_name": "Punjab National Bank",
                "bank_branch": "Civil Lines, Jaipur",
                "account_no": "738291045612",
                "ifsc_code": "PUNB0221100",
            },
            "22EEE6031": {
                "sr_no": 6,
                "location": "Kolkata",
                "course": "B.Tech EEE",
                "community": "General",
                "community_certificate_attached": "Yes",
                "income": "3,40,000",
                "income_certificate_attached": "Yes",
                "bank_name": "HDFC Bank",
                "bank_branch": "Park Street, Kolkata",
                "account_no": "849201736455",
                "ifsc_code": "HDFC0000014",
            },
            "23CSE1087": {
                "sr_no": 7,
                "location": "Hyderabad",
                "course": "B.Tech CSE",
                "community": "OBC",
                "community_certificate_attached": "Yes",
                "income": "1,40,000",
                "income_certificate_attached": "Yes",
                "bank_name": "Canara Bank",
                "bank_branch": "Banjara Hills, Hyderabad",
                "account_no": "910293847561",
                "ifsc_code": "CNRB0002418",
            },
            "23MEC3090": {
                "sr_no": 8,
                "location": "Ahmedabad",
                "course": "B.E. Mechanical",
                "community": "SEBC",
                "community_certificate_attached": "Yes",
                "income": "2,10,000",
                "income_certificate_attached": "Yes",
                "bank_name": "Bank of Baroda",
                "bank_branch": "Navrangpura, Ahmedabad",
                "account_no": "204958671234",
                "ifsc_code": "BARB0NAVRAN",
            },
        }
        if Student.query.count() > 0:
            updated = False
            for reg_no, info in sample_extra.items():
                st = Student.query.filter_by(register_number=reg_no).first()
                if st:
                    for attr in (
                        "location",
                        "course",
                        "community",
                        "community_certificate_attached",
                        "income",
                        "income_certificate_attached",
                        "bank_name",
                        "bank_branch",
                        "account_no",
                        "ifsc_code",
                    ):
                        if not getattr(st, attr):
                            setattr(st, attr, info[attr])
                            updated = True
                    for app_row in st.applications:
                        if app_row.sr_no is None:
                            app_row.sr_no = info["sr_no"]
                            updated = True
                        if not app_row.percentage_grade and app_row.cgpa is not None:
                            app_row.percentage_grade = f"{float(app_row.cgpa):g}"
                            updated = True
            if updated:
                db.session.commit()
            return

        scholarship_map = {s.scholarship_name: s for s in Scholarship.query.all()}

        sample_records = [
            {
                "register_number": "22CSE1042",
                "student_name": "Aarav Sharma",
                "date_of_birth": date(2004, 5, 14),
                "gender": "Male",
                "mobile_number": "9845123401",
                "email": "aarav.sharma@student.edu",
                "address": "42 MG Road, Indiranagar, Bengaluru, Karnataka 560038",
                "department": "Computer Science & Engineering",
                "college_name": "National Institute of Technology & Sciences",
                "degree": "B.Tech",
                "current_year": "3rd Year",
                "scholarship_name": "Merit Excellence Scholarship",
                "academic_year": "III",
                "application_date": date(2025, 8, 12),
                "scholarship_amount": Decimal("50000.00"),
                "cgpa": Decimal("9.24"),
                "application_status": "Approved",
                "admin_remarks": "Verified marksheets and bonafide certificate. Meets 8.5+ CGPA criteria.",
            },
            {
                "register_number": "23ECE2018",
                "student_name": "Priya Nair",
                "date_of_birth": date(2005, 9, 22),
                "gender": "Female",
                "mobile_number": "9876543210",
                "email": "priya.nair@student.edu",
                "address": "18 Marine Drive, Ernakulam, Kochi, Kerala 682031",
                "department": "Electronics & Communication",
                "college_name": "National Institute of Technology & Sciences",
                "degree": "B.E.",
                "current_year": "2nd Year",
                "scholarship_name": "Women in Engineering Fellowship",
                "academic_year": "II",
                "application_date": date(2025, 8, 19),
                "scholarship_amount": Decimal("60000.00"),
                "cgpa": Decimal("8.95"),
                "application_status": "Approved",
                "admin_remarks": "All supporting documents approved by scholarship committee.",
            },
            {
                "register_number": "22MEC3055",
                "student_name": "Rohan Deshmukh",
                "date_of_birth": date(2004, 1, 8),
                "gender": "Male",
                "mobile_number": "9765432108",
                "email": "rohan.deshmukh@student.edu",
                "address": "74FC Road, Shivajinagar, Pune, Maharashtra 411004",
                "department": "Mechanical Engineering",
                "college_name": "Government College of Engineering",
                "degree": "B.E.",
                "current_year": "3rd Year",
                "scholarship_name": "Post-Matric Financial Aid",
                "academic_year": "III",
                "application_date": date(2025, 9, 2),
                "scholarship_amount": Decimal("35000.00"),
                "cgpa": Decimal("8.12"),
                "application_status": "Pending",
                "admin_remarks": "Awaiting updated Tehsildar income certificate verification.",
            },
            {
                "register_number": "24IT4011",
                "student_name": "Sneha Krishnan",
                "date_of_birth": date(2006, 3, 29),
                "gender": "Female",
                "mobile_number": "9444112233",
                "email": "sneha.krishnan@student.edu",
                "address": "11 Anna Salai, Guindy, Chennai, Tamil Nadu 600032",
                "department": "Information Technology",
                "college_name": "Anna Institute of Engineering",
                "degree": "B.Tech",
                "current_year": "1st Year",
                "scholarship_name": "First Graduate Tuition Waiver",
                "academic_year": "I",
                "application_date": date(2025, 9, 10),
                "scholarship_amount": Decimal("40000.00"),
                "cgpa": Decimal("8.70"),
                "application_status": "Pending",
                "admin_remarks": "Pending head of department counter-signature on bonafide.",
            },
            {
                "register_number": "21CIV5009",
                "student_name": "Vikram Singhania",
                "date_of_birth": date(2003, 11, 17),
                "gender": "Male",
                "mobile_number": "9811223344",
                "email": "vikram.singhania@student.edu",
                "address": "95 Civil Lines, Jaipur, Rajasthan 302006",
                "department": "Civil Engineering",
                "college_name": "Government College of Engineering",
                "degree": "B.Tech",
                "current_year": "4th Year",
                "scholarship_name": "Merit Excellence Scholarship",
                "academic_year": "IV",
                "application_date": date(2025, 8, 25),
                "scholarship_amount": Decimal("50000.00"),
                "cgpa": Decimal("6.85"),
                "application_status": "Pending",
                "admin_remarks": "Community certificate not attached. Added to Pending for manual review.",
            },
            {
                "register_number": "22EEE6031",
                "student_name": "Ananya Chatterjee",
                "date_of_birth": date(2004, 7, 4),
                "gender": "Female",
                "mobile_number": "9830098300",
                "email": "ananya.chatterjee@student.edu",
                "address": "23 Park Street, Kolkata, West Bengal 700016",
                "department": "Electrical Engineering",
                "college_name": "Eastern Regional Institute of Technology",
                "degree": "B.Tech",
                "current_year": "3rd Year",
                "scholarship_name": "STEM Innovation Grant",
                "academic_year": "III",
                "application_date": date(2025, 9, 15),
                "scholarship_amount": Decimal("75000.00"),
                "cgpa": Decimal("9.41"),
                "application_status": "Approved",
                "admin_remarks": "Selected for Smart Grid prototype proposal and strong academic record.",
            },
            {
                "register_number": "23CSE1087",
                "student_name": "Mohammed Farhan",
                "date_of_birth": date(2005, 2, 19),
                "gender": "Male",
                "mobile_number": "9900112233",
                "email": "m.farhan@student.edu",
                "address": "61 Banjara Hills, Hyderabad, Telangana 500034",
                "department": "Computer Science & Engineering",
                "college_name": "National Institute of Technology & Sciences",
                "degree": "B.Tech",
                "current_year": "2nd Year",
                "scholarship_name": "Post-Matric Financial Aid",
                "academic_year": "II",
                "application_date": date(2024, 9, 5),
                "scholarship_amount": Decimal("35000.00"),
                "cgpa": Decimal("8.38"),
                "application_status": "Approved",
                "admin_remarks": "Disbursed for Academic Year II.",
            },
            {
                "register_number": "23MEC3090",
                "student_name": "Divya Patel",
                "date_of_birth": date(2005, 12, 1),
                "gender": "Female",
                "mobile_number": "9825012345",
                "email": "divya.patel@student.edu",
                "address": "104 CG Road, Navrangpura, Ahmedabad, Gujarat 380009",
                "department": "Mechanical Engineering",
                "college_name": "Western Institute of Engineering",
                "degree": "B.E.",
                "current_year": "2nd Year",
                "scholarship_name": "Sports & Cultural Achievers Award",
                "academic_year": "II",
                "application_date": date(2025, 9, 18),
                "scholarship_amount": Decimal("25000.00"),
                "cgpa": Decimal("7.90"),
                "application_status": "Pending",
                "admin_remarks": "State-level athletics certificate under sports board verification.",
            },
        ]

        doc_types = [
            "Aadhaar Document",
            "Income Certificate",
            "Community Certificate",
            "Bonafide Certificate",
            "Marksheet",
        ]

        for idx, rec in enumerate(sample_records, start=1):
            extra = sample_extra.get(rec["register_number"], {})
            student = Student(
                register_number=rec["register_number"],
                student_name=rec["student_name"],
                location=extra.get("location"),
                date_of_birth=rec["date_of_birth"],
                gender=rec["gender"],
                mobile_number=rec["mobile_number"],
                account_no=extra.get("account_no"),
                bank_name=extra.get("bank_name"),
                bank_branch=extra.get("bank_branch"),
                ifsc_code=extra.get("ifsc_code"),
                email=rec["email"],
                address=rec["address"],
                department=rec["department"],
                college_name=rec["college_name"],
                course=extra.get("course"),
                degree=rec["degree"],
                current_year=rec["current_year"],
                community=extra.get("community"),
                community_certificate_attached=extra.get("community_certificate_attached"),
                income=extra.get("income"),
                income_certificate_attached=extra.get("income_certificate_attached"),
            )
            db.session.add(student)
            db.session.flush()

            sch = scholarship_map[rec["scholarship_name"]]
            application = Application(
                sr_no=extra.get("sr_no", idx),
                student_id=student.student_id,
                scholarship_id=sch.scholarship_id,
                academic_year=rec["academic_year"],
                application_date=rec["application_date"],
                scholarship_amount=rec["scholarship_amount"],
                cgpa=rec["cgpa"],
                percentage_grade=f"{float(rec['cgpa']):g}",
                application_status=rec["application_status"],
                admin_remarks=rec["admin_remarks"],
            )
            db.session.add(application)
            db.session.flush()

            # Attach realistic sample PDF documents for the first few records (and Marksheet/Bonafide for all)
            selected_docs = doc_types if idx <= 3 else ["Bonafide Certificate", "Marksheet", "Income Certificate"]
            for doc_name in selected_docs:
                safe_slug = re.sub(r"[^a-z0-9]+", "_", doc_name.lower()).strip("_")
                rel_path = f"documents/sample_app{application.application_id}_{safe_slug}.pdf"
                abs_path = os.path.join(app.config["UPLOAD_FOLDER"], rel_path)
                _create_sample_pdf(
                    abs_path,
                    f"Student Scholarship Portal - {doc_name}",
                    [
                        f"Student Name: {student.student_name}",
                        f"Register Number: {student.register_number}",
                        f"Department: {student.department}",
                        f"College: {student.college_name}",
                        f"Application ID: APP-{application.application_id:04d}",
                        f"Scholarship: {sch.scholarship_name}",
                        f"Document Type: {doc_name}",
                        f"Verification Status: {application.application_status}",
                    ],
                )
                db.session.add(
                    Document(
                        application_id=application.application_id,
                        document_name=doc_name,
                        document_path=rel_path,
                    )
                )

        db.session.commit()
