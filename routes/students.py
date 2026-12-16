import os
from flask import Blueprint, current_app, jsonify, render_template, request, send_file
from flask_login import current_user, login_required
from sqlalchemy import or_

from models import Application, Scholarship, Student, db
from models.change_history import record_change_history
from models.verification_history import add_student_correction_history
from routes.helpers import (
    delete_upload_file,
    safe_resolve_upload,
    save_uploaded_file,
    validate_student_data,
)
from routes.verification import _student_academic_year, student_verification_flags

students_bp = Blueprint("students", __name__)


@students_bp.route("/students")
@login_required
def list_students_page():
    scholarships = Scholarship.query.order_by(Scholarship.scholarship_name.asc()).all()
    return render_template("students.html", scholarships=scholarships)


@students_bp.route("/students/<int:student_id>")
@login_required
def student_detail_page(student_id: int):
    student = db.get_or_404(Student, student_id)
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
        focused_application=applications[0] if applications else None,
        scholarships=scholarships,
    )


@students_bp.route("/uploads/photos/<path:filename>")
@login_required
def serve_student_photo(filename: str):
    abs_path = safe_resolve_upload(f"photos/{filename}")
    if not abs_path or not os.path.isfile(abs_path):
        return jsonify({"error": "Photo not found."}), 404
    return send_file(abs_path, as_attachment=False)


@students_bp.route("/api/students", methods=["GET"])
@login_required
def api_list_students():
    search = (request.args.get("search") or "").strip()
    account_no = (request.args.get("account_no") or "").strip()
    mobile_number = (request.args.get("mobile_number") or "").strip()
    department = (request.args.get("department") or "").strip()

    query = Student.query
    if search:
        pattern = f"%{search}%"
        query = query.filter(
            or_(
                Student.student_name.ilike(pattern),
                Student.location.ilike(pattern),
                Student.course.ilike(pattern),
                Student.account_no.ilike(pattern),
                Student.mobile_number.ilike(pattern),
                Student.ifsc_code.ilike(pattern),
                Student.bank_name.ilike(pattern),
                Student.email.ilike(pattern),
                Student.college_name.ilike(pattern),
            )
        )
    if account_no:
        query = query.filter(Student.account_no.ilike(f"%{account_no}%"))
    if mobile_number:
        query = query.filter(Student.mobile_number.ilike(f"%{mobile_number}%"))
    if department:
        query = query.filter(Student.department == department)

    students = query.order_by(Student.student_name.asc()).all()
    return jsonify({"students": [s.to_dict() for s in students]})


@students_bp.route("/api/students/<int:student_id>", methods=["GET"])
@login_required
def api_get_student(student_id: int):
    student = db.get_or_404(Student, student_id)
    data = student.to_dict()
    data["applications"] = [app.to_dict() for app in student.applications]
    return jsonify({"student": data})


@students_bp.route("/api/students", methods=["POST"])
@login_required
def api_create_student():
    payload = request.form.to_dict() if request.form else (request.get_json(silent=True) or {})
    cleaned, errors = validate_student_data(payload)
    if errors:
        return jsonify({"error": " ".join(errors), "errors": errors}), 400

    if cleaned["register_number"]:
        existing = Student.query.filter_by(register_number=cleaned["register_number"]).first()
        if existing:
            return (
                jsonify(
                    {
                        "error": f"A student with register number '{cleaned['register_number']}' already exists."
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

    student = Student(**cleaned, photo_path=photo_path)
    db.session.add(student)
    db.session.commit()

    return (
        jsonify(
            {
                "message": "Student created successfully.",
                "student": student.to_dict(),
            }
        ),
        201,
    )


@students_bp.route("/api/students/<int:student_id>", methods=["PUT", "PATCH"])
@login_required
def api_update_student(student_id: int):
    student = db.get_or_404(Student, student_id)
    payload = request.form.to_dict() if request.form else (request.get_json(silent=True) or {})
    verification_context = str(
        request.args.get("verification_context")
        or payload.get("verification_context")
        or ""
    ).strip()
    requested_year = (request.args.get("academic_year") or "").strip() or None
    patch_fields = set(payload)
    if request.method == "PATCH":
        payload = {
            column.name: (
                getattr(student, column.name).isoformat()
                if hasattr(getattr(student, column.name), "isoformat")
                else (getattr(student, column.name) or "")
            )
            for column in Student.__table__.columns
        } | payload
    cleaned, errors = validate_student_data(payload)
    if request.method == "PATCH":
        field_labels = {
            "student_name": "Student Name",
            "college_name": "College",
            "current_year": "Year",
            "mobile_number": "Mobile Number",
            "account_no": "Account Number",
            "ifsc_code": "IFSC Code",
            "email": "Email Address",
            "date_of_birth": "Date of Birth",
            "gender": "Gender",
        }
        errors = [
            error
            for error in errors
            if any(
                field in patch_fields and label in error
                for field, label in field_labels.items()
            )
        ]
    if errors:
        return jsonify({"error": " ".join(errors), "errors": errors}), 400

    if cleaned["register_number"]:
        conflict = Student.query.filter(
            Student.register_number == cleaned["register_number"],
            Student.student_id != student_id,
        ).first()
        if conflict:
            return (
                jsonify(
                    {
                        "error": f"Register number '{cleaned['register_number']}' is already assigned to another student."
                    }
                ),
                409,
            )

    resolved_year = _student_academic_year(student, requested_year)
    verification_flags = student_verification_flags(student, resolved_year)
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
            academic_year=resolved_year,
            student_id=student.student_id,
            record_label=student_label,
            field_or_target="Student Photo",
            previous_value="Existing photo" if old_photo else "None",
            new_value="Updated photo",
            performed_by=current_user.username,
        )

    fields_to_update = (
        cleaned.items()
        if request.method == "PUT"
        else ((field, cleaned[field]) for field in patch_fields if field in cleaned)
    )
    for field, value in fields_to_update:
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
                academic_year=resolved_year,
                student_id=student.student_id,
                record_label=student_label,
                field_or_target=field_label,
                previous_value=previous_value,
                new_value=value,
                performed_by=current_user.username,
                field_name=field,
            )
            if verification_flags["needs_review"] or verification_context == "needs_review":
                record_change_history(
                    section="needs_review",
                    action="corrected",
                    academic_year=resolved_year,
                    student_id=student.student_id,
                    record_label=student_label,
                    field_or_target=field_label,
                    previous_value=previous_value,
                    new_value=value,
                    performed_by=current_user.username,
                    field_name=field,
                )
            if verification_flags["duplicate"] or verification_context == "duplicates":
                record_change_history(
                    section="duplicates",
                    action="corrected",
                    academic_year=resolved_year,
                    student_id=student.student_id,
                    record_label=student_label,
                    field_or_target=field_label,
                    previous_value=previous_value,
                    new_value=value,
                    performed_by=current_user.username,
                    field_name=field,
                )
        setattr(student, field, value)

    db.session.commit()
    return jsonify(
        {
            "message": "Student updated successfully.",
            "student": student.to_dict(),
        }
    )


@students_bp.route("/api/students/<int:student_id>", methods=["DELETE"])
@login_required
def api_delete_student(student_id: int):
    student = db.get_or_404(Student, student_id)
    if student.photo_path:
        delete_upload_file(student.photo_path)
    for app_obj in student.applications:
        for doc in app_obj.documents:
            delete_upload_file(doc.document_path)

    db.session.delete(student)
    db.session.commit()
    return jsonify({"message": "Student and associated records deleted successfully."})


@students_bp.route("/api/scholarships", methods=["GET"])
@login_required
def api_list_scholarships():
    scholarships = Scholarship.query.order_by(Scholarship.scholarship_name.asc()).all()
    return jsonify({"scholarships": [s.to_dict() for s in scholarships]})


@students_bp.route("/api/scholarships", methods=["POST"])
@login_required
def api_create_scholarship():
    payload = request.get_json(silent=True) or request.form.to_dict() or {}
    name = str(payload.get("scholarship_name", "") or "").strip()
    category = str(payload.get("scholarship_category", "") or "").strip()
    description = str(payload.get("scholarship_description", "") or "").strip()

    if not name or len(name) > 150:
        return jsonify({"error": "Scholarship Name is required (max 150 chars)."}), 400
    if not category or len(category) > 100:
        return jsonify({"error": "Scholarship Category is required (max 100 chars)."}), 400

    if Scholarship.query.filter_by(scholarship_name=name).first():
        return jsonify({"error": f"Scholarship '{name}' already exists."}), 409

    sch = Scholarship(
        scholarship_name=name,
        scholarship_category=category,
        scholarship_description=description or None,
    )
    db.session.add(sch)
    db.session.commit()
    return jsonify(
        {
            "message": "Scholarship added successfully.",
            "scholarship": sch.to_dict(),
        }
    ), 201


@students_bp.route("/api/scholarships/<int:scholarship_id>", methods=["PUT"])
@login_required
def api_update_scholarship(scholarship_id):
    scholarship = db.get_or_404(Scholarship, scholarship_id)
    payload = request.get_json(silent=True) or request.form.to_dict() or {}
    name = str(payload.get("scholarship_name", "") or "").strip()
    category = str(payload.get("scholarship_category", "") or "").strip()
    description = str(payload.get("scholarship_description", "") or "").strip()

    if not name or len(name) > 150:
        return jsonify({"error": "Scholarship Name is required (max 150 chars)."}), 400
    if not category or len(category) > 100:
        return jsonify({"error": "Scholarship Category is required (max 100 chars)."}), 400
    if Scholarship.query.filter(
        Scholarship.scholarship_name == name,
        Scholarship.scholarship_id != scholarship_id,
    ).first():
        return jsonify({"error": f"Scholarship '{name}' already exists."}), 409

    scholarship.scholarship_name = name
    scholarship.scholarship_category = category
    scholarship.scholarship_description = description or None
    db.session.commit()
    return jsonify(
        {
            "message": "Scholarship updated successfully.",
            "scholarship": scholarship.to_dict(),
        }
    )


@students_bp.route("/api/scholarships/<int:scholarship_id>", methods=["DELETE"])
@login_required
def api_delete_scholarship(scholarship_id):
    scholarship = db.get_or_404(Scholarship, scholarship_id)
    application_count = Application.query.filter_by(
        scholarship_id=scholarship_id
    ).count()
    if application_count:
        return jsonify(
            {
                "error": (
                    "This scheme cannot be deleted because it is assigned to "
                    f"{application_count} application(s)."
                )
            }
        ), 409

    db.session.delete(scholarship)
    db.session.commit()
    return jsonify({"message": "Scholarship deleted successfully."})
