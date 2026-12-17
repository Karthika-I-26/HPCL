import csv
import io
import os
import re
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from flask import Blueprint, Response, current_app, jsonify, render_template, request, send_file, session
from flask_login import current_user, login_required
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from sqlalchemy import asc, desc, or_, tuple_
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import joinedload, lazyload, selectinload

from models import (
    Admin,
    Application,
    DeletedApplication,
    Document,
    ExportReport,
    Scholarship,
    Student,
    db,
)
from routes.helpers import (
    ALLOWED_STATUSES,
    EXCEL_COLUMNS,
    delete_upload_file,
    get_dashboard_statistics,
    get_available_academic_years,
    has_missing_certificate,
    is_truthy_flag,
    safe_resolve_upload,
    save_uploaded_file,
    validate_application_data,
    validate_student_data,
)
from models.change_history import record_change_history, resolve_admin_username
from models.verification_history import add_student_correction_history
from routes.verification import student_verification_flags

applications_bp = Blueprint("applications", __name__)

NAMED_DOC_FIELDS = [
    ("doc_aadhaar", "Aadhaar Document"),
    ("doc_income", "Income Certificate"),
    ("doc_community", "Community Certificate"),
    ("doc_bonafide", "Bonafide Certificate"),
    ("doc_marksheet", "Marksheet"),
    ("doc_other", "Other Supporting Document"),
]


def _application_record_label(application: Application) -> str:
    student_name = (
        application.student.student_name
        if application.student and application.student.student_name
        else "Unknown Student"
    )
    return f"{application.formatted_application_id} — {student_name}"


def _archive_application(
    application: Application, performed_by: str | None = None
) -> None:
    admin_username = resolve_admin_username(performed_by)
    record_label = _application_record_label(application)
    db.session.add(
        DeletedApplication(
            original_application_id=application.application_id,
            academic_year=application.academic_year,
            snapshot=application.to_dict(),
            deleted_by=admin_username,
        )
    )
    record_change_history(
        section="deleted_records",
        action="deleted",
        academic_year=application.academic_year,
        student_id=application.student_id,
        application_id=application.application_id,
        record_label=record_label,
        field_or_target="Application Deleted",
        previous_value=application.application_status,
        new_value="Deleted",
        details=f"Moved {application.formatted_application_id} to History.",
        performed_by=admin_username,
    )
    db.session.delete(application)


def _save_application_documents(application: Application) -> tuple[list[Document], str | None]:
    """Process any uploaded documents attached to the current multipart request."""
    saved_docs: list[Document] = []
    allowed_exts = current_app.config["ALLOWED_DOCUMENT_EXTENSIONS"]

    # 1. Fixed category slots (e.g., doc_aadhaar, doc_income, ...)
    for field_name, doc_label in NAMED_DOC_FIELDS:
        file_obj = request.files.get(field_name)
        if file_obj and file_obj.filename:
            rel_path, err = save_uploaded_file(
                file_obj,
                "documents",
                f"app{application.application_id}",
                allowed_exts,
            )
            if err:
                return saved_docs, err
            doc = Document(
                application_id=application.application_id,
                document_name=doc_label,
                document_path=rel_path,
            )
            db.session.add(doc)
            saved_docs.append(doc)

    # 2. Generic dynamic uploads (document_files[] + document_names[])
    extra_files = request.files.getlist("document_files")
    extra_names = request.form.getlist("document_names")
    for idx, file_obj in enumerate(extra_files):
        if file_obj and file_obj.filename:
            doc_label = (
                extra_names[idx].strip()
                if idx < len(extra_names) and extra_names[idx].strip()
                else "Supporting Document"
            )
            rel_path, err = save_uploaded_file(
                file_obj,
                "documents",
                f"app{application.application_id}",
                allowed_exts,
            )
            if err:
                return saved_docs, err
            doc = Document(
                application_id=application.application_id,
                document_name=doc_label[:120],
                document_path=rel_path,
            )
            db.session.add(doc)
            saved_docs.append(doc)

    return saved_docs, None


@applications_bp.route("/applications/<int:application_id>")
@login_required
def application_detail_page(application_id: int):
    application = db.get_or_404(Application, application_id)
    student = application.student
    applications = (
        Application.query.filter_by(student_id=student.student_id)
        .order_by(Application.application_date.desc())
        .all()
    )
    scholarships = Scholarship.query.order_by(Scholarship.scholarship_name.asc()).all()
    return render_template(
        "student_details.html",
        student=student,
        applications=applications,
        focused_application=application,
        scholarships=scholarships,
    )


def _query_filtered_applications(args):
    """Build filtered and sorted Application query from request arguments."""
    student_name = (args.get("student_name") or "").strip()
    account_no = (args.get("account_no") or "").strip()
    mobile_number = (args.get("mobile_number") or "").strip()
    college_name = (args.get("college_name") or "").strip()
    course = (args.get("course") or "").strip()
    current_year = (args.get("current_year") or "").strip()
    community = (args.get("community") or "").strip()
    scholarship_filter = (args.get("scholarship") or "").strip()
    department = (args.get("department") or "").strip()
    location = (args.get("location") or "").strip()
    academic_year = (args.get("academic_year") or "").strip()
    status = (args.get("status") or "").strip()
    quick_search = (args.get("quick_search") or "").strip()

    sort_by = (args.get("sort_by") or "sr_no").strip()
    sort_dir = (args.get("sort_dir") or "asc").strip().lower()

    query = (
        Application.query.options(
            joinedload(Application.student).selectinload(Student.applications),
            joinedload(Application.scholarship),
            selectinload(Application.documents),
        )
        .join(
            Student, Application.student_id == Student.student_id
        ).outerjoin(
            Scholarship, Application.scholarship_id == Scholarship.scholarship_id
        )
    )

    if student_name:
        query = query.filter(Student.student_name.ilike(f"%{student_name}%"))

    if account_no:
        query = query.filter(Student.account_no.ilike(f"%{account_no}%"))

    if mobile_number:
        query = query.filter(Student.mobile_number.ilike(f"%{mobile_number}%"))

    if college_name:
        query = query.filter(Student.college_name.ilike(f"%{college_name}%"))

    if course:
        query = query.filter(Student.course.ilike(f"%{course}%"))

    if current_year:
        query = query.filter(Student.current_year.ilike(f"%{current_year}%"))

    if community:
        query = query.filter(Student.community.ilike(f"%{community}%"))

    if scholarship_filter:
        if scholarship_filter.isdigit():
            query = query.filter(Application.scholarship_id == int(scholarship_filter))
        else:
            query = query.filter(Scholarship.scholarship_name == scholarship_filter)

    if department:
        query = query.filter(
            or_(Student.department == department, Student.course == department)
        )

    if location:
        query = query.filter(Student.location == location)

    if academic_year:
        query = query.filter(Application.academic_year == academic_year)

    if status:
        query = query.filter(Application.application_status == status)

    if quick_search:
        q_pattern = f"%{quick_search}%"
        filters = [
            Student.student_name.ilike(q_pattern),
            Student.location.ilike(q_pattern),
            Student.college_name.ilike(q_pattern),
            Student.course.ilike(q_pattern),
            Student.current_year.ilike(q_pattern),
            Student.community.ilike(q_pattern),
            Student.bank_name.ilike(q_pattern),
            Student.bank_branch.ilike(q_pattern),
            Student.account_no.ilike(q_pattern),
            Student.ifsc_code.ilike(q_pattern),
            Student.mobile_number.ilike(q_pattern),
            Student.department.ilike(q_pattern),
            Scholarship.scholarship_name.ilike(q_pattern),
            Application.academic_year.ilike(q_pattern),
            Application.application_status.ilike(q_pattern),
        ]
        if quick_search.isdigit():
            filters.append(Application.sr_no == int(quick_search))
        query = query.filter(or_(*filters))

    sort_map = {
        "sr_no": Application.sr_no,
        "location": Student.location,
        "college_name": Student.college_name,
        "student_name": Student.student_name,
        "course": Student.course,
        "current_year": Student.current_year,
        "community": Student.community,
        "community_certificate_attached": Student.community_certificate_attached,
        "income": Student.income,
        "income_certificate_attached": Student.income_certificate_attached,
        "cgpa": Application.cgpa,
        "bank_name": Student.bank_name,
        "bank_branch": Student.bank_branch,
        "account_no": Student.account_no,
        "ifsc_code": Student.ifsc_code,
        "mobile_number": Student.mobile_number,
        "department": Student.department,
        "scholarship_name": Scholarship.scholarship_name,
        "academic_year": Application.academic_year,
        "application_status": Application.application_status,
        "application_date": Application.application_date,
    }
    sort_col = sort_map.get(sort_by, Application.sr_no)
    order_fn = asc if sort_dir == "asc" else desc

    return query.order_by(order_fn(sort_col), asc(Application.application_id)).all()


@applications_bp.route("/api/applications", methods=["GET"])
@login_required
def api_list_applications():
    applications = _query_filtered_applications(request.args)

    return jsonify(
        {
            "applications": [app_obj.to_dict() for app_obj in applications],
            "total_filtered": len(applications),
            "stats": get_dashboard_statistics(request.args.get("academic_year") or None),
        }
    )


@applications_bp.route(
    "/api/applications/<int:application_id>/approval", methods=["PATCH"]
)
@login_required
def api_decide_application_approval(application_id: int):
    if not isinstance(current_user._get_current_object(), Admin):
        return jsonify({"error": "Administrator access required."}), 403

    application = db.get_or_404(Application, application_id)
    payload = request.get_json(silent=True) or request.form.to_dict() or {}
    action = str(payload.get("action") or "").strip()
    approval_remarks = str(payload.get("admin_remarks") or "").strip()
    rejection_reason = str(payload.get("rejection_reason") or "").strip()

    status_by_action = {
        "approve": "Approved",
        "reject": "Rejected",
        "request_correction": "Correction Required",
    }
    if action not in status_by_action:
        return jsonify({"error": "Choose approve, reject, or request_correction."}), 400
    if len(approval_remarks) > 2000 or len(rejection_reason) > 2000:
        return jsonify({"error": "Approval remarks and rejection reason must be under 2000 characters."}), 400

    old_status = application.application_status
    application.application_status = status_by_action[action]
    application.approval_remarks = approval_remarks or None
    application.rejection_reason = rejection_reason or None
    if action == "reject":
        application.admin_remarks = rejection_reason or None
    elif action == "request_correction":
        application.admin_remarks = approval_remarks or None
    application.reviewed_by_admin_id = current_user.admin_id
    application.reviewed_by_admin_username = current_user.username
    application.reviewed_at = datetime.now(timezone.utc)
    record_change_history(
        section="edited_records",
        action=action,
        academic_year=application.academic_year,
        student_id=application.student_id,
        application_id=application.application_id,
        record_label=_application_record_label(application),
        field_or_target="Application Review Decision",
        previous_value=old_status,
        new_value=application.application_status,
        details=approval_remarks or rejection_reason or None,
        performed_by=current_user.username,
    )
    db.session.commit()

    return jsonify(
        {
            "message": f"{application.formatted_application_id} marked as {application.application_status}.",
            "application": application.to_dict(),
        }
    )


def _normalize_header(header: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (header or "").lower())


HEADER_TO_FIELD = {
    "srno": "sr_no",
    "slno": "sr_no",
    "sno": "sr_no",
    "location": "location",
    "college": "college_name",
    "collegename": "college_name",
    "studentname": "student_name",
    "name": "student_name",
    "course": "course",
    "degree": "course",
    "year": "current_year",
    "currentyear": "current_year",
    "community": "community",
    "communitycertificateattached": "community_certificate_attached",
    "communitycertifcateattached": "community_certificate_attached",
    "income": "income",
    "incomecertifcateattached": "income_certificate_attached",
    "incomecertificateattached": "income_certificate_attached",
    "percentagegradecgpa": "percentage_grade",
    "percentagecgpa": "percentage_grade",
    "cgpa": "percentage_grade",
    "percentage": "percentage_grade",
    "bankname": "bank_name",
    "banklocationbranch": "bank_branch",
    "banklocation": "bank_branch",
    "bankbranch": "bank_branch",
    "accountno": "account_no",
    "accountnumber": "account_no",
    "ifsccode": "ifsc_code",
    "ifsc": "ifsc_code",
    "mobilenumber": "mobile_number",
    "mobile": "mobile_number",
    "phone": "mobile_number",
    "department": "department",
    "scholarship": "scholarship_name",
    "scholarshipname": "scholarship_name",
    "academicyear": "academic_year",
    "status": "application_status",
}


def _read_tabular_rows(file_storage) -> tuple[list[dict], str | None]:
    """Parse an uploaded .csv or .xlsx file into a list of normalized field dicts."""
    filename = (file_storage.filename or "").lower()
    raw_rows: list[list] = []
    worksheet = None

    if filename.endswith(".csv"):
        raw_bytes = file_storage.read()
        text_content = None
        for enc in ("utf-8-sig", "utf-8", "latin-1"):
            try:
                text_content = raw_bytes.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text_content is None:
            return [], "Could not decode CSV file encoding."
        reader = csv.reader(io.StringIO(text_content))
        raw_rows = list(reader)
    elif filename.endswith(".xlsx"):
        try:
            wb = load_workbook(filename=io.BytesIO(file_storage.read()), data_only=True)
            ws = wb.active
            worksheet = ws
            raw_rows = [list(row) for row in ws.iter_rows(values_only=True)]
        except Exception as exc:
            return [], f"Invalid Excel (.xlsx) file: {exc}"
    else:
        return [], "Please upload a valid .csv or .xlsx file."

    if not raw_rows or len(raw_rows) < 2:
        return [], "The uploaded file must contain a header row and at least one student row."

    headers = [str(cell or "").strip() for cell in raw_rows[0]]
    mapped_keys = [HEADER_TO_FIELD.get(_normalize_header(h)) for h in headers]
    if not any(mapped_keys):
        return [], "No recognized column headers found in the uploaded file."

    parsed_rows: list[dict] = []
    for row_idx, values in enumerate(raw_rows[1:], start=2):
        if not any(v is not None and str(v).strip() != "" for v in values):
            continue
        row_dict: dict = {"_row_num": row_idx}
        for col_idx, field_key in enumerate(mapped_keys):
            if field_key and col_idx < len(values):
                val = values[col_idx]
                if (
                    filename.endswith(".xlsx")
                    and field_key == "percentage_grade"
                    and worksheet is not None
                ):
                    cell = worksheet.cell(row=row_idx, column=col_idx + 1)
                    if isinstance(cell.value, str) and "%" in cell.value:
                        match = re.fullmatch(
                            r"\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*%\s*",
                            cell.value,
                        )
                        if match:
                            val = format(Decimal(match.group(1)).normalize(), "f")
                    elif (
                        isinstance(cell.value, (int, float))
                        and not isinstance(cell.value, bool)
                        and "%" in cell.number_format
                    ):
                        val = format(
                            (Decimal(str(cell.value)) * 100).normalize(), "f"
                        )
                row_dict[field_key] = "" if val is None else str(val).strip()
        parsed_rows.append(row_dict)

    if not parsed_rows:
        return [], "No non-empty data rows were found in the uploaded file."
    return parsed_rows, None


@applications_bp.route("/api/applications/upload-csv", methods=["POST"])
@login_required
def api_upload_csv():
    file_obj = request.files.get("csv_file") or request.files.get("file")
    if not file_obj or not file_obj.filename:
        return jsonify({"error": "Please select a CSV or Excel (.xlsx) file to upload."}), 400

    filename = file_obj.filename.replace("\\", "/").rsplit("/", 1)[-1]
    year_match = re.fullmatch(r".+_(\d{4})\.(?:csv|xlsx)", filename, re.IGNORECASE)
    if not year_match:
        return (
            jsonify(
                {
                    "error": (
                        "The filename must end with _YYYY.csv (or _YYYY.xlsx), "
                        "for example scholarship_2026.csv."
                    )
                }
            ),
            400,
        )
    extracted_year = year_match.group(1)

    rows, parse_err = _read_tabular_rows(file_obj)
    if parse_err:
        return jsonify({"error": parse_err}), 400

    default_sch_id = (request.form.get("scholarship_id") or "").strip()
    default_scholarship = None
    if default_sch_id.isdigit():
        default_scholarship = db.session.get(Scholarship, int(default_sch_id))

    default_year = extracted_year
    default_status = (request.form.get("application_status") or "Pending").strip()
    if default_status not in ALLOWED_STATUSES:
        default_status = "Pending"

    scholarship_by_name = {
        s.scholarship_name.strip().lower(): s for s in Scholarship.query.all()
    }
    case_insensitive_student_keys = db.engine.dialect.name == "mysql"

    prepared_rows: list[tuple[tuple[str, str], dict, Scholarship | None, dict]] = []
    row_errors: list[str] = []

    for idx, row in enumerate(rows, start=1):
        row_num = row.get("_row_num", idx + 1)
        raw_sr_no = str(row.get("sr_no") or "").strip()
        try:
            sr_number = int(raw_sr_no)
        except ValueError:
            sr_number = 0
        row["sr_no"] = (
            str(sr_number)
            if 0 < sr_number <= 2_147_483_647
            else str(idx)
        )

        student_cleaned, _ = validate_student_data(row, strict=False)

        row_sch_name = (row.get("scholarship_name") or "").strip().lower()
        if row_sch_name:
            sch = scholarship_by_name.get(row_sch_name, default_scholarship)
        else:
            sch = default_scholarship
        row_status = row.get("application_status")
        effective_status = (
            row_status if row_status in ALLOWED_STATUSES else default_status
        )
        if has_missing_certificate(student_cleaned):
            effective_status = "Pending"

        app_payload = {
            "sr_no": row.get("sr_no"),
            "scholarship_id": sch.scholarship_id if sch else None,
            "academic_year": default_year,
            "application_date": date.today().isoformat(),
            "percentage_grade": row.get("percentage_grade") or "0",
            "application_status": effective_status,
        }
        app_cleaned, app_errs = validate_application_data(
            app_payload, enforce_grade_range=False
        )
        if app_errs:
            row_errors.append(f"Row {row_num}: {' '.join(app_errs)}")
            continue
        student_key = (
            student_cleaned["student_name"],
            student_cleaned["mobile_number"],
        )
        if case_insensitive_student_keys:
            student_key = tuple(value.casefold() for value in student_key)
        prepared_rows.append((student_key, student_cleaned, sch, app_cleaned))

    if row_errors:
        return jsonify({"error": row_errors[0], "errors": row_errors}), 400

    student_keys = list(dict.fromkeys(item[0] for item in prepared_rows))
    students_by_key: dict[tuple[str, str], Student] = {}
    for offset in range(0, len(student_keys), 400):
        batch = student_keys[offset : offset + 400]
        existing_students = (
            Student.query.options(lazyload(Student.applications))
            .filter(
                tuple_(Student.student_name, Student.mobile_number).in_(batch)
            )
            .order_by(Student.student_id.asc())
            .all()
        )
        for student in existing_students:
            student_key = (student.student_name, student.mobile_number)
            if case_insensitive_student_keys:
                student_key = tuple(value.casefold() for value in student_key)
            students_by_key.setdefault(student_key, student)

    student_ids_by_key = {
        key: student.student_id
        for key, student in students_by_key.items()
    }
    key_by_student_id = {
        student_id: key for key, student_id in student_ids_by_key.items()
    }
    application_pairs = list(
        dict.fromkeys(
            (student_ids_by_key[student_key], scholarship.scholarship_id)
            for student_key, _, scholarship, _ in prepared_rows
            if scholarship and student_key in student_ids_by_key
        )
    )
    applications_by_key: dict[tuple[tuple[str, str], int, str], Application] = {}
    for offset in range(0, len(application_pairs), 400):
        batch = application_pairs[offset : offset + 400]
        existing_applications = (
            Application.query.filter(
                Application.academic_year == default_year,
                tuple_(
                    Application.student_id, Application.scholarship_id
                ).in_(batch),
            )
            .order_by(Application.application_id.asc())
            .all()
        )
        for application in existing_applications:
            student_key = key_by_student_id.get(application.student_id)
            if student_key is not None and application.scholarship_id is not None:
                applications_by_key[
                    (
                        student_key,
                        application.scholarship_id,
                        application.academic_year,
                    )
                ] = application

    created_count = 0
    updated_count = 0
    imported_applications: list[Application] = []
    for student_key, student_cleaned, scholarship, app_cleaned in prepared_rows:
        student = students_by_key.get(student_key)
        if student:
            for field, val in student_cleaned.items():
                if val is not None:
                    setattr(student, field, val)
        else:
            student = Student(**student_cleaned)
            db.session.add(student)
            students_by_key[student_key] = student

        application_key = (
            (student_key, scholarship.scholarship_id, app_cleaned["academic_year"])
            if scholarship
            else None
        )
        existing_app = (
            applications_by_key.get(application_key)
            if application_key is not None
            else None
        )
        if existing_app:
            for field, val in app_cleaned.items():
                setattr(existing_app, field, val)
            updated_count += 1
            imported_applications.append(existing_app)
        else:
            application = Application(student=student, **app_cleaned)
            db.session.add(application)
            if application_key is not None:
                applications_by_key[application_key] = application
            imported_applications.append(application)
            created_count += 1

    db.session.flush()
    imported_application_ids = [
        application.application_id for application in imported_applications
    ]
    db.session.commit()
    session["latest_import_application_ids"] = imported_application_ids
    session["latest_uploaded_academic_year"] = default_year
    return jsonify(
        {
            "message": (
                f"Academic year {default_year} imported successfully: "
                f"{created_count} added, {updated_count} updated."
            ),
            "created_count": created_count,
            "updated_count": updated_count,
            "academic_year": default_year,
            "errors": [],
            "academic_years": get_available_academic_years(),
            "stats": get_dashboard_statistics(default_year),
        }
    )


@applications_bp.route("/api/applications/latest-import", methods=["GET"])
@login_required
def api_get_latest_import():
    application_ids = session.get("latest_import_application_ids", [])
    existing_count = sum(
        1
        for application_id in application_ids
        if db.session.get(Application, application_id) is not None
    )
    return jsonify(
        {
            "count": existing_count,
            "application_ids": application_ids,
        }
    )


@applications_bp.route("/api/applications/latest-import", methods=["DELETE"])
@login_required
def api_delete_latest_import():
    application_ids = session.get("latest_import_application_ids", [])
    if not application_ids:
        return jsonify({"error": "No imported records are available to delete."}), 404

    deleted_count = 0

    for application_id in application_ids:
        application = db.session.get(Application, application_id)
        if not application:
            continue
        _archive_application(application)
        deleted_count += 1

    db.session.commit()
    session.pop("latest_import_application_ids", None)

    return jsonify(
        {
            "message": (
                f"Moved {deleted_count} imported application record"
                f"{'' if deleted_count == 1 else 's'}"
                " to History."
            ),
            "deleted_count": deleted_count,
            "stats": get_dashboard_statistics(),
        }
    )


@applications_bp.route("/api/applications/by-year", methods=["DELETE"])
@login_required
def api_delete_applications_by_year():
    academic_year = (request.args.get("academic_year") or "").strip()
    if not academic_year:
        return jsonify({"error": "Select an academic year to delete its records."}), 400

    applications = Application.query.filter(
        Application.academic_year == academic_year
    ).all()
    if not applications:
        return jsonify(
            {"error": f"No application records found for academic year {academic_year}."}
        ), 404

    deleted_count = 0
    for application in applications:
        _archive_application(application)
        deleted_count += 1

    db.session.commit()
    session.pop("latest_import_application_ids", None)

    return jsonify(
        {
            "message": (
                f"Moved all {deleted_count} application record"
                f"{'' if deleted_count == 1 else 's'} for academic year {academic_year} to History."
            ),
            "deleted_count": deleted_count,
            "academic_year": academic_year,
            "stats": get_dashboard_statistics(academic_year),
        }
    )


@applications_bp.route("/api/applications/export-excel", methods=["GET"])
@login_required
def export_applications_excel():
    applications = _query_filtered_applications(request.args)
    wb = Workbook()
    ws = wb.active
    ws.title = "Student Scholarship Details"

    header_fill = PatternFill(start_color="002F5D", end_color="002F5D", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    ws.append(EXCEL_COLUMNS)
    for col_idx in range(1, len(EXCEL_COLUMNS) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font

    for idx, app_obj in enumerate(applications, start=1):
        st = app_obj.student
        ws.append(
            [
                app_obj.sr_no if app_obj.sr_no is not None else idx,
                st.location or "",
                st.college_name or "",
                st.student_name or "",
                st.course or st.degree or "",
                st.current_year or "",
                st.community or "",
                st.community_certificate_attached or "No",
                st.income or "",
                st.income_certificate_attached or "No",
                app_obj.percentage_grade
                or (f"{float(app_obj.cgpa):g}" if app_obj.cgpa is not None else ""),
                st.bank_name or "",
                st.bank_branch or "",
                st.account_no or "",
                st.ifsc_code or "",
                st.mobile_number or "",
            ]
        )

    for col in ws.columns:
        max_len = max((len(str(c.value or "")) for c in col), default=12)
        ws.column_dimensions[col[0].column_letter].width = min(max(max_len + 3, 12), 42)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    filename = (
        f"student_scholarship_details_{datetime.now(timezone.utc):%Y%m%d_%H%M%S}_"
        f"{uuid.uuid4().hex[:8]}.xlsx"
    )
    reports_folder = current_app.config["REPORTS_FOLDER"]
    os.makedirs(reports_folder, exist_ok=True)
    export_path = os.path.join(reports_folder, filename)
    with open(export_path, "wb") as export_file:
        export_file.write(buf.getvalue())

    report = ExportReport(
        filename=filename,
        record_count=len(applications),
        filters=request.args.to_dict(),
        created_by=current_user.username,
    )
    db.session.add(report)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        os.remove(export_path)
        raise

    return send_file(
        buf,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name="student_scholarship_details.xlsx",
    )


@applications_bp.route("/api/applications/csv-template", methods=["GET"])
@login_required
def download_csv_template():
    fmt = (request.args.get("format") or "csv").lower()
    sample_row = [
        1,
        "Bengaluru",
        "National Institute of Technology & Sciences",
        "Aarav Sharma",
        "B.Tech CSE",
        "3rd Year",
        "General",
        "No",
        "4,50,000",
        "Yes",
        "9.24",
        "State Bank of India",
        "Indiranagar, Bengaluru",
        "304810294811",
        "SBIN0003301",
        "9845123401",
    ]
    if fmt == "xlsx":
        wb = Workbook()
        ws = wb.active
        ws.title = "Template"
        ws.append(EXCEL_COLUMNS)
        ws.append(sample_row)
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        return send_file(
            buf,
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            as_attachment=True,
            download_name="student_scholarship_template.xlsx",
        )

    csv_buf = io.StringIO()
    writer = csv.writer(csv_buf)
    writer.writerow(EXCEL_COLUMNS)
    writer.writerow(sample_row)
    return Response(
        csv_buf.getvalue(),
        mimetype="text/csv",
        headers={
            "Content-Disposition": "attachment; filename=student_scholarship_template.csv"
        },
    )


@applications_bp.route("/api/applications/<int:application_id>", methods=["GET"])
@login_required
def api_get_application(application_id: int):
    application = db.get_or_404(Application, application_id)
    return jsonify({"application": application.to_dict()})


@applications_bp.route("/api/applications", methods=["POST"])
@login_required
def api_create_application():
    payload = request.form.to_dict() if request.form else (request.get_json(silent=True) or {})
    student_mode = (payload.get("student_mode") or "").strip().lower()
    raw_student_id = payload.get("student_id")

    student = None
    created_new_student = False

    if student_mode == "existing" or (raw_student_id and student_mode != "new"):
        try:
            sid = int(raw_student_id)
        except (TypeError, ValueError):
            return jsonify({"error": "Please select a valid student."}), 400
        student = db.session.get(Student, sid)
        if not student:
            return jsonify({"error": "Selected student was not found."}), 404
    else:
        student_cleaned, student_errors = validate_student_data(payload)
        if student_errors:
            return (
                jsonify({"error": " ".join(student_errors), "errors": student_errors}),
                400,
            )
        if student_cleaned["register_number"]:
            existing_student = Student.query.filter_by(
                register_number=student_cleaned["register_number"]
            ).first()
            if existing_student:
                return (
                    jsonify(
                        {
                            "error": f"Student with register number '{student_cleaned['register_number']}' already exists. Select them from existing students instead."
                        }
                    ),
                    409,
                )

        photo_path = None
        if "photo" in request.files and request.files["photo"].filename:
            photo_path, photo_err = save_uploaded_file(
                request.files["photo"],
                "photos",
                "student",
                current_app.config["ALLOWED_PHOTO_EXTENSIONS"],
            )
            if photo_err:
                return jsonify({"error": photo_err}), 400

        student = Student(**student_cleaned, photo_path=photo_path)
        db.session.add(student)
        db.session.flush()
        created_new_student = True

    if not payload.get("academic_year"):
        payload["academic_year"] = "I"

    app_cleaned, app_errors = validate_application_data(payload)
    if app_errors:
        if created_new_student:
            db.session.rollback()
        return jsonify({"error": " ".join(app_errors), "errors": app_errors}), 400

    if app_cleaned["application_status"] == "Rejected" and not is_truthy_flag(
        payload.get("manual_reject_confirmed")
    ):
        app_cleaned["application_status"] = "Pending"

    if has_missing_certificate(student):
        app_cleaned["application_status"] = "Pending"

    scholarship = (
        db.session.get(Scholarship, app_cleaned["scholarship_id"])
        if app_cleaned["scholarship_id"] is not None
        else None
    )
    if app_cleaned["scholarship_id"] is not None and not scholarship:
        if created_new_student:
            db.session.rollback()
        return jsonify({"error": "Selected scholarship scheme does not exist."}), 404

    if scholarship:
        duplicate = Application.query.filter_by(
            student_id=student.student_id,
            scholarship_id=scholarship.scholarship_id,
            academic_year=app_cleaned["academic_year"],
        ).first()
        if duplicate:
            if created_new_student:
                db.session.rollback()
            return (
                jsonify(
                    {
                        "error": f"Duplicate application prevented: {student.student_name} has already applied for '{scholarship.scholarship_name}' in {app_cleaned['academic_year']}."
                    }
                ),
                409,
            )

    application = Application(student_id=student.student_id, **app_cleaned)
    db.session.add(application)
    db.session.flush()

    saved_docs, doc_err = _save_application_documents(application)
    if doc_err:
        db.session.rollback()
        for d in saved_docs:
            delete_upload_file(d.document_path)
        return jsonify({"error": doc_err}), 400

    db.session.commit()
    return (
        jsonify(
            {
                "message": f"Application {application.formatted_application_id} created successfully.",
                "application": application.to_dict(),
                "stats": get_dashboard_statistics(),
            }
        ),
        201,
    )


@applications_bp.route("/api/applications/<int:application_id>", methods=["PUT"])
@login_required
def api_update_application(application_id: int):
    application = db.get_or_404(Application, application_id)
    student = application.student
    payload = request.form.to_dict() if request.form else (request.get_json(silent=True) or {})

    # Validate and update student fields if provided in the edit payload
    if "student_name" in payload or "mobile_number" in payload or "college_name" in payload:
        student_cleaned, student_errors = validate_student_data(payload)
        if student_errors:
            return (
                jsonify({"error": " ".join(student_errors), "errors": student_errors}),
                400,
            )
        if student_cleaned["register_number"]:
            reg_conflict = Student.query.filter(
                Student.register_number == student_cleaned["register_number"],
                Student.student_id != student.student_id,
            ).first()
            if reg_conflict:
                return (
                    jsonify(
                        {
                            "error": f"Register number '{student_cleaned['register_number']}' belongs to another student."
                        }
                    ),
                    409,
                )

        verification_flags = student_verification_flags(student, application.academic_year)
        student_label = f"{student.student_name} (Student #{student.student_id})"

        if "photo" in request.files and request.files["photo"].filename:
            new_photo, photo_err = save_uploaded_file(
                request.files["photo"],
                "photos",
                "student",
                current_app.config["ALLOWED_PHOTO_EXTENSIONS"],
            )
            if photo_err:
                return jsonify({"error": photo_err}), 400
            old_photo = student.photo_path
            if old_photo:
                delete_upload_file(old_photo)
            student.photo_path = new_photo
            record_change_history(
                section="edited_records",
                action="edited",
                academic_year=application.academic_year,
                student_id=student.student_id,
                application_id=application.application_id,
                record_label=_application_record_label(application),
                field_or_target="Student Photo",
                previous_value="Existing photo" if old_photo else "None",
                new_value="Updated photo",
                performed_by=current_user.username,
            )

        for field, value in student_cleaned.items():
            previous_value = getattr(student, field)
            add_student_correction_history(
                student.student_id,
                field,
                previous_value,
                value,
                current_user.username,
            )
            if previous_value != value:
                field_label = field.replace("_", " ").title()
                record_change_history(
                    section="edited_records",
                    action="edited",
                    academic_year=application.academic_year,
                    student_id=student.student_id,
                    application_id=application.application_id,
                    record_label=_application_record_label(application),
                    field_or_target=field_label,
                    previous_value=previous_value,
                    new_value=value,
                    performed_by=current_user.username,
                    field_name=field,
                )
                if verification_flags["needs_review"]:
                    record_change_history(
                        section="needs_review",
                        action="corrected",
                        academic_year=application.academic_year,
                        student_id=student.student_id,
                        record_label=student_label,
                        field_or_target=field_label,
                        previous_value=previous_value,
                        new_value=value,
                        performed_by=current_user.username,
                        field_name=field,
                    )
                if verification_flags["duplicate"]:
                    record_change_history(
                        section="duplicates",
                        action="corrected",
                        academic_year=application.academic_year,
                        student_id=student.student_id,
                        record_label=student_label,
                        field_or_target=field_label,
                        previous_value=previous_value,
                        new_value=value,
                        performed_by=current_user.username,
                        field_name=field,
                    )
            setattr(student, field, value)

    if "scholarship_id" not in payload:
        payload["scholarship_id"] = (
            "" if application.scholarship_id is None else str(application.scholarship_id)
        )
    if not payload.get("academic_year"):
        payload["academic_year"] = application.academic_year

    app_cleaned, app_errors = validate_application_data(payload)
    if app_errors:
        db.session.rollback()
        return jsonify({"error": " ".join(app_errors), "errors": app_errors}), 400

    if (
        app_cleaned["application_status"] == "Rejected"
        and application.application_status != "Rejected"
        and not is_truthy_flag(payload.get("manual_reject_confirmed"))
    ):
        db.session.rollback()
        return (
            jsonify(
                {
                    "error": "Manual administrator permission is required to reject an application."
                }
            ),
            400,
        )

    if has_missing_certificate(student) and app_cleaned["application_status"] != "Rejected":
        app_cleaned["application_status"] = "Pending"

    scholarship = (
        db.session.get(Scholarship, app_cleaned["scholarship_id"])
        if app_cleaned["scholarship_id"] is not None
        else None
    )
    if app_cleaned["scholarship_id"] is not None and not scholarship:
        db.session.rollback()
        return jsonify({"error": "Selected scholarship scheme does not exist."}), 404

    if scholarship:
        duplicate = Application.query.filter(
            Application.student_id == student.student_id,
            Application.scholarship_id == scholarship.scholarship_id,
            Application.academic_year == app_cleaned["academic_year"],
            Application.application_id != application.application_id,
        ).first()
        if duplicate:
            db.session.rollback()
            return (
                jsonify(
                    {
                        "error": f"Another application already exists for {student.student_name}, '{scholarship.scholarship_name}', and {app_cleaned['academic_year']}."
                    }
                ),
                409,
            )

    app_label = _application_record_label(application)
    old_scholarship_name = (
        application.scholarship.scholarship_name
        if application.scholarship
        else "Unassigned"
    )
    new_scholarship_name = (
        scholarship.scholarship_name if scholarship else "Unassigned"
    )
    app_field_labels = {
        "sr_no": "Sr. No.",
        "scholarship_id": "Scholarship Scheme",
        "academic_year": "Academic Year",
        "application_date": "Application Date",
        "scholarship_amount": "Scholarship Amount",
        "cgpa": "CGPA",
        "percentage_grade": "Percentage / Grade",
        "application_status": "Application Status",
        "admin_remarks": "Admin Remarks",
    }
    for field, value in app_cleaned.items():
        old_value = getattr(application, field)
        if field == "scholarship_id":
            if old_value != value:
                record_change_history(
                    section="edited_records",
                    action="edited",
                    academic_year=app_cleaned["academic_year"],
                    student_id=student.student_id,
                    application_id=application.application_id,
                    record_label=app_label,
                    field_or_target="Scholarship Scheme",
                    previous_value=old_scholarship_name,
                    new_value=new_scholarship_name,
                    performed_by=current_user.username,
                )
        elif old_value != value:
            record_change_history(
                section="edited_records",
                action="edited",
                academic_year=app_cleaned["academic_year"],
                student_id=student.student_id,
                application_id=application.application_id,
                record_label=app_label,
                field_or_target=app_field_labels.get(
                    field, field.replace("_", " ").title()
                ),
                previous_value=old_value,
                new_value=value,
                performed_by=current_user.username,
            )
        setattr(application, field, value)

    saved_docs, doc_err = _save_application_documents(application)
    if doc_err:
        db.session.rollback()
        for d in saved_docs:
            delete_upload_file(d.document_path)
        return jsonify({"error": doc_err}), 400

    for doc in saved_docs:
        record_change_history(
            section="edited_records",
            action="document_uploaded",
            academic_year=application.academic_year,
            student_id=student.student_id,
            application_id=application.application_id,
            record_label=app_label,
            field_or_target=f"Document: {doc.document_name}",
            previous_value="None",
            new_value="Uploaded",
            performed_by=current_user.username,
        )

    db.session.commit()
    return jsonify(
        {
            "message": f"Application {application.formatted_application_id} updated successfully.",
            "application": application.to_dict(),
            "stats": get_dashboard_statistics(),
        }
    )


@applications_bp.route("/api/applications/<int:application_id>/status", methods=["PATCH"])
@login_required
def api_update_application_status(application_id: int):
    application = db.get_or_404(Application, application_id)
    payload = request.get_json(silent=True) or request.form.to_dict() or {}

    status = str(payload.get("application_status", "") or "").strip()
    if status not in ALLOWED_STATUSES:
        return (
            jsonify({"error": "Status must be Pending, Approved, Rejected, or Correction Required."}),
            400,
        )

    if status == "Rejected" and not is_truthy_flag(
        payload.get("manual_reject_confirmed")
    ):
        return (
            jsonify(
                {
                    "error": "Manual administrator permission is required to reject an application."
                }
            ),
            400,
        )

    remarks = str(payload.get("admin_remarks", "") or "").strip()
    if status in ("Pending", "Rejected") and len(remarks) > 2000:
        return jsonify({"error": "Remarks must be under 2000 characters."}), 400

    old_status = application.application_status
    old_remarks = application.admin_remarks or ""
    application.application_status = status
    if "admin_remarks" in payload:
        application.admin_remarks = remarks or None

    app_label = _application_record_label(application)
    if old_status != status:
        record_change_history(
            section="edited_records",
            action="status_updated",
            academic_year=application.academic_year,
            student_id=application.student_id,
            application_id=application.application_id,
            record_label=app_label,
            field_or_target="Application Status",
            previous_value=old_status,
            new_value=status,
            details=remarks or None,
            performed_by=current_user.username,
        )
    elif "admin_remarks" in payload and old_remarks != (application.admin_remarks or ""):
        record_change_history(
            section="edited_records",
            action="edited",
            academic_year=application.academic_year,
            student_id=application.student_id,
            application_id=application.application_id,
            record_label=app_label,
            field_or_target="Admin Remarks",
            previous_value=old_remarks or None,
            new_value=application.admin_remarks,
            performed_by=current_user.username,
        )

    db.session.commit()
    return jsonify(
        {
            "message": f"Application {application.formatted_application_id} marked as {status}.",
            "application": application.to_dict(),
            "stats": get_dashboard_statistics(),
        }
    )


@applications_bp.route("/api/applications/bulk", methods=["POST"])
@login_required
def api_bulk_applications():
    payload = request.get_json(silent=True) or {}
    action = str(payload.get("action") or "").strip()
    application_ids = payload.get("application_ids") or []

    if action != "delete":
        return jsonify({"error": "Only delete is supported for bulk application actions."}), 400
    if not isinstance(application_ids, list):
        return jsonify({"error": "application_ids must be a list."}), 400

    normalized_ids = []
    for value in application_ids:
        try:
            application_id = int(value)
        except (TypeError, ValueError):
            continue
        if application_id not in normalized_ids:
            normalized_ids.append(application_id)

    if not normalized_ids:
        return jsonify({"error": "Select at least one application."}), 400

    applications = (
        Application.query.filter(Application.application_id.in_(normalized_ids)).all()
    )
    if not applications:
        return jsonify({"error": "No selected applications were found."}), 404

    deleted_count = 0
    for application in applications:
        deleted_count += 1
        _archive_application(application)
    db.session.commit()
    return jsonify(
        {
            "message": f"Moved {deleted_count} application record{'s' if deleted_count != 1 else ''} to History.",
            "deleted_count": deleted_count,
            "stats": get_dashboard_statistics(),
        }
    )


@applications_bp.route("/api/applications/<int:application_id>", methods=["DELETE"])
@login_required
def api_delete_application(application_id: int):
    application = db.get_or_404(Application, application_id)
    formatted_id = application.formatted_application_id

    _archive_application(application)
    db.session.commit()
    return jsonify(
        {
            "message": f"Application {formatted_id} moved to History.",
            "stats": get_dashboard_statistics(),
        }
    )


@applications_bp.route(
    "/api/deleted-applications/<int:deleted_record_id>/restore", methods=["POST"]
)
@login_required
def api_restore_deleted_application(deleted_record_id: int):
    deleted_record = db.get_or_404(DeletedApplication, deleted_record_id)
    snapshot = deleted_record.snapshot
    student_id = snapshot["student_id"]
    if not db.session.get(Student, student_id):
        return (
            jsonify(
                {
                    "error": "The student record no longer exists, so this application cannot be restored."
                }
            ),
            409,
        )

    scholarship_id = snapshot.get("scholarship_id")
    if scholarship_id is not None:
        if not db.session.get(Scholarship, scholarship_id):
            return (
                jsonify(
                    {
                        "error": "The scholarship scheme no longer exists, so this application cannot be restored."
                    }
                ),
                409,
            )
        duplicate = Application.query.filter_by(
            student_id=student_id,
            scholarship_id=scholarship_id,
            academic_year=snapshot["academic_year"],
        ).first()
        if duplicate:
            return (
                jsonify(
                    {
                        "error": "An active application already exists for this student, scholarship, and academic year."
                    }
                ),
                409,
            )

    application = Application(
        sr_no=snapshot.get("sr_no"),
        student_id=student_id,
        scholarship_id=scholarship_id,
        academic_year=snapshot["academic_year"],
        application_date=date.fromisoformat(snapshot["application_date"]),
        scholarship_amount=snapshot.get("scholarship_amount"),
        cgpa=snapshot.get("cgpa") or 0,
        percentage_grade=snapshot.get("percentage_grade"),
        application_status=snapshot["application_status"],
        admin_remarks=snapshot.get("admin_remarks") or None,
        approval_remarks=snapshot.get("approval_remarks") or None,
        rejection_reason=snapshot.get("rejection_reason") or None,
        reviewed_by_admin_id=snapshot.get("reviewed_by_admin_id"),
        reviewed_by_admin_username=snapshot.get("reviewed_by_admin_username") or None,
        reviewed_at=(
            datetime.fromisoformat(snapshot["reviewed_at"])
            if snapshot.get("reviewed_at")
            else None
        ),
    )
    try:
        db.session.add(application)
        db.session.flush()

        for doc in snapshot.get("documents", []):
            db.session.add(
                Document(
                    application_id=application.application_id,
                    document_name=doc["document_name"],
                    document_path=doc["document_path"],
                    upload_date=(
                        datetime.fromisoformat(doc["upload_date"])
                        if doc.get("upload_date")
                        else datetime.now(timezone.utc)
                    ),
                )
            )
        db.session.delete(deleted_record)
        student_obj = db.session.get(Student, student_id)
        restored_student_name = (
            student_obj.student_name if student_obj else "Unknown Student"
        )
        record_change_history(
            section="deleted_records",
            action="restored",
            academic_year=application.academic_year,
            student_id=student_id,
            application_id=application.application_id,
            record_label=f"{application.formatted_application_id} — {restored_student_name}",
            field_or_target="Application Restored",
            previous_value="Deleted",
            new_value=application.application_status,
            details=(
                f"Restored from deleted archive #{deleted_record_id} "
                f"(originally APP-{deleted_record.original_application_id:04d})."
            ),
            performed_by=current_user.username,
        )
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return (
            jsonify(
                {
                    "error": "This application conflicts with an active record and could not be restored."
                }
            ),
            409,
        )

    return jsonify(
        {
            "message": f"Application {application.formatted_application_id} restored successfully.",
            "application": application.to_dict(),
        }
    )


@applications_bp.route("/api/applications/<int:application_id>/documents", methods=["POST"])
@login_required
def api_upload_document(application_id: int):
    application = db.get_or_404(Application, application_id)
    file_obj = request.files.get("document_file")
    doc_name = str(request.form.get("document_name", "") or "").strip()

    if not doc_name:
        return jsonify({"error": "Document Type / Name is required."}), 400
    if not file_obj or not file_obj.filename:
        return jsonify({"error": "Please choose a document file to upload."}), 400

    rel_path, err = save_uploaded_file(
        file_obj,
        "documents",
        f"app{application.application_id}",
        current_app.config["ALLOWED_DOCUMENT_EXTENSIONS"],
    )
    if err:
        return jsonify({"error": err}), 400

    doc = Document(
        application_id=application.application_id,
        document_name=doc_name[:120],
        document_path=rel_path,
    )
    db.session.add(doc)
    record_change_history(
        section="edited_records",
        action="document_uploaded",
        academic_year=application.academic_year,
        student_id=application.student_id,
        application_id=application.application_id,
        record_label=_application_record_label(application),
        field_or_target=f"Document: {doc.document_name}",
        previous_value="None",
        new_value="Uploaded",
        performed_by=current_user.username,
    )
    db.session.commit()
    return (
        jsonify(
            {
                "message": f"Document '{doc.document_name}' uploaded successfully.",
                "document": doc.to_dict(),
            }
        ),
        201,
    )


@applications_bp.route("/documents/<int:document_id>/view")
@login_required
def view_document(document_id: int):
    doc = db.get_or_404(Document, document_id)
    abs_path = safe_resolve_upload(doc.document_path)
    if not abs_path or not os.path.isfile(abs_path):
        return jsonify({"error": "Document file not found on server."}), 404
    return send_file(abs_path, as_attachment=False)


@applications_bp.route("/documents/<int:document_id>/download")
@login_required
def download_document(document_id: int):
    doc = db.get_or_404(Document, document_id)
    abs_path = safe_resolve_upload(doc.document_path)
    if not abs_path or not os.path.isfile(abs_path):
        return jsonify({"error": "Document file not found on server."}), 404

    ext = os.path.splitext(abs_path)[1]
    safe_base = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in doc.document_name)
    download_name = f"APP-{doc.application_id:04d}_{safe_base}{ext}"
    return send_file(abs_path, as_attachment=True, download_name=download_name)


@applications_bp.route("/api/documents/<int:document_id>", methods=["DELETE"])
@login_required
def api_delete_document(document_id: int):
    doc = db.get_or_404(Document, document_id)
    application = doc.application
    record_change_history(
        section="edited_records",
        action="document_deleted",
        academic_year=application.academic_year if application else None,
        student_id=application.student_id if application else None,
        application_id=doc.application_id,
        record_label=(
            _application_record_label(application)
            if application
            else f"APP-{doc.application_id:04d}"
        ),
        field_or_target=f"Document: {doc.document_name}",
        previous_value="Attached",
        new_value="Removed",
        performed_by=current_user.username,
    )
    delete_upload_file(doc.document_path)
    db.session.delete(doc)
    db.session.commit()
    return jsonify({"message": "Document removed successfully."})
