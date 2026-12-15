from flask import (
    Blueprint,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import current_user, login_required, logout_user
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from models import Admin, Application, College, Student, db

colleges_bp = Blueprint("colleges", __name__)


def _session_college():
    college_id = session.get("college_id")
    if not college_id:
        return None
    try:
        return db.session.get(College, int(college_id))
    except (TypeError, ValueError):
        return None


def _college_applications(college):
    return (
        Application.query.join(Application.student)
        .filter(
            func.lower(func.trim(Student.college_name))
            == func.lower(college.college_name.strip())
        )
        .order_by(Application.sr_no.asc(), Application.application_id.asc())
        .all()
    )


def _application_row(application):
    student = application.student
    return {
        "sr_no": (
            application.sr_no
            if application.sr_no is not None
            else application.application_id
        ),
        "location": student.location or "",
        "college": student.college_name,
        "student_name": student.student_name,
        "course": student.course or student.degree or student.department or "",
        "year": student.current_year or "",
        "community": student.community or "",
        "community_certificate_attached": student.community_certificate_attached or "",
        "income": student.income or "",
        "income_certificate_attached": student.income_certificate_attached or "",
        "percentage_grade": application.display_percentage_grade,
        "bank_name": student.bank_name or "",
        "bank_branch": student.bank_branch or "",
        "account_no": student.account_no or "",
        "ifsc_code": student.ifsc_code or "",
        "mobile_number": student.mobile_number or "",
        "application_status": application.application_status,
    }


@colleges_bp.route("/college/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))
    if _session_college():
        return redirect(url_for("colleges.dashboard"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip().casefold()
        password = request.form.get("password") or ""
        college = College.query.filter_by(username=username).first()
        if college and college.check_password(password):
            logout_user()
            session["college_id"] = college.college_id
            return redirect(url_for("colleges.dashboard"))
        flash("Invalid college username or password.", "danger")
        return render_template("college_login.html", username=username), 401

    return render_template("college_login.html", username="")


@colleges_bp.route("/college/logout", methods=["POST"])
def logout():
    session.pop("college_id", None)
    flash("You have been signed out successfully.", "info")
    return redirect(url_for("colleges.login"))


@colleges_bp.route("/college/dashboard")
def dashboard():
    college = _session_college()
    if college is None:
        return redirect(url_for("colleges.login"))
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))
    return render_template("college_dashboard.html", college=college)


@colleges_bp.route("/api/college/applications")
def api_applications():
    college = _session_college()
    if college is None or current_user.is_authenticated:
        return jsonify({"error": "College authentication required."}), 401
    applications = _college_applications(college)
    status_counts = {
        "approved": sum(
            application.application_status == "Approved"
            for application in applications
        ),
        "rejected": sum(
            application.application_status == "Rejected"
            for application in applications
        ),
        "correction_required": sum(
            application.application_status == "Correction Required"
            for application in applications
        ),
    }
    return jsonify(
        {
            "applications": [_application_row(app) for app in applications],
            "status_counts": status_counts,
        }
    )


@colleges_bp.route("/colleges", methods=["GET", "POST"])
@login_required
def manage():
    if not isinstance(current_user._get_current_object(), Admin):
        return jsonify({"error": "Administrator access required."}), 403

    if request.method == "POST":
        college_name = (request.form.get("college_name") or "").strip()
        username = (request.form.get("username") or "").strip().casefold()
        password = request.form.get("password") or ""
        if not college_name or len(college_name) > 200:
            flash("College name is required and must be 200 characters or fewer.", "danger")
        elif not username or len(username) > 80:
            flash("Username is required and must be 80 characters or fewer.", "danger")
        elif len(password) < 8:
            flash("Password must be at least 8 characters.", "danger")
        else:
            existing_college = College.query.filter(
                College.college_key == college_name.casefold()
            ).first()
            existing_username = College.query.filter(
                func.lower(College.username) == username
            ).first()
            if existing_college:
                flash("A login already exists for that college.", "danger")
            elif existing_username:
                flash("That college username is already in use.", "danger")
            else:
                college = College(
                    college_name=college_name,
                    college_key=college_name.casefold(),
                    username=username,
                )
                college.set_password(password)
                db.session.add(college)
                try:
                    db.session.commit()
                    flash("College login created successfully.", "success")
                    return redirect(url_for("colleges.manage"))
                except IntegrityError:
                    db.session.rollback()
                    flash("That college name or username already has a login.", "danger")

    colleges = College.query.order_by(College.college_name.asc()).all()
    student_colleges = [
        row[0]
        for row in db.session.query(Student.college_name)
        .distinct()
        .order_by(Student.college_name.asc())
        .all()
        if row[0]
    ]
    return render_template(
        "colleges.html",
        colleges=colleges,
        student_colleges=student_colleges,
    )
