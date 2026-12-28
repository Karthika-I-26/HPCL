from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from models import Admin, db
from routes.helpers import is_safe_url

auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/")
def root():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))
    if session.get("college_id"):
        return redirect(url_for("colleges.dashboard"))
    return redirect(url_for("auth.login"))


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        remember = bool(request.form.get("remember"))

        if not username or not password:
            flash("Please enter both username and password.", "danger")
            return render_template("login.html", username=username), 400

        admin = Admin.query.filter(
            func.lower(Admin.username) == username.lower()
        ).first()
        if admin and admin.check_password(password):
            login_user(admin, remember=remember)
            session.pop("college_id", None)
            next_url = request.args.get("next")
            if next_url and is_safe_url(next_url):
                return redirect(next_url)
            return redirect(url_for("dashboard.index"))

        flash("Invalid username or password.", "danger")
        return render_template("login.html", username=username), 401

    return render_template("login.html", username="")


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash("You have been signed out successfully.", "info")
    return redirect(url_for("auth.login"))


@auth_bp.route("/admins", methods=["GET", "POST"])
@login_required
def manage_admins():
    if not isinstance(current_user._get_current_object(), Admin):
        return "Administrator access required.", 403

    username = ""
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        if not username or len(username) > 80:
            flash("Username is required and must be 80 characters or fewer.", "danger")
        elif len(password) < 8:
            flash("Password must be at least 8 characters.", "danger")
        elif Admin.query.filter(
            func.lower(Admin.username) == username.lower()
        ).first():
            flash("That administrator username is already in use.", "danger")
        else:
            admin = Admin(username=username)
            admin.set_password(password)
            db.session.add(admin)
            try:
                db.session.commit()
                flash("Administrator account created successfully.", "success")
                return redirect(url_for("auth.manage_admins"))
            except IntegrityError:
                db.session.rollback()
                flash("That administrator username is already in use.", "danger")

    admins = Admin.query.order_by(Admin.username.asc()).all()
    return render_template("admin_users.html", admins=admins, username=username)
