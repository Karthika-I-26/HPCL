import csv
import io
import os
from collections import defaultdict
from datetime import datetime, timezone

from flask import (
    Blueprint,
    Response,
    current_app,
    render_template,
    request,
    send_file,
    send_from_directory,
)
from flask_login import login_required
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from sqlalchemy import func, or_

from models import Application, ExportReport, Student, db
from routes.helpers import get_current_academic_year

reports_bp = Blueprint("reports", __name__)

REPORT_TYPES = {
    "college": ("College-wise Student Report", "college_name", "College"),
    "location": ("Location-wise Student Report", "location", "Location / PIN Code"),
    "course": ("Course-wise Student Report", "course", "Course"),
    "community": ("Community-wise Student Report", "community", "Community"),
    "income_certificate": (
        "Income Certificate Status Report",
        "income_certificate_attached",
        "Income Certificate Status",
    ),
    "community_certificate": (
        "Community Certificate Status Report",
        "community_certificate_attached",
        "Community Certificate Status",
    ),
    "complete": ("Complete Student Report", None, None),
}

REPORT_COLUMNS = [
    ("Sr.No.", "sr_no"),
    ("Student Name", "student_name"),
    ("College", "college_name"),
    ("Course", "course"),
    ("Location / PIN Code", "location"),
    ("Community", "community"),
    ("Income Certificate", "income_certificate_attached"),
    ("Community Certificate", "community_certificate_attached"),
    ("Bank Name", "bank_name"),
    ("Account Number", "account_no"),
    ("IFSC Code", "ifsc_code"),
]


def _certificate_report_status(student, academic_year=None):
    applications = [
        application
        for application in student.applications
        if academic_year is None or application.academic_year == academic_year
    ]
    if any(
        application.application_status == "Approved" for application in applications
    ):
        return "Verified"
    return "Pending"


def _report_value(student, field, academic_year=None):
    if field == "course":
        return student.course or student.degree or ""
    if field in {"income_certificate_attached", "community_certificate_attached"}:
        return _certificate_report_status(student, academic_year)
    return getattr(student, field) or ""


def _report_filters():
    academic_year = request.args.get("academic_year")
    return {
        "report_type": request.args.get("report_type", "complete").strip(),
        "keyword": request.args.get("keyword", "").strip(),
        "college": request.args.get("college", "").strip(),
        "course": request.args.get("course", "").strip(),
        "location": request.args.get("location", "").strip(),
        "academic_year": (
            academic_year.strip() or None
            if academic_year is not None
            else get_current_academic_year()
        ),
    }


def _matching_students(filters):
    query = Student.query
    if filters["academic_year"]:
        query = query.filter(
            Student.applications.any(
                Application.academic_year == filters["academic_year"]
            )
        )
    if filters["keyword"]:
        pattern = f"%{filters['keyword']}%"
        query = query.filter(
            or_(
                Student.student_name.ilike(pattern),
                Student.college_name.ilike(pattern),
                Student.ifsc_code.ilike(pattern),
                Student.bank_name.ilike(pattern),
                Student.account_no.ilike(pattern),
            )
        )
    if filters["college"]:
        query = query.filter(Student.college_name == filters["college"])
    if filters["course"]:
        query = query.filter(func.coalesce(Student.course, Student.degree) == filters["course"])
    if filters["location"]:
        query = query.filter(Student.location == filters["location"])

    return query.order_by(Student.student_name.asc()).all()


def _student_report_data(filters):
    report_type = filters["report_type"]
    if report_type not in REPORT_TYPES:
        report_type = "complete"
        filters["report_type"] = report_type

    title, group_attribute, group_label = REPORT_TYPES[report_type]
    students = _matching_students(filters)
    certificate_statuses = {
        student.student_id: {
            "income_certificate_attached": _certificate_report_status(
                student, filters["academic_year"]
            ),
            "community_certificate_attached": _certificate_report_status(
                student, filters["academic_year"]
            ),
        }
        for student in students
    }
    if report_type == "income_certificate":
        students.sort(
            key=lambda student: certificate_statuses[student.student_id][
                "income_certificate_attached"
            ].casefold()
        )
    elif report_type == "community_certificate":
        students.sort(
            key=lambda student: certificate_statuses[student.student_id][
                "community_certificate_attached"
            ].casefold()
        )
    serial_numbers = {}
    for fallback_number, student in enumerate(students, start=1):
        uploaded_applications = [
            application
            for application in student.applications
            if application.sr_no is not None
            and (
                filters["academic_year"] is None
                or application.academic_year == filters["academic_year"]
            )
        ]
        latest_uploaded_application = max(
            uploaded_applications,
            key=lambda application: application.application_id,
            default=None,
        )
        serial_numbers[student.student_id] = (
            latest_uploaded_application.sr_no
            if latest_uploaded_application
            else fallback_number
        )

    groups = defaultdict(list)
    for student in students:
        if group_attribute:
            group_value = getattr(student, group_attribute, None)
            if group_attribute == "course":
                group_value = group_value or student.degree
            if group_attribute.endswith("_certificate_attached"):
                group_value = certificate_statuses[student.student_id][group_attribute]
            group_value = group_value or "Not specified"
        else:
            group_value = "All students"
        groups[group_value].append(student)

    return {
        "title": title,
        "group_label": group_label,
        "groups": sorted(groups.items(), key=lambda item: item[0].casefold()),
        "students": students,
        "certificate_statuses": certificate_statuses,
        "serial_numbers": serial_numbers,
    }


def _distinct_values(column, academic_year=None):
    query = db.session.query(column).filter(column.isnot(None), column != "")
    if academic_year:
        query = query.filter(
            Student.applications.any(Application.academic_year == academic_year)
        )
    return [
        value
        for (value,) in query.distinct().order_by(column.asc()).all()
    ]


@reports_bp.route("/reports")
@login_required
def index():
    filters = _report_filters()
    report = _student_report_data(filters)
    exports = ExportReport.query.order_by(ExportReport.created_at.desc()).all()
    return render_template(
        "reports.html",
        filters=filters,
        report=report,
        total=len(report["students"]),
        colleges=_distinct_values(Student.college_name, filters["academic_year"]),
        courses=_distinct_values(
            func.coalesce(Student.course, Student.degree), filters["academic_year"]
        ),
        locations=_distinct_values(Student.location, filters["academic_year"]),
        report_types=REPORT_TYPES,
        exports=exports,
    )


@reports_bp.route("/reports/export/<export_format>")
@login_required
def export_report(export_format: str):
    if export_format not in {"csv", "xlsx"}:
        return "Unsupported report export format.", 404

    filters = _report_filters()
    report = _student_report_data(filters)
    rows = [
        [
            report["serial_numbers"][student.student_id]
            if field == "sr_no"
            else _report_value(student, field, filters["academic_year"])
            for _, field in REPORT_COLUMNS
        ]
        for student in report["students"]
    ]
    headers = [label for label, _ in REPORT_COLUMNS]
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filename = f"scholarship_report_{timestamp}.{export_format}"

    if export_format == "csv":
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(headers)
        writer.writerows(rows)
        return Response(
            "\ufeff" + output.getvalue(),
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Scholarship Report"
    sheet.append(headers)
    for cell in sheet[1]:
        cell.fill = PatternFill(fill_type="solid", fgColor="002F5D")
        cell.font = Font(color="FFFFFF", bold=True)
    for row in rows:
        sheet.append(row)
    for column in sheet.columns:
        width = max((len(str(cell.value or "")) for cell in column), default=12)
        sheet.column_dimensions[column[0].column_letter].width = min(max(width + 2, 12), 42)

    output = io.BytesIO()
    workbook.save(output)
    output.seek(0)
    return send_file(
        output,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=filename,
    )


@reports_bp.route("/reports/exports/<int:report_id>/download")
@login_required
def download_export(report_id: int):
    report = db.get_or_404(ExportReport, report_id)
    report_path = os.path.join(current_app.config["REPORTS_FOLDER"], report.filename)
    if not os.path.isfile(report_path):
        return "The saved export file is missing.", 404
    return send_from_directory(
        current_app.config["REPORTS_FOLDER"],
        report.filename,
        as_attachment=True,
        download_name=report.filename,
    )
