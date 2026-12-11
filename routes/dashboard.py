from flask import Blueprint, jsonify, render_template
from flask_login import login_required

from models import Application, Scholarship, Student, db
from routes.helpers import get_dashboard_statistics

dashboard_bp = Blueprint("dashboard", __name__)


@dashboard_bp.route("/dashboard")
@login_required
def index():
    stats = get_dashboard_statistics()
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
    academic_years = [
        row[0]
        for row in db.session.query(Application.academic_year)
        .distinct()
        .order_by(Application.academic_year.desc())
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
        students=students,
    )


@dashboard_bp.route("/api/dashboard/stats", methods=["GET"])
@login_required
def api_stats():
    return jsonify(get_dashboard_statistics())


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
    academic_years = [
        row[0]
        for row in db.session.query(Application.academic_year)
        .distinct()
        .order_by(Application.academic_year.desc())
        .all()
        if row[0]
    ]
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
