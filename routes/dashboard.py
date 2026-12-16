from flask import Blueprint, jsonify, render_template, request
from flask_login import login_required

from models import DeletedApplication, Scholarship, Student, db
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
    latest_academic_year = get_current_academic_year() or ""

    if "academic_year" in request.args:
        requested_year = request.args.get("academic_year", "")
        selected_academic_year = (
            requested_year
            if not requested_year or requested_year in academic_years
            else latest_academic_year
        )
    else:
        selected_academic_year = latest_academic_year

    stats = get_dashboard_statistics(selected_academic_year or None)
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
    students = Student.query.order_by(Student.student_name.asc()).all()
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
        students=students,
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
    students = [
        {
            "student_id": s.student_id,
            "student_name": s.student_name,
            "department": s.department,
            "location": s.location,
        }
        for s in Student.query.order_by(Student.student_name.asc()).all()
    ]
    return jsonify(
        {
            "scholarships": scholarships,
            "departments": departments,
            "locations": locations,
            "colleges": colleges,
            "academic_years": academic_years,
            "students": students,
        }
    )


@dashboard_bp.route("/deleted-records")
@login_required
def deleted_records():
    deleted_years = [
        year
        for (year,) in db.session.query(DeletedApplication.academic_year)
        .distinct()
        .order_by(DeletedApplication.academic_year.desc())
        .all()
    ]
    academic_years = sorted(
        set(get_available_academic_years()).union(deleted_years), reverse=True
    )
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
        "deleted_records.html",
        academic_years=academic_years,
        selected_academic_year=selected_academic_year,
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
