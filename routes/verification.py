import re
from collections import defaultdict
from datetime import timezone

from flask import Blueprint, jsonify, render_template, request
from flask_login import current_user, login_required
from sqlalchemy import case, func

from models import Application, Student, VerificationHistory, db
from routes.helpers import get_current_academic_year

verification_bp = Blueprint("verification", __name__)

ISSUES = {
    "missing_name": "Missing Student Name",
    "missing_college": "Missing College Name",
    "missing_account": "Missing Bank Account Number",
    "missing_ifsc": "Missing IFSC Code",
    "invalid_ifsc": "Invalid IFSC Code",
    "missing_mobile": "Missing Mobile Number",
    "invalid_mobile": "Invalid Mobile Number",
    "missing_course": "Missing Course",
    "missing_location": "Missing Location",
    "invalid_pin": "Invalid PIN Code",
    "duplicate": "Duplicate Student Record",
    "community_certificate_no": "Community Certificate Not Attached",
    "community_certificate_missing": "Community Certificate Status Missing",
    "community_certificate_invalid": "Invalid Community Certificate Status",
}

FILTERS = [
    ("all", "All", ()),
    ("valid", "Valid", ()),
    ("needs_review", "Needs Review", ()),
    ("missing_name", "Missing Name", ("missing_name",)),
    ("missing_college", "Missing College", ("missing_college",)),
    ("missing_account", "Missing Account", ("missing_account",)),
    ("invalid_ifsc", "Invalid IFSC", ("invalid_ifsc",)),
    ("invalid_mobile", "Invalid Mobile", ("invalid_mobile",)),
    ("missing_course", "Missing Course", ("missing_course",)),
    ("missing_location", "Missing Location", ("missing_location",)),
    ("duplicates", "Duplicates", ("duplicate",)),
    (
        "no_community_cert",
        "No Community Cert",
        ("community_certificate_no", "community_certificate_missing"),
    ),
    ("missing_ifsc", "Missing IFSC", ("missing_ifsc",)),
    ("missing_mobile", "Missing Mobile", ("missing_mobile",)),
    ("invalid_pin", "Invalid PIN", ("invalid_pin",)),
]

FILTER_KEYS = {key for key, _, _ in FILTERS}
IFSC_PATTERN = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
PIN_PATTERN = re.compile(r"^[1-9][0-9]{5}$")


def _text(value):
    return str(value or "").strip()


def _certificate_issue(value, prefix):
    normalized = _text(value).casefold()
    if normalized in {"yes", "y", "true", "1"}:
        return None
    if normalized in {"no", "n", "false", "0"}:
        return f"{prefix}_no"
    if not normalized:
        return f"{prefix}_missing"
    return f"{prefix}_invalid"


def _normalized_mobile(value):
    digits = re.sub(r"\D", "", _text(value))
    if len(digits) == 12 and digits.startswith("91"):
        return digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        return digits[1:]
    return digits


def _student_issues(student):
    found = []
    if not _text(student.student_name):
        found.append("missing_name")
    if not _text(student.college_name):
        found.append("missing_college")
    if not _text(student.account_no):
        found.append("missing_account")

    ifsc = _text(student.ifsc_code).upper()
    if not ifsc:
        found.append("missing_ifsc")
    elif not IFSC_PATTERN.fullmatch(ifsc):
        found.append("invalid_ifsc")

    mobile = _text(student.mobile_number)
    if not mobile:
        found.append("missing_mobile")
    else:
        normalized_mobile = _normalized_mobile(mobile)
        if (
            len(normalized_mobile) != 10
            or normalized_mobile[0] not in "6789"
            or not normalized_mobile.isdigit()
        ):
            found.append("invalid_mobile")

    if not any(_text(value) for value in (student.course, student.degree, student.department)):
        found.append("missing_course")

    location = _text(student.location)
    if not location:
        found.append("missing_location")
    elif location.isdigit() and not PIN_PATTERN.fullmatch(location):
        found.append("invalid_pin")

    for field, prefix in (
        ("community_certificate_attached", "community_certificate"),
    ):
        issue = _certificate_issue(getattr(student, field), prefix)
        if issue:
            found.append(issue)
    return found


def _duplicate_groups(students, academic_year=None):
    groups = defaultdict(set)
    for student in students:
        applications = [
            application
            for application in student.applications
            if academic_year is None or application.academic_year == academic_year
        ]
        if academic_year is not None and not applications:
            continue
        applications = applications or [None]
        for application in applications:
            percentage_grade = ""
            if application:
                percentage_grade = application.percentage_grade or (
                    f"{float(application.cgpa):g}" if application.cgpa is not None else ""
                )
            values = (
                student.location,
                student.college_name,
                student.student_name,
                student.course or student.degree or "",
                student.current_year,
                student.community,
                student.community_certificate_attached or "No",
                student.income,
                student.income_certificate_attached or "No",
                percentage_grade,
                student.bank_name,
                student.bank_branch,
                student.account_no,
                student.ifsc_code,
                student.mobile_number,
            )
            signature = tuple(
                " ".join(_text(value).casefold().split()) for value in values
            )
            groups[signature].add(student.student_id)

    return [student_ids for student_ids in groups.values() if len(student_ids) > 1]


def _duplicate_student_ids(students, academic_year=None):
    return set().union(*_duplicate_groups(students, academic_year))


def _students_awaiting_revalidation():
    latest_actions = {}
    rows = (
        db.session.query(
            VerificationHistory.student_id,
            VerificationHistory.action,
            func.max(VerificationHistory.history_id),
        )
        .filter(VerificationHistory.action.in_(("corrected", "revalidated")))
        .group_by(VerificationHistory.student_id, VerificationHistory.action)
        .all()
    )
    for student_id, action, history_id in rows:
        latest_actions.setdefault(student_id, {})[action] = history_id

    return {
        student_id
        for student_id, actions in latest_actions.items()
        if actions.get("corrected", 0) > actions.get("revalidated", 0)
    }


def _masked_account(value):
    normalized = re.sub(r"\s+", "", _text(value))
    if not normalized:
        return "—"
    return f"••••{normalized[-4:]}" if len(normalized) > 4 else "••••"


def _verification_results(academic_year=None):
    if academic_year is None:
        academic_year = get_current_academic_year()
    student_query = Student.query
    if academic_year:
        student_query = student_query.filter(
            Student.applications.any(Application.academic_year == academic_year)
        )
    students = student_query.order_by(Student.student_id.asc()).all()
    visible_student_ids = {student.student_id for student in students}
    awaiting_revalidation = _students_awaiting_revalidation().intersection(
        visible_student_ids
    )
    issue_map = {student.student_id: _student_issues(student) for student in students}
    for student_id in _duplicate_student_ids(students, academic_year):
        issue_map[student_id].append("duplicate")

    for student_id, codes in issue_map.items():
        issue_map[student_id] = sorted(
            set(codes),
            key=lambda code: list(ISSUES).index(code),
        )

    records = []
    for student in students:
        codes = issue_map[student.student_id]
        applications = [
            application
            for application in student.applications
            if academic_year is None or application.academic_year == academic_year
        ]
        latest_application = max(
            applications,
            key=lambda application: application.application_id,
            default=None,
        )
        records.append(
            {
                "student_id": student.student_id,
                "sr_no": (
                    latest_application.sr_no
                    if latest_application and latest_application.sr_no is not None
                    else latest_application.application_id
                    if latest_application
                    else None
                ),
                "status": (
                    "needs_review"
                    if codes or student.student_id in awaiting_revalidation
                    else "valid"
                ),
                "awaiting_revalidation": student.student_id in awaiting_revalidation,
                "student_name": _text(student.student_name) or "—",
                "college_name": _text(student.college_name) or "—",
                "location": _text(student.location) or "—",
                "course": _text(student.course or student.degree or student.department) or "—",
                "account_masked": _masked_account(student.account_no),
                "ifsc_code": _text(student.ifsc_code) or "—",
                "mobile_number": _text(student.mobile_number) or "—",
                "issue_codes": codes,
                "issues": [ISSUES[code] for code in codes],
            }
        )

    counts = {}
    for key, _, issue_codes in FILTERS:
        if key == "all":
            counts[key] = len(records)
        elif key == "valid":
            counts[key] = sum(record["status"] == "valid" for record in records)
        elif key == "needs_review":
            counts[key] = sum(record["status"] == "needs_review" for record in records)
        else:
            counts[key] = sum(
                bool(set(record["issue_codes"]).intersection(issue_codes))
                for record in records
            )

    counts["invalid_ifsc"] = sum(
        "invalid_ifsc" in record["issue_codes"] for record in records
    )
    counts["invalid_mobile"] = sum(
        "invalid_mobile" in record["issue_codes"] for record in records
    )
    summary = {
        "total_audited": len(records),
        "valid_records": counts["valid"],
        "needs_review": counts["needs_review"],
        "invalid_ifsc": counts["invalid_ifsc"],
        "duplicates": counts["duplicates"],
    }
    return students, records, issue_map, counts, summary


def _filter_records(records, selected_filter):
    if selected_filter == "all":
        return records
    if selected_filter == "valid":
        return [record for record in records if record["status"] == "valid"]
    if selected_filter == "needs_review":
        return [record for record in records if record["status"] == "needs_review"]
    codes = next(
        (issue_codes for key, _, issue_codes in FILTERS if key == selected_filter),
        (),
    )
    return [
        record
        for record in records
        if set(record["issue_codes"]).intersection(codes)
    ]


def _results_payload(selected_filter="all"):
    students, records, issue_map, counts, summary = _verification_results()
    return {
        "records": _filter_records(records, selected_filter),
        "counts": counts,
        "summary": summary,
        "total": counts[selected_filter],
        "selected_filter": selected_filter,
        "academic_year": get_current_academic_year(),
    }, students, issue_map


def _record_history(student_id, issue, action, previous_value=None, corrected_value=None):
    history = VerificationHistory(
        student_id=student_id,
        issue=issue,
        previous_value=previous_value,
        corrected_value=corrected_value,
        action=action,
        performed_by=current_user.username,
    )
    db.session.add(history)
    return history


@verification_bp.route("/verification")
@login_required
def index():
    return render_template(
        "verification.html",
        verification_filters=FILTERS,
        academic_year=get_current_academic_year(),
    )


@verification_bp.route("/api/verification-audit")
@login_required
def api_verification_audit():
    selected_filter = request.args.get("issue", "all")
    if selected_filter not in FILTER_KEYS:
        return jsonify({"error": "Unknown verification filter."}), 400
    payload, _, _ = _results_payload(selected_filter)
    return jsonify(payload)


@verification_bp.route(
    "/api/verification-audit/duplicates/merge", methods=["POST"]
)
@login_required
def api_merge_duplicate_students():
    payload = request.get_json(silent=True) or {}
    raw_ids = payload.get("student_ids")
    if not isinstance(raw_ids, list):
        return jsonify({"error": "student_ids must be a list."}), 400

    selected_ids = set()
    for raw_id in raw_ids:
        try:
            student_id = int(raw_id)
        except (TypeError, ValueError):
            return jsonify({"error": "Every selected student ID must be an integer."}), 400
        selected_ids.add(student_id)

    if len(selected_ids) < 2:
        return jsonify({"error": "Select at least two duplicate student records to merge."}), 400

    selected_students = Student.query.filter(
        Student.student_id.in_(selected_ids)
    ).all()
    if len(selected_students) != len(selected_ids):
        return jsonify({"error": "One or more selected student records were not found."}), 404

    academic_year = get_current_academic_year()
    all_students = Student.query.order_by(Student.student_id.asc()).all()
    duplicate_group = next(
        (
            group
            for group in _duplicate_groups(all_students, academic_year)
            if selected_ids.issubset(group)
        ),
        None,
    )
    if duplicate_group is None:
        return jsonify(
            {"error": "Select records from the same exact duplicate group to merge."}
        ), 400

    keeper = max(selected_students, key=lambda student: student.student_id)
    older_students = sorted(
        (
            student
            for student in selected_students
            if student.student_id != keeper.student_id
        ),
        key=lambda student: student.student_id,
        reverse=True,
    )
    student_fields = (
        "register_number",
        "student_name",
        "location",
        "date_of_birth",
        "gender",
        "mobile_number",
        "account_no",
        "bank_name",
        "bank_branch",
        "ifsc_code",
        "email",
        "address",
        "department",
        "college_name",
        "course",
        "degree",
        "current_year",
        "community",
        "community_certificate_attached",
        "income",
        "income_certificate_attached",
        "photo_path",
    )

    for older_student in older_students:
        for field in student_fields:
            keeper_value = getattr(keeper, field)
            older_value = getattr(older_student, field)
            if keeper_value not in (None, "") or older_value in (None, ""):
                continue
            if field == "register_number":
                conflict = Student.query.filter(
                    Student.register_number == older_value,
                    Student.student_id.notin_(selected_ids),
                ).first()
                if conflict:
                    continue
            setattr(keeper, field, older_value)

    keeper_applications = {
        (application.scholarship_id, application.academic_year): application
        for application in keeper.applications
    }
    duplicate_application_count = 0
    for older_student in older_students:
        for application in sorted(
            list(older_student.applications),
            key=lambda item: item.application_id,
            reverse=True,
        ):
            key = (application.scholarship_id, application.academic_year)
            existing = keeper_applications.get(key)
            if existing is None:
                application.student = keeper
                keeper_applications[key] = application
                continue

            winner, loser = sorted(
                (existing, application),
                key=lambda item: item.application_id,
                reverse=True,
            )
            for document in list(loser.documents):
                document.application = winner
            winner.student = keeper
            if loser.student_id != keeper.student_id:
                older_student.applications.remove(loser)
            db.session.delete(loser)
            keeper_applications[key] = winner
            duplicate_application_count += 1

        VerificationHistory.query.filter_by(
            student_id=older_student.student_id
        ).update(
            {VerificationHistory.student_id: keeper.student_id},
            synchronize_session=False,
        )
        db.session.delete(older_student)

    db.session.commit()
    return jsonify(
        {
            "message": (
                f"Merged {len(selected_ids)} duplicate student records into "
                f"student #{keeper.student_id}; kept the newest record."
            ),
            "kept_student_id": keeper.student_id,
            "merged_student_count": len(older_students),
            "merged_application_count": duplicate_application_count,
        }
    )


@verification_bp.route("/api/verification-audit/visualisations")
@login_required
def api_verification_visualisations():
    academic_year = get_current_academic_year()
    course_value = func.coalesce(
        func.nullif(func.trim(Student.course), ""),
        func.nullif(func.trim(Student.degree), ""),
        func.nullif(func.trim(Student.department), ""),
        "Not specified",
    )
    course_query = db.session.query(
            course_value.label("course"),
            func.count(Student.student_id).label("student_count"),
        )
    if academic_year:
        course_query = course_query.filter(
            Student.applications.any(Application.academic_year == academic_year)
        )
    course_rows = (
        course_query.group_by(course_value)
        .order_by(course_value.asc())
        .all()
    )

    income_status = func.lower(
        func.trim(func.coalesce(Student.income_certificate_attached, ""))
    )
    income_is_yes = income_status.in_(("yes", "y", "true", "1"))
    income_query = db.session.query(
            func.coalesce(func.sum(case((income_is_yes, 1), else_=0)), 0),
            func.count(Student.student_id),
        )
    if academic_year:
        income_query = income_query.filter(
            Student.applications.any(Application.academic_year == academic_year)
        )
    income_counts = income_query.one()
    yes_count, total_count = (int(value or 0) for value in income_counts)
    return jsonify(
        {
            "courses": [
                {"course": row.course, "students": int(row.student_count)}
                for row in course_rows
            ],
            "income_certificates": {
                "yes": yes_count,
                "no": total_count - yes_count,
            },
        }
    )


@verification_bp.route(
    "/api/verification-audit/students/<int:student_id>/editable"
)
@login_required
def api_editable_student(student_id):
    student = db.get_or_404(Student, student_id)
    return jsonify(
        {
            "student": {
                "student_name": student.student_name or "",
                "college_name": student.college_name or "",
                "location": student.location or "",
                "course": student.course or student.degree or student.department or "",
                "account_no": student.account_no or "",
                "ifsc_code": student.ifsc_code or "",
                "mobile_number": student.mobile_number or "",
                "income_certificate_attached": student.income_certificate_attached or "",
                "community_certificate_attached": (
                    student.community_certificate_attached or ""
                ),
            }
        }
    )


@verification_bp.route("/api/verification-audit/students/<int:student_id>/verify", methods=["POST"])
@login_required
def api_verify_student(student_id):
    db.get_or_404(Student, student_id)
    _, _, issue_map, _, _ = _verification_results()
    if student_id not in issue_map:
        return jsonify({"error": "Student is not in the current academic year."}), 404
    current_issues = [ISSUES[code] for code in issue_map[student_id]]
    _record_history(
        student_id,
        "; ".join(current_issues) if current_issues else "Manual review",
        "reviewed",
    )
    db.session.commit()
    return jsonify(
        {
            "message": "Review recorded. Validation status was not changed.",
            "issues": current_issues,
        }
    )


@verification_bp.route(
    "/api/verification-audit/students/<int:student_id>/revalidate", methods=["POST"]
)
@login_required
def api_revalidate_student(student_id):
    db.get_or_404(Student, student_id)
    _, _, issue_map, _, _ = _verification_results()
    if student_id not in issue_map:
        return jsonify({"error": "Student is not in the current academic year."}), 404
    current_issues = [ISSUES[code] for code in issue_map[student_id]]
    if current_issues:
        return jsonify(
            {
                "error": "Resolve all validation issues before revalidating.",
                "issues": current_issues,
            }
        ), 400
    if student_id not in _students_awaiting_revalidation():
        return jsonify(
            {"error": "Save corrections before revalidating this student record."}
        ), 400

    _record_history(
        student_id,
        "No issues detected",
        "revalidated",
    )
    db.session.commit()
    return jsonify({"message": "Student record revalidated.", "issues": current_issues})


@verification_bp.route("/api/verification-audit/students/<int:student_id>/history")
@login_required
def api_student_verification_history(student_id):
    db.get_or_404(Student, student_id)
    history = (
        VerificationHistory.query.filter_by(student_id=student_id)
        .order_by(VerificationHistory.created_at.desc(), VerificationHistory.history_id.desc())
        .all()
    )
    return jsonify(
        {
            "history": [
                {
                    "history_id": entry.history_id,
                    "issue": entry.issue,
                    "previous_value": entry.previous_value,
                    "corrected_value": entry.corrected_value,
                    "action": entry.action,
                    "performed_by": entry.performed_by,
                    "created_at": (
                        entry.created_at.replace(tzinfo=timezone.utc).isoformat()
                        if entry.created_at.tzinfo is None
                        else entry.created_at.isoformat()
                    ),
                }
                for entry in history
            ]
        }
    )
