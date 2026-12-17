from datetime import datetime, timedelta, timezone

from flask import Blueprint, jsonify, render_template, request
from flask_login import login_required

from models import Admin, ChangeHistory, DeletedApplication, Scholarship, Student, db
from models.change_history import HISTORY_SECTIONS
from routes.helpers import (
    get_available_academic_years,
    get_current_academic_year,
    get_dashboard_statistics,
)

dashboard_bp = Blueprint("dashboard", __name__)


@dashboard_bp.route("/dashboard")
@login_required
def index():
    academic_years = get_available_academic_years()
    latest_academic_year = get_current_academic_year(academic_years) or ""

    if "academic_year" in request.args:
        requested_year = request.args.get("academic_year", "")
        selected_academic_year = (
            requested_year
            if not requested_year or requested_year in academic_years
            else latest_academic_year
        )
    else:
        selected_academic_year = latest_academic_year

    stats = {
        "total_applications": 0,
        "approved_applications": 0,
        "correction_required_applications": 0,
        "pending_applications": 0,
        "rejected_applications": 0,
    }
    scholarships = Scholarship.query.order_by(Scholarship.scholarship_name.asc()).all()
    departments = [
        row[0]
        for row in db.session.query(Student.department)
        .distinct()
        .order_by(Student.department.asc())
        .all()
        if row[0]
    ]
    locations = [
        row[0]
        for row in db.session.query(Student.location)
        .distinct()
        .order_by(Student.location.asc())
        .all()
        if row[0]
    ]
    colleges = [
        row[0]
        for row in db.session.query(Student.college_name)
        .distinct()
        .order_by(Student.college_name.asc())
        .all()
        if row[0]
    ]
    return render_template(
        "dashboard.html",
        stats=stats,
        scholarships=scholarships,
        departments=departments,
        locations=locations,
        colleges=colleges,
        academic_years=academic_years,
        selected_academic_year=selected_academic_year,
        latest_academic_year=latest_academic_year,
    )


@dashboard_bp.route("/api/dashboard/stats", methods=["GET"])
@login_required
def api_stats():
    return jsonify(
        get_dashboard_statistics(request.args.get("academic_year") or None)
    )


@dashboard_bp.route("/api/filters/options", methods=["GET"])
@login_required
def api_filter_options():
    scholarships = [
        s.to_dict()
        for s in Scholarship.query.order_by(Scholarship.scholarship_name.asc()).all()
    ]
    departments = [
        row[0]
        for row in db.session.query(Student.department)
        .distinct()
        .order_by(Student.department.asc())
        .all()
        if row[0]
    ]
    locations = [
        row[0]
        for row in db.session.query(Student.location)
        .distinct()
        .order_by(Student.location.asc())
        .all()
        if row[0]
    ]
    colleges = [
        row[0]
        for row in db.session.query(Student.college_name)
        .distinct()
        .order_by(Student.college_name.asc())
        .all()
        if row[0]
    ]
    academic_years = get_available_academic_years()
    return jsonify(
        {
            "scholarships": scholarships,
            "departments": departments,
            "locations": locations,
            "colleges": colleges,
            "academic_years": academic_years,
        }
    )


def _history_filter_options():
    deleted_years = [
        year
        for (year,) in db.session.query(DeletedApplication.academic_year)
        .distinct()
        .order_by(DeletedApplication.academic_year.desc())
        .all()
        if year
    ]
    change_years = [
        year
        for (year,) in db.session.query(ChangeHistory.academic_year)
        .distinct()
        .order_by(ChangeHistory.academic_year.desc())
        .all()
        if year
    ]
    academic_years = sorted(
        set(get_available_academic_years()).union(deleted_years).union(change_years),
        reverse=True,
    )
    admin_names = {
        username
        for (username,) in db.session.query(Admin.username).all()
        if username
    }
    admin_names.update(
        username
        for (username,) in db.session.query(DeletedApplication.deleted_by).distinct().all()
        if username
    )
    admin_names.update(
        username
        for (username,) in db.session.query(ChangeHistory.performed_by).distinct().all()
        if username
    )
    return academic_years, sorted(admin_names, key=str.casefold)


def _render_history_page():
    academic_years, administrators = _history_filter_options()
    requested_year = request.args.get("academic_year")
    current_year = get_current_academic_year()
    selected_academic_year = (
        (requested_year or "")
        if requested_year == "" or requested_year in academic_years
        else current_year
        if current_year in academic_years
        else academic_years[0]
        if academic_years
        else ""
    )
    return render_template(
        "history.html",
        academic_years=academic_years,
        selected_academic_year=selected_academic_year,
        administrators=administrators,
    )


@dashboard_bp.route("/history")
@login_required
def history():
    return _render_history_page()


@dashboard_bp.route("/deleted-records")
@login_required
def deleted_records():
    return _render_history_page()


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


@dashboard_bp.route("/api/history")
@login_required
def api_history():
    academic_year = (request.args.get("academic_year") or "").strip()
    admin_filter = (request.args.get("admin") or "").strip()

    deleted_query = DeletedApplication.query
    if academic_year:
        deleted_query = deleted_query.filter(
            DeletedApplication.academic_year == academic_year
        )
    if admin_filter:
        deleted_query = deleted_query.filter(
            DeletedApplication.deleted_by == admin_filter
        )
    archived_records = deleted_query.order_by(
        DeletedApplication.deleted_at.desc(),
        DeletedApplication.deleted_record_id.desc(),
    ).all()

    change_query = ChangeHistory.query
    if academic_year:
        change_query = change_query.filter(ChangeHistory.academic_year == academic_year)
    if admin_filter:
        change_query = change_query.filter(ChangeHistory.performed_by == admin_filter)
    change_entries = change_query.order_by(
        ChangeHistory.created_at.desc(),
        ChangeHistory.change_id.desc(),
    ).all()

    one_month_cutoff = datetime.now(timezone.utc) - timedelta(days=30)
    grouped = {section: [] for section in HISTORY_SECTIONS}
    recent_one_month = []
    logged_deleted_app_ids = set()

    for entry in change_entries:
        item = entry.to_dict()
        if entry.section in ("duplicates", "merge_option"):
            if entry.action == "merged_duplicates":
                grouped["duplicates"].append(item)
            else:
                continue
        elif entry.section in grouped:
            grouped[entry.section].append(item)
        if entry.section == "deleted_records" and entry.action == "deleted" and entry.application_id:
            logged_deleted_app_ids.add(entry.application_id)
        created_utc = _as_utc(entry.created_at)
        if created_utc and created_utc >= one_month_cutoff:
            recent_one_month.append(item)

    for record in archived_records:
        deleted_utc = _as_utc(record.deleted_at)
        if (
            deleted_utc
            and deleted_utc >= one_month_cutoff
            and record.original_application_id not in logged_deleted_app_ids
        ):
            payload = record.to_dict()
            recent_one_month.append(
                {
                    "change_id": None,
                    "section": "deleted_records",
                    "action": "deleted",
                    "academic_year": payload["academic_year"],
                    "student_id": (record.snapshot or {}).get("student_id"),
                    "application_id": record.original_application_id,
                    "record_label": f"APP-{record.original_application_id:04d} — {payload['student_name']}",
                    "field_or_target": "Application Deleted",
                    "previous_value": payload["application_status"] or "—",
                    "new_value": "Deleted",
                    "details": payload["college_name"] or "",
                    "performed_by": payload["deleted_by"],
                    "created_at": deleted_utc.isoformat(),
                }
            )

    recent_one_month.sort(
        key=lambda item: item.get("created_at") or "",
        reverse=True,
    )

    _, administrators = _history_filter_options()
    sections = {
        "deleted_records": [record.to_dict() for record in archived_records],
        "deleted_activity": grouped["deleted_records"],
        "edited_records": grouped["edited_records"],
        "duplicates": grouped["duplicates"],
        "needs_review": grouped["needs_review"],
    }
    counts = {key: len(items) for key, items in sections.items()}
    counts["recent_one_month"] = len(recent_one_month)

    return jsonify(
        {
            "academic_year": academic_year,
            "admin": admin_filter,
            "recent_one_month": recent_one_month,
            "sections": sections,
            "counts": counts,
            "administrators": administrators,
        }
    )


@dashboard_bp.route("/api/deleted-applications")
@login_required
def api_deleted_applications():
    academic_year = (request.args.get("academic_year") or "").strip()
    query = DeletedApplication.query
    if academic_year:
        query = query.filter(DeletedApplication.academic_year == academic_year)
    deleted_records = query.order_by(
        DeletedApplication.deleted_at.desc(),
        DeletedApplication.deleted_record_id.desc(),
    ).all()
    return jsonify(
        {
            "applications": [record.to_dict() for record in deleted_records],
            "total": len(deleted_records),
        }
    )
