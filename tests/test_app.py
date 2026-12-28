import io
import os
import tempfile
import unittest
from datetime import date

import pytest
from sqlalchemy import event

from app import create_app
from config import TestConfig, build_database_uri, build_engine_options
from models import (
    Admin,
    Application,
    College,
    Document,
    ExportReport,
    Scholarship,
    Student,
    VerificationHistory,
    db,
)


@pytest.fixture()
def app_instance():
    with tempfile.TemporaryDirectory() as tmpdir:
        class LocalTestConfig(TestConfig):
            UPLOAD_FOLDER = tmpdir
            PHOTO_UPLOAD_FOLDER = os.path.join(tmpdir, "photos")
            DOCUMENT_UPLOAD_FOLDER = os.path.join(tmpdir, "documents")
            REPORTS_FOLDER = os.path.join(tmpdir, "reports")
            SQLALCHEMY_DATABASE_URI = f"sqlite:///{os.path.join(tmpdir, 'test.db')}"

        app = create_app(LocalTestConfig, init_db=True)
        yield app
        with app.app_context():
            db.session.remove()
            db.engine.dispose()


@pytest.fixture()
def client(app_instance):
    return app_instance.test_client()


def login_as_admin(client):
    return client.post(
        "/login",
        data={
            "username": "admin",
            "password": client.application.config["DEFAULT_ADMIN_PASSWORD"],
        },
        follow_redirects=True,
    )


def test_vercel_requires_production_environment(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    for name in ("DATABASE_URL", "SECRET_KEY", "ADMIN_USERNAME", "ADMIN_PASSWORD"):
        monkeypatch.delenv(name, raising=False)

    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        create_app(TestConfig, init_db=False)


@pytest.mark.parametrize("host", [None, ""])
def test_local_server_host_defaults_to_loopback(monkeypatch, host):
    from app import _local_server_host

    if host is None:
        monkeypatch.delenv("HOST", raising=False)
    else:
        monkeypatch.setenv("HOST", host)

    assert _local_server_host() == "127.0.0.1"


def test_local_server_host_supports_explicit_override(monkeypatch):
    from app import _local_server_host

    monkeypatch.setenv("HOST", "0.0.0.0")

    assert _local_server_host() == "0.0.0.0"


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"SECRET_KEY": "weak"}, "SECRET_KEY must be at least 32 characters"),
        ({"DEFAULT_ADMIN_USERNAME": None}, "ADMIN_USERNAME must be configured"),
        ({"DEFAULT_ADMIN_PASSWORD": "short"}, "ADMIN_PASSWORD must be at least 12"),
    ],
)
def test_app_rejects_weak_authentication_configuration(overrides, message):
    unsafe_config = type("UnsafeConfig", (TestConfig,), overrides)

    with pytest.raises(RuntimeError, match=message):
        create_app(unsafe_config, init_db=False)


def test_vercel_skips_database_initialization_by_default(monkeypatch, tmp_path):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("DATABASE_URL", "postgresql://db.example/test")
    monkeypatch.setenv("SECRET_KEY", "a" * 40)
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "long-test-password")

    def unexpected_initialization(*args, **kwargs):
        raise AssertionError("Vercel startup should not initialize the database.")

    monkeypatch.setattr("app.db.create_all", unexpected_initialization)
    monkeypatch.setattr("app.seed_initial_data", unexpected_initialization)

    class VercelTestConfig(TestConfig):
        UPLOAD_FOLDER = str(tmp_path / "uploads")
        PHOTO_UPLOAD_FOLDER = str(tmp_path / "uploads" / "photos")
        DOCUMENT_UPLOAD_FOLDER = str(tmp_path / "uploads" / "documents")
        REPORTS_FOLDER = str(tmp_path / "reports")

    create_app(VercelTestConfig)


def test_supabase_transaction_pooler_database_configuration(monkeypatch):
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql://app_user:encoded%40password@aws-1-eu-west-1.pooler.supabase.com:6543/postgres",
    )

    database_uri = build_database_uri(is_vercel=True)
    engine_options = build_engine_options(database_uri, is_vercel=True)
    from sqlalchemy.engine import make_url

    parsed_uri = make_url(database_uri)

    assert parsed_uri.drivername == "postgresql+psycopg"
    assert parsed_uri.password == "encoded@password"
    assert parsed_uri.query["sslmode"] == "require"
    assert engine_options["pool_size"] == 1
    assert engine_options["max_overflow"] == 0
    assert engine_options["connect_args"] == {"prepare_threshold": None}
    from sqlalchemy import create_engine

    engine = create_engine(database_uri, **engine_options)
    engine.dispose()


def test_static_assets_serve_from_public_directory(client):
    response = client.get("/static/css/style.css")

    assert response.status_code == 200
    assert b".ssms-navbar" in response.data


def test_api_errors_do_not_expose_internal_exception_details(client, app_instance):
    @app_instance.get("/api/test-failure")
    def fail_api_request():
        raise RuntimeError("private database diagnostic")

    app_instance.config["PROPAGATE_EXCEPTIONS"] = False
    response = client.get("/api/test-failure")

    assert response.status_code == 500
    assert response.get_json() == {"error": "Internal server error."}
    assert b"private database diagnostic" not in response.data


def test_unauthorized_access_blocked(client):
    res_page = client.get("/dashboard")
    assert res_page.status_code == 302
    assert "/login" in res_page.headers["Location"]

    res_api = client.get("/api/applications")
    assert res_api.status_code == 401

    res_doc = client.get("/documents/1/view")
    assert res_doc.status_code == 302
    res_reports = client.get("/reports")
    assert res_reports.status_code == 302
    res_verification = client.get("/verification")
    assert res_verification.status_code == 302
    assert client.get("/api/verification-audit").status_code == 401
    assert client.post(
        "/api/verification-audit/duplicates/merge",
        json={"student_ids": [1, 2]},
    ).status_code == 401


def test_admin_login_and_logout(client, app_instance):
    login_page = client.get("/login")
    assert login_page.status_code == 200
    assert b'id="togglePasswordVisibility"' in login_page.data
    assert b"College Portal Login" not in login_page.data
    assert b"/college/login" not in login_page.data

    bad = client.post("/login", data={"username": "admin", "password": "wrong"})
    assert bad.status_code == 401
    assert b"Invalid username or password" in bad.data
    assert b"College Login" not in bad.data

    ok = login_as_admin(client)
    assert ok.status_code == 200
    assert b"Scholarship Applications Dashboard" in ok.data
    assert b"History" in ok.data
    assert b"Deleted Records" not in ok.data
    assert b'href="/history' in ok.data
    assert b'id="btnDeleteImportedRecords">' in ok.data
    assert b'id="btnDeleteImportedRecords" disabled' not in ok.data
    assert b'id="filterCourse"' not in ok.data
    assert b'id="card-total"' in ok.data
    assert b'id="card-approved"' in ok.data
    assert b'id="card-pending"' in ok.data
    assert b'id="card-pending" role="button"' in ok.data
    assert b'data-status="Pending"' in ok.data
    assert b'id="card-correction-required"' in ok.data
    assert b'id="card-rejected"' in ok.data
    assert b'id="btnMergeSelected"' not in ok.data
    assert b'href="/colleges"' not in ok.data
    verification_page = client.get("/verification")
    assert b'id="btnMergeDuplicates"' in verification_page.data
    assert b'class="duplicate-select-column d-none">Select</th>' in verification_page.data
    assert b"Visualisations" not in verification_page.data

    case_insensitive_client = app_instance.test_client()
    case_insensitive_login = case_insensitive_client.post(
        "/login",
        data={
            "username": "AdMiN",
            "password": app_instance.config["DEFAULT_ADMIN_PASSWORD"],
        },
        follow_redirects=True,
    )
    assert case_insensitive_login.status_code == 200
    assert b"Scholarship Applications Dashboard" in case_insensitive_login.data

    for summary_id in (
        "summary-total",
        "summary-valid",
        "summary-review",
        "summary-ifsc",
        "summary-duplicates",
    ):
        assert f'id="{summary_id}"'.encode() not in verification_page.data
    out = client.post("/logout", follow_redirects=True)
    assert out.status_code == 200
    assert b"Administrator Portal Sign In" in out.data


def test_admins_can_create_another_admin_account(client, app_instance):
    assert client.get("/admins").status_code == 302
    login_as_admin(client)

    page = client.get("/admins")
    assert page.status_code == 200
    assert b"Administrator Accounts" in page.data
    assert b"Administrator Portal Sign In" in page.data

    created = client.post(
        "/admins",
        data={"username": "reviewer", "password": "secure-pass-123"},
        follow_redirects=True,
    )
    assert created.status_code == 200
    assert b"Administrator account created successfully." in created.data

    with app_instance.app_context():
        reviewer = Admin.query.filter_by(username="reviewer").one()
        assert reviewer.check_password("secure-pass-123")
        assert reviewer.password_hash != "secure-pass-123"

    duplicate = client.post(
        "/admins",
        data={"username": "REVIEWER", "password": "another-pass-123"},
    )
    assert duplicate.status_code == 200
    assert b"already in use" in duplicate.data

    short_password = client.post(
        "/admins",
        data={"username": "reviewer2", "password": "short"},
    )
    assert short_password.status_code == 200
    assert b"at least 8 characters" in short_password.data

    other_admin_client = app_instance.test_client()
    login = other_admin_client.post(
        "/login",
        data={"username": "reviewer", "password": "secure-pass-123"},
        follow_redirects=True,
    )
    assert login.status_code == 200
    assert b"Admin: <strong class=\"text-white\">reviewer</strong>" in login.data


def test_college_key_migrates_on_existing_database(app_instance):
    from sqlalchemy import text

    from routes.helpers import ensure_schema_columns

    with app_instance.app_context():
        db.session.execute(text("DROP TABLE colleges"))
        db.session.execute(
            text(
                "CREATE TABLE colleges ("
                "college_id INTEGER PRIMARY KEY, "
                "college_name VARCHAR(200) NOT NULL UNIQUE, "
                "username VARCHAR(80) NOT NULL UNIQUE, "
                "password_hash VARCHAR(255) NOT NULL, "
                "created_at DATETIME NOT NULL)"
            )
        )
        db.session.execute(
            text(
                "INSERT INTO colleges "
                "(college_id, college_name, username, password_hash, created_at) "
                "VALUES (41, 'Old College', 'old-college', 'existing-hash', "
                "'2025-01-01 00:00:00')"
            )
        )
        db.session.commit()

        ensure_schema_columns()

        college = College.query.filter_by(college_id=41).one()
        assert college.college_name == "Old College"
        assert college.college_key == "old college"
        assert college.username == "old-college"


def test_college_login_is_scoped_read_only_and_reflects_admin_status(client, app_instance):
    login_as_admin(client)
    with app_instance.app_context():
        scholarship = Scholarship.query.first()
        own_student = Student(
            student_name="College One Student",
            mobile_number="9876543210",
            college_name="College One",
            current_year="II",
            account_no="123456789012",
        )
        other_student = Student(
            student_name="College Two Student",
            mobile_number="9876543211",
            college_name="College Two",
            current_year="III",
            account_no="987654321012",
        )
        db.session.add_all([own_student, other_student])
        db.session.flush()
        own_application = Application(
            student_id=own_student.student_id,
            scholarship_id=scholarship.scholarship_id,
            academic_year="2026-27",
            application_date=date(2026, 1, 1),
            application_status="Pending",
        )
        approved_application = Application(
            student_id=own_student.student_id,
            scholarship_id=scholarship.scholarship_id,
            academic_year="2025-26",
            application_date=date(2025, 1, 1),
            application_status="Approved",
        )
        rejected_application = Application(
            student_id=own_student.student_id,
            scholarship_id=scholarship.scholarship_id,
            academic_year="2024-25",
            application_date=date(2024, 1, 1),
            application_status="Rejected",
        )
        correction_application = Application(
            student_id=own_student.student_id,
            scholarship_id=scholarship.scholarship_id,
            academic_year="2023-24",
            application_date=date(2023, 1, 1),
            application_status="Correction Required",
        )
        other_application = Application(
            student_id=other_student.student_id,
            scholarship_id=scholarship.scholarship_id,
            academic_year="2026-27",
            application_date=date(2026, 1, 1),
            application_status="Approved",
        )
        db.session.add_all(
            [
                own_application,
                approved_application,
                rejected_application,
                correction_application,
                other_application,
            ]
        )
        db.session.commit()
        own_application_id = own_application.application_id

    created = client.post(
        "/colleges",
        data={
            "college_name": "College One",
            "username": "CollegeOne",
            "password": "college-pass-123",
        },
    )
    assert created.status_code == 302
    with app_instance.app_context():
        account = College.query.filter_by(college_name="College One").one()
        assert account.username == "collegeone"
        assert account.check_password("college-pass-123")
        assert account.password_hash != "college-pass-123"

    duplicate = client.post(
        "/colleges",
        data={
            "college_name": " college one ",
            "username": "another-user",
            "password": "college-pass-123",
        },
    )
    assert duplicate.status_code == 200
    with app_instance.app_context():
        assert College.query.count() == 1

    college_client = app_instance.test_client()
    college_login_page = college_client.get("/college/login")
    assert b"College Portal Sign In" in college_login_page.data
    bad_login = college_client.post(
        "/college/login",
        data={"username": "collegeone", "password": "wrong-password"},
    )
    assert bad_login.status_code == 401
    login = college_client.post(
        "/college/login",
        data={"username": "COLLEGEONE", "password": "college-pass-123"},
    )
    assert login.status_code == 302
    dashboard = college_client.get("/college/dashboard")
    assert dashboard.status_code == 200
    assert b"Community Certificate Attached" in dashboard.data
    assert b"Application Status" in dashboard.data
    assert b"Application Status Overview" in dashboard.data
    assert b"Correction Requested" in dashboard.data

    college_payload = college_client.get("/api/college/applications").get_json()
    applications = college_payload["applications"]
    assert len(applications) == 4
    assert {application["student_name"] for application in applications} == {
        "College One Student"
    }
    assert any(application["account_no"] == "123456789012" for application in applications)
    assert college_payload["status_counts"] == {
        "approved": 1,
        "rejected": 1,
        "correction_required": 1,
    }
    assert college_client.get(
        "/api/college/applications?college=College%20Two"
    ).get_json()["applications"][0]["college"] == "College One"

    denied_status_change = college_client.patch(
        f"/api/applications/{own_application_id}/status",
        json={"application_status": "Approved"},
    )
    assert denied_status_change.status_code == 401
    assert college_client.get("/api/applications").status_code == 401

    admin_update = client.patch(
        f"/api/applications/{own_application_id}/status",
        json={"application_status": "Correction Required"},
    )
    assert admin_update.status_code == 200
    refreshed = college_client.get("/api/college/applications").get_json()[
        "status_counts"
    ]
    assert refreshed["correction_required"] == 2

    assert college_client.post("/college/logout").status_code == 302
    assert college_client.get("/api/college/applications").status_code == 401


def test_missing_income_certificate_is_not_a_verification_issue(client, app_instance):
    login_as_admin(client)
    with app_instance.app_context():
        student = Student(
            student_name="No Income Certificate",
            mobile_number="9876543210",
            college_name="Complete College",
            course="B.Com",
            current_year="II",
            location="Chennai",
            account_no="123456789012",
            ifsc_code="IDIB000T012",
            income_certificate_attached="No",
            community_certificate_attached="Yes",
        )
        db.session.add(student)
        db.session.commit()
        student_id = student.student_id

    dashboard = client.get("/verification")
    assert b"No Income Cert" not in dashboard.data
    results = client.get("/api/verification-audit").get_json()
    record = next(row for row in results["records"] if row["student_id"] == student_id)
    assert record["status"] == "valid"
    assert all("Income Certificate" not in issue for issue in record["issues"])
    assert "no_income_cert" not in results["summary"]


def test_bulk_delete_applications(client):
    login_as_admin(client)

    created_ids = []
    for index in range(1, 5):
        create_res = client.post(
            "/api/applications",
            data={
                "student_mode": "new",
                "student_name": f"Bulk Student {index}",
                "register_number": f"BULK{index}",
                "college_name": "Bulk College",
                "department": "Computer Science",
                "degree": "B.Tech",
                "current_year": "I",
                "mobile_number": f"988880000{index}",
                "community_certificate_attached": "Yes",
                "income_certificate_attached": "Yes",
                "percentage_grade": "90%",
                "academic_year": "II" if index == 4 else "I",
                "application_status": "Pending",
            },
            content_type="multipart/form-data",
        )
        assert create_res.status_code == 201
        created_application = create_res.get_json()["application"]
        assert created_application["percentage_grade"] == "90%"
        assert created_application["display_percentage_grade"] == "90"
        created_ids.append(created_application["application_id"])

    delete_res = client.post(
        "/api/applications/bulk",
        json={"action": "delete", "application_ids": created_ids},
    )
    assert delete_res.status_code == 200
    assert delete_res.get_json()["deleted_count"] == 4
    archived = client.get("/api/deleted-applications?academic_year=I").get_json()
    assert archived["total"] == 3
    assert client.get("/api/deleted-applications?academic_year=II").get_json()[
        "total"
    ] == 1
    assert client.get("/api/applications?academic_year=I").get_json()["total_filtered"] == 0

    restore_res = client.post(
        f"/api/deleted-applications/{archived['applications'][0]['deleted_record_id']}/restore"
    )
    assert restore_res.status_code == 200
    assert client.get("/api/deleted-applications?academic_year=I").get_json()["total"] == 2
    assert client.get("/api/applications?academic_year=I").get_json()["total_filtered"] == 1

    assert client.post(
        "/api/applications/bulk",
        json={"action": "merge", "application_ids": created_ids[:2]},
    ).status_code == 400


def test_merge_selected_duplicate_students_preserves_applications_and_documents(
    client, app_instance
):
    login_as_admin(client)
    with app_instance.app_context():
        scholarship_id = Scholarship.query.first().scholarship_id
        older_student = Student(
            register_number="DUPLICATE-OLDER",
            student_name="Duplicate Student",
            mobile_number="9876500010",
            college_name="Duplicate College",
            current_year="II",
            email="older@student.example",
        )
        newer_student = Student(
            register_number="DUPLICATE-NEWER",
            student_name="Duplicate Student",
            mobile_number="9876500010",
            college_name="Duplicate College",
            current_year="II",
        )
        unrelated_student = Student(
            student_name="Different Student",
            mobile_number="9876500011",
            college_name="Different College",
            current_year="II",
        )
        db.session.add_all([older_student, newer_student, unrelated_student])
        db.session.flush()
        older_application = Application(
            student_id=older_student.student_id,
            sr_no=392,
            scholarship_id=scholarship_id,
            academic_year="I",
            application_date=date.today(),
            cgpa=85,
            percentage_grade="85%",
        )
        newer_application = Application(
            student_id=newer_student.student_id,
            sr_no=392,
            scholarship_id=scholarship_id,
            academic_year="I",
            application_date=date.today(),
            cgpa=85,
            percentage_grade="85%",
        )
        db.session.add_all([older_application, newer_application])
        db.session.flush()
        db.session.add_all(
            [
                Document(
                    application_id=older_application.application_id,
                    document_name="Older certificate",
                    document_path="documents/older.pdf",
                ),
                Document(
                    application_id=newer_application.application_id,
                    document_name="Newer certificate",
                    document_path="documents/newer.pdf",
                ),
                VerificationHistory(
                    student_id=older_student.student_id,
                    issue="Manual review",
                    action="reviewed",
                    performed_by="admin",
                ),
            ]
        )
        db.session.commit()
        older_id = older_student.student_id
        newer_id = newer_student.student_id
        unrelated_id = unrelated_student.student_id
        newest_application_id = newer_application.application_id

    single_selection = client.post(
        "/api/verification-audit/duplicates/merge",
        json={"student_ids": [older_id]},
    )
    assert single_selection.status_code == 400

    unrelated_selection = client.post(
        "/api/verification-audit/duplicates/merge",
        json={"student_ids": [older_id, unrelated_id]},
    )
    assert unrelated_selection.status_code == 400

    merge_response = client.post(
        "/api/verification-audit/duplicates/merge",
        json={"student_ids": [older_id, newer_id]},
    )
    assert merge_response.status_code == 200
    assert merge_response.get_json()["kept_student_id"] == newer_id

    with app_instance.app_context():
        assert db.session.get(Student, older_id) is None
        keeper = db.session.get(Student, newer_id)
        assert keeper.email == "older@student.example"
        assert [app.application_id for app in keeper.applications] == [
            newest_application_id
        ]
        assert {
            document.document_name for document in keeper.applications[0].documents
        } == {"Older certificate", "Newer certificate"}
        history = VerificationHistory.query.one()
        assert history.student_id == newer_id


def test_verification_duplicates_require_exact_dashboard_rows_for_selected_year(
    client, app_instance
):
    login_as_admin(client)
    with app_instance.app_context():
        students = [
            Student(
                register_number=f"EXACT-{index}",
                student_name="Exact Match",
                location="Chennai",
                mobile_number="9876543210",
                account_no="123456789012",
                bank_name="Test Bank",
                bank_branch="Main Branch",
                ifsc_code="TEST0001234",
                college_name="Exact College",
                course="B.Tech",
                current_year="II",
                community="BC",
                community_certificate_attached="Yes",
                income="100000",
                income_certificate_attached="Yes",
            )
            for index in range(1, 6)
        ]
        students[3].bank_branch = "Different Branch"
        students[4].student_name = "Only One Student"
        db.session.add_all(students)
        db.session.flush()

        statuses = ("Pending", "Pending", "Approved", "Pending")
        db.session.add_all(
            [
                Application(
                    student_id=student.student_id,
                    sr_no=392,
                    academic_year="2025",
                    application_date=date(2025, 6, 1),
                    cgpa=85,
                    percentage_grade="85%",
                    application_status=status,
                )
                for student, status in zip(students, statuses)
            ]
        )
        repeated_applications = [
            Application(
                student_id=students[4].student_id,
                sr_no=500,
                academic_year="2025",
                application_date=date(2025, 6, 1),
                cgpa=85,
                percentage_grade="85%",
                application_status="Pending",
            )
            for _ in range(2)
        ]
        db.session.add_all(repeated_applications)
        db.session.flush()
        db.session.add_all(
            [
                Document(
                    application_id=application.application_id,
                    document_name=f"Duplicate document {index}",
                    document_path=f"documents/duplicate-{index}.pdf",
                )
                for index, application in enumerate(repeated_applications, start=1)
            ]
        )
        db.session.commit()
        exact_student_ids = {students[0].student_id, students[1].student_id}
        repeated_student_id = students[4].student_id

    response = client.get(
        "/api/verification-audit?academic_year=2025&issue=duplicates"
    )
    assert response.status_code == 200
    records = response.get_json()["records"]
    assert len(records) == 4
    assert {
        record["student_id"]
        for record in records
        if record["student_id"] != repeated_student_id
    } == exact_student_ids
    repeated_application_ids = {
        record["application_id"]
        for record in records
        if record["student_id"] == repeated_student_id
    }
    assert len(repeated_application_ids) == 2
    exact_application_ids = {
        record["application_id"]
        for record in records
        if record["student_id"] in exact_student_ids
    }
    merge_response = client.post(
        "/api/verification-audit/duplicates/merge?academic_year=2025",
        json={"application_ids": sorted(exact_application_ids)},
    )
    assert merge_response.status_code == 200
    repeated_merge = client.post(
        "/api/verification-audit/duplicates/merge?academic_year=2025",
        json={"application_ids": sorted(repeated_application_ids)},
    )
    assert repeated_merge.status_code == 200
    with app_instance.app_context():
        remaining_application = Application.query.filter_by(
            student_id=repeated_student_id, academic_year="2025"
        ).one()
        assert {
            document.document_name for document in remaining_application.documents
        } == {"Duplicate document 1", "Duplicate document 2"}


def test_empty_dashboard_stats_and_filters(client):
    login_as_admin(client)

    res = client.get("/api/applications")
    assert res.status_code == 200
    data = res.get_json()
    assert data["stats"]["total_applications"] == 0
    assert data["stats"]["approved_applications"] == 0
    assert data["stats"]["correction_required_applications"] == 0
    assert data["stats"]["pending_applications"] == 0
    assert data["stats"]["rejected_applications"] == 0

    r_name = client.get("/api/applications?student_name=Demo")
    assert r_name.get_json()["total_filtered"] == 0

    r_st_acct = client.get("/api/students?account_no=501928374650")
    assert r_st_acct.get_json()["students"] == []


def test_admin_application_approval_workflow(client):
    assert client.get("/api/applications").status_code == 401
    assert client.patch(
        "/api/applications/1/approval", json={"action": "approve"}
    ).status_code == 401
    login_as_admin(client)
    dashboard = client.get("/dashboard")
    assert b"Approval Actions" in dashboard.data
    assert b"Approval Status" not in dashboard.data
    assert b'id="approvalTableBody"' not in dashboard.data
    assert b"Correction Required" in dashboard.data

    for index in range(1, 4):
        create_res = client.post(
            "/api/applications",
            data={
                "student_mode": "new",
                "student_name": f"Workflow Student {index}",
                "register_number": f"WORKFLOW{index}",
                "college_name": "Workflow College",
                "department": "Computer Science",
                "degree": "B.Tech",
                "current_year": "I",
                "mobile_number": f"987650000{index}",
                "community_certificate_attached": "Yes",
                "income_certificate_attached": "Yes",
                "percentage_grade": "85%",
                "academic_year": "I",
                "application_status": "Pending",
            },
            content_type="multipart/form-data",
        )
        assert create_res.status_code == 201

    all_res = client.get("/api/applications")
    assert all_res.status_code == 200
    applications = all_res.get_json()["applications"]
    assert len(applications) == 3
    assert all("approval_status" not in application for application in applications)

    approve_id, reject_id, correction_id = [
        application["application_id"] for application in applications[:3]
    ]

    approve_res = client.patch(
        f"/api/applications/{approve_id}/approval",
        json={"action": "approve"},
    )
    assert approve_res.status_code == 200
    approved = approve_res.get_json()["application"]
    assert approved["application_status"] == "Approved"
    assert approved["reviewed_by_admin_username"] == "admin"
    assert approved["reviewed_by_admin_id"] is not None
    assert approved["reviewed_at"]

    reject_res = client.patch(
        f"/api/applications/{reject_id}/approval",
        json={"action": "reject"},
    )
    assert reject_res.status_code == 200
    rejected = reject_res.get_json()["application"]
    assert rejected["application_status"] == "Rejected"
    assert rejected["rejection_reason"] == ""
    assert rejected["admin_remarks"] == ""

    reject_with_reason_res = client.patch(
        f"/api/applications/{reject_id}/approval",
        json={"action": "reject", "rejection_reason": "Required certificate is missing."},
    )
    assert reject_with_reason_res.status_code == 200
    rejected = reject_with_reason_res.get_json()["application"]
    assert rejected["application_status"] == "Rejected"
    assert rejected["rejection_reason"] == "Required certificate is missing."
    assert rejected["admin_remarks"] == "Required certificate is missing."

    correction_res = client.patch(
        f"/api/applications/{correction_id}/approval",
        json={"action": "request_correction"},
    )
    assert correction_res.status_code == 200
    correction = correction_res.get_json()["application"]
    assert correction["application_status"] == "Correction Required"
    assert correction["approval_remarks"] == ""
    assert correction["admin_remarks"] == ""
    stats_res = client.get("/api/applications")
    assert stats_res.get_json()["stats"]["pending_applications"] == 0
    assert stats_res.get_json()["stats"]["correction_required_applications"] == 1

    correction_with_remarks_res = client.patch(
        f"/api/applications/{correction_id}/approval",
        json={
            "action": "request_correction",
            "admin_remarks": "Upload a readable income certificate.",
        },
    )
    assert correction_with_remarks_res.status_code == 200
    correction = correction_with_remarks_res.get_json()["application"]
    assert correction["application_status"] == "Correction Required"
    assert correction["approval_remarks"] == "Upload a readable income certificate."
    assert correction["admin_remarks"] == "Upload a readable income certificate."
    correction_detail = client.get(f"/applications/{correction_id}")
    assert correction_detail.status_code == 200
    assert b"Correction Required" in correction_detail.data
    assert b"correction-status-remarks" in correction_detail.data
    assert b"Upload a readable income certificate." in correction_detail.data

    correction_filter = client.get("/api/applications?status=Correction+Required")
    assert [app["application_id"] for app in correction_filter.get_json()["applications"]] == [
        correction_id
    ]
    rejected_filter = client.get("/api/applications?status=Rejected")
    assert [app["application_id"] for app in rejected_filter.get_json()["applications"]] == [
        reject_id
    ]


def test_approval_fields_migrate_on_existing_database(app_instance):
    from sqlalchemy import inspect, text

    from routes.helpers import ensure_schema_columns

    with app_instance.app_context():
        for column in (
            "approval_remarks",
            "rejection_reason",
            "reviewed_by_admin_id",
            "reviewed_by_admin_username",
            "reviewed_at",
        ):
            db.session.execute(text(f"ALTER TABLE applications DROP COLUMN {column}"))
        db.session.commit()

        ensure_schema_columns()

        columns = {column["name"] for column in inspect(db.engine).get_columns("applications")}
        assert {
            "approval_remarks",
            "rejection_reason",
            "reviewed_by_admin_id",
            "reviewed_by_admin_username",
            "reviewed_at",
        }.issubset(columns)


def test_scholarship_column_migrates_to_nullable_on_existing_sqlite_database(
    app_instance,
):
    from sqlalchemy import MetaData, inspect, text
    from sqlalchemy.schema import CreateIndex, CreateTable

    from routes.helpers import ensure_schema_columns

    with app_instance.app_context():
        student = Student(
            student_name="Existing Assigned Student",
            mobile_number="9876501100",
            college_name="Existing College",
            current_year="II",
        )
        db.session.add(student)
        db.session.flush()
        application = Application(
            student_id=student.student_id,
            scholarship_id=Scholarship.query.first().scholarship_id,
            academic_year="II",
            application_date=date.today(),
        )
        db.session.add(application)
        db.session.commit()
        application_id = application.application_id
        existing_row = db.session.execute(
            text("SELECT * FROM applications WHERE application_id = :id"),
            {"id": application_id},
        ).mappings().one()
        db.session.commit()

        legacy_metadata = MetaData()
        for table in db.metadata.sorted_tables:
            table.to_metadata(legacy_metadata)
        legacy_table = legacy_metadata.tables["applications"]
        legacy_table.c.scholarship_id.nullable = False
        columns = list(existing_row.keys())
        column_sql = ", ".join(f'"{column}"' for column in columns)
        values_sql = ", ".join(f":{column}" for column in columns)

        with db.engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
            connection.commit()
            with connection.begin():
                connection.exec_driver_sql("DROP TABLE applications")
                connection.execute(CreateTable(legacy_table))
                for index in legacy_table.indexes:
                    connection.execute(CreateIndex(index))
                connection.execute(
                    text(
                        f"INSERT INTO applications ({column_sql}) "
                        f"VALUES ({values_sql})"
                    ),
                    dict(existing_row),
                )
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.commit()

        ensure_schema_columns()

        scholarship_column = next(
            column
            for column in inspect(db.engine).get_columns("applications")
            if column["name"] == "scholarship_id"
        )
        assert scholarship_column["nullable"] is True
        migrated_application = db.session.get(Application, application_id)
        assert migrated_application.scholarship_id is not None
        assert db.session.execute(text("PRAGMA foreign_key_check")).all() == []


def test_create_edit_status_delete_application_and_duplicate_guard(client, app_instance):
    login_as_admin(client)

    with app_instance.app_context():
        sch = Scholarship.query.first()
        sch_id = sch.scholarship_id

    payload = {
        "student_mode": "new",
        "student_name": "Kavya Menon",
        "register_number": "24CSE9999",
        "date_of_birth": "2005-06-15",
        "gender": "Female",
        "mobile_number": "9876501234",
        "account_no": "112233445566",
        "email": "kavya.menon@student.edu",
        "address": "12 Lake View Road, Mysuru",
        "college_name": "Mysuru Institute of Technology",
        "department": "Computer Science & Engineering",
        "degree": "B.Tech",
        "current_year": "2nd Year",
        "scholarship_id": str(sch_id),
        "academic_year": "III",
        "application_date": "2025-09-20",
        "cgpa": "9.10",
        "scholarship_amount": "45000",
        "application_status": "Pending",
        "admin_remarks": "Initial submission",
        "doc_bonafide": (io.BytesIO(b"%PDF-1.4\n%%EOF\n"), "bonafide.pdf"),
    }

    create_res = client.post("/api/applications", data=payload, content_type="multipart/form-data")
    assert create_res.status_code == 201
    created = create_res.get_json()["application"]
    new_app_id = created["application_id"]
    new_student_id = created["student_id"]
    assert created["display_percentage_grade"] == "9.10"
    assert len(created["documents"]) == 1
    assert create_res.get_json()["stats"]["total_applications"] == 1
    assert create_res.get_json()["stats"]["pending_applications"] == 1

    # Duplicate application for same student, scholarship, and academic_year must be blocked (409)
    dup_payload = {
        "student_mode": "existing",
        "student_id": str(new_student_id),
        "scholarship_id": str(sch_id),
        "academic_year": "III",
        "application_date": "2025-09-21",
        "cgpa": "9.10",
    }
    dup_res = client.post("/api/applications", json=dup_payload)
    assert dup_res.status_code == 409

    # Approve and verify stats update dynamically
    status_res = client.patch(
        f"/api/applications/{new_app_id}/status",
        json={"application_status": "Approved", "admin_remarks": "All verified"},
    )
    assert status_res.status_code == 200
    assert status_res.get_json()["stats"]["approved_applications"] == 1
    assert status_res.get_json()["stats"]["pending_applications"] == 0

    # View and download uploaded document
    doc_id = created["documents"][0]["document_id"]
    view_res = client.get(f"/documents/{doc_id}/view")
    assert view_res.status_code == 200
    dl_res = client.get(f"/documents/{doc_id}/download")
    assert dl_res.status_code == 200
    assert "attachment" in dl_res.headers.get("Content-Disposition", "")

    # Edit application + student
    edit_payload = dict(payload)
    edit_payload["student_name"] = "Kavya M."
    edit_payload["cgpa"] = "9.35"
    del edit_payload["doc_bonafide"]
    edit_res = client.put(
        f"/api/applications/{new_app_id}",
        data=edit_payload,
        content_type="multipart/form-data",
    )
    assert edit_res.status_code == 200
    assert edit_res.get_json()["application"]["student"]["student_name"] == "Kavya M."

    # Student details & directory pages render cleanly
    assert client.get(f"/applications/{new_app_id}").status_code == 200
    assert client.get(f"/students/{new_student_id}").status_code == 200
    schemes_page = client.get("/students")
    assert schemes_page.status_code == 200
    assert b"Available Scholarship Schemes" in schemes_page.data
    assert b'data-scheme-action="edit"' in schemes_page.data
    assert b'data-scheme-action="delete"' in schemes_page.data
    assert b"Add Scholarship Scheme" in schemes_page.data
    assert b"Registered Students" not in schemes_page.data
    assert b"Search Students" not in schemes_page.data
    dashboard_page = client.get("/dashboard")
    for column in (
        "Sr.No.",
        "Location",
        "College",
        "Student Name",
        "Course",
        "Year",
        "Community",
        "Community Certificate Attached",
        "Income",
        "Income Certificate Attached",
        "Percentage / Grade (CGPA)",
        "Bank Name",
        "Bank Location/ Branch",
        "Account No.",
        "IFSCCode",
        "Mobile number",
    ):
        assert column.encode() in dashboard_page.data

    # Delete application
    del_res = client.delete(f"/api/applications/{new_app_id}")
    assert del_res.status_code == 200
    assert del_res.get_json()["stats"]["total_applications"] == 0
    deleted_page = client.get("/deleted-records?academic_year=III")
    assert deleted_page.status_code == 200
    deleted_records = client.get(
        "/api/deleted-applications?academic_year=III"
    ).get_json()["applications"]
    assert len(deleted_records) == 1
    restored = client.post(
        f"/api/deleted-applications/{deleted_records[0]['deleted_record_id']}/restore"
    )
    assert restored.status_code == 200
    restored_documents = restored.get_json()["application"]["documents"]
    assert len(restored_documents) == 1
    assert client.get(
        f"/documents/{restored_documents[0]['document_id']}/view"
    ).status_code == 200
    assert client.get("/api/applications?academic_year=III").get_json()[
        "total_filtered"
    ] == 1


def test_applications_remain_unassigned_until_admin_selects_a_scheme(client, app_instance):
    login_as_admin(client)
    created = client.post(
        "/api/applications",
        json={
            "student_mode": "new",
            "student_name": "Unassigned Student",
            "mobile_number": "9876509999",
            "college_name": "Unassigned College",
            "current_year": "I",
            "academic_year": "I",
            "cgpa": "85",
        },
    )
    assert created.status_code == 201
    application = created.get_json()["application"]
    assert application["scholarship_id"] is None
    assert application["scholarship"] is None
    application_id = application["application_id"]

    listed = client.get("/api/applications?student_name=Unassigned+Student")
    assert listed.status_code == 200
    assert [row["application_id"] for row in listed.get_json()["applications"]] == [
        application_id
    ]
    details = client.get(f"/applications/{application_id}")
    assert details.status_code == 200
    assert b"Unassigned" in details.data
    dashboard = client.get("/dashboard")
    assert b"Unassigned \xe2\x80\x94 assign later" in dashboard.data

    with app_instance.app_context():
        scholarship_id = Scholarship.query.first().scholarship_id

    assigned = client.put(
        f"/api/applications/{application_id}",
        json={
            "scholarship_id": scholarship_id,
            "academic_year": "I",
            "cgpa": "85",
        },
    )
    assert assigned.status_code == 200
    assert assigned.get_json()["application"]["scholarship_id"] == scholarship_id

    unchanged = client.put(
        f"/api/applications/{application_id}",
        json={"academic_year": "I", "cgpa": "85"},
    )
    assert unchanged.status_code == 200
    assert unchanged.get_json()["application"]["scholarship_id"] == scholarship_id

    unassigned = client.put(
        f"/api/applications/{application_id}",
        json={"scholarship_id": "", "academic_year": "I", "cgpa": "85"},
    )
    assert unassigned.status_code == 200
    assert unassigned.get_json()["application"]["scholarship_id"] is None


def test_student_crud_scholarships_sorting_and_validation(client, app_instance):
    login_as_admin(client)

    # Sorting and quick search
    sort_res = client.get("/api/applications?sort_by=student_name&sort_dir=asc&quick_search=Engineering")
    assert sort_res.status_code == 200
    names = [a["student"]["student_name"] for a in sort_res.get_json()["applications"]]
    assert names == sorted(names)

    # Validation error check
    bad_student = client.post(
        "/api/students",
        json={
            "student_name": "Bad Input",
            "register_number": "24TEST01",
            "date_of_birth": "2099-01-01",
            "gender": "Invalid",
            "mobile_number": "123",
            "email": "not-an-email",
            "address": "Test",
            "college_name": "Test College",
            "department": "CSE",
            "degree": "B.Tech",
            "current_year": "1st Year",
        },
    )
    assert bad_student.status_code == 400

    # Valid student CRUD
    ok_student = client.post(
        "/api/students",
        json={
            "student_name": "Meera Iyer",
            "register_number": "24CSE8888",
            "date_of_birth": "2005-04-10",
            "gender": "Female",
            "mobile_number": "9876543219",
            "account_no": "998877665544",
            "email": "meera.iyer@student.edu",
            "address": "22 Mylapore, Chennai",
            "college_name": "Anna Institute of Engineering",
            "department": "Computer Science & Engineering",
            "degree": "B.Tech",
            "current_year": "2nd Year",
        },
    )
    assert ok_student.status_code == 201
    sid = ok_student.get_json()["student"]["student_id"]

    # Update student
    upd_student = client.put(
        f"/api/students/{sid}",
        json={
            "student_name": "Meera S. Iyer",
            "register_number": "24CSE8888",
            "date_of_birth": "2005-04-10",
            "gender": "Female",
            "mobile_number": "9876543219",
            "account_no": "998877665500",
            "email": "meera.iyer@student.edu",
            "address": "22 Mylapore, Chennai",
            "college_name": "Anna Institute of Engineering",
            "department": "Computer Science & Engineering",
            "degree": "B.Tech",
            "current_year": "3rd Year",
        },
    )
    assert upd_student.status_code == 200
    assert upd_student.get_json()["student"]["current_year"] == "3rd Year"
    assert upd_student.get_json()["student"]["account_no"] == "998877665500"

    # Add scholarship scheme
    sch_res = client.post(
        "/api/scholarships",
        json={
            "scholarship_name": "Rural Talent Scholarship",
            "scholarship_category": "Need-Based",
            "scholarship_description": "Support for rural undergraduates.",
        },
    )
    assert sch_res.status_code == 201
    new_scheme = sch_res.get_json()["scholarship"]
    schemes_page = client.get("/students")
    assert b"Rural Talent Scholarship" in schemes_page.data
    assert b"Need-Based" in schemes_page.data
    dashboard_page = client.get("/dashboard")
    assert b'id="nsScholarship"' in dashboard_page.data
    assert (
        f'<option value="{new_scheme["scholarship_id"]}">Rural Talent Scholarship</option>'.encode()
        in dashboard_page.data
    )

    # Delete student
    del_student = client.delete(f"/api/students/{sid}")
    assert del_student.status_code == 200


def test_scholarship_scheme_edit_and_delete_protects_assigned_applications(
    client, app_instance
):
    login_as_admin(client)
    created = client.post(
        "/api/scholarships",
        json={
            "scholarship_name": "Scheme To Manage",
            "scholarship_category": "Merit",
            "scholarship_description": "Original description",
        },
    )
    assert created.status_code == 201
    scholarship_id = created.get_json()["scholarship"]["scholarship_id"]

    updated = client.put(
        f"/api/scholarships/{scholarship_id}",
        json={
            "scholarship_name": "Updated Scheme",
            "scholarship_category": "Need-Based",
            "scholarship_description": "Updated description",
        },
    )
    assert updated.status_code == 200
    assert updated.get_json()["scholarship"]["scholarship_name"] == "Updated Scheme"

    with app_instance.app_context():
        student = Student(
            student_name="Scheme Assigned Student",
            mobile_number="9876543201",
            college_name="Scheme College",
            current_year="I",
        )
        db.session.add(student)
        db.session.flush()
        application = Application(
            student_id=student.student_id,
            scholarship_id=scholarship_id,
            academic_year="2026-27",
            application_date=date.today(),
        )
        db.session.add(application)
        db.session.commit()
        application_id = application.application_id

    blocked_delete = client.delete(f"/api/scholarships/{scholarship_id}")
    assert blocked_delete.status_code == 409
    assert "assigned to 1 application" in blocked_delete.get_json()["error"]

    with app_instance.app_context():
        db.session.delete(db.session.get(Application, application_id))
        db.session.commit()

    deleted = client.delete(f"/api/scholarships/{scholarship_id}")
    assert deleted.status_code == 200
    assert deleted.get_json()["message"] == "Scholarship deleted successfully."


def test_csrf_protection_and_path_traversal_guard():
    from routes.helpers import safe_resolve_upload

    with tempfile.TemporaryDirectory() as tmpdir:
        class CsrfTestConfig(TestConfig):
            WTF_CSRF_ENABLED = True
            UPLOAD_FOLDER = tmpdir
            PHOTO_UPLOAD_FOLDER = os.path.join(tmpdir, "photos")
            DOCUMENT_UPLOAD_FOLDER = os.path.join(tmpdir, "documents")
            SQLALCHEMY_DATABASE_URI = f"sqlite:///{os.path.join(tmpdir, 'csrf.db')}"

        app = create_app(CsrfTestConfig, init_db=True)
        c = app.test_client()

        # Login POST without CSRF token must be rejected with 403
        res = c.post(
            "/login",
            data={
                "username": "admin",
                "password": app.config["DEFAULT_ADMIN_PASSWORD"],
            },
        )
        assert res.status_code == 403

        with app.app_context():
            assert safe_resolve_upload("../../Windows/System32/drivers/etc/hosts") is None
            assert safe_resolve_upload("documents/sample.pdf") is not None
            db.session.remove()
            db.engine.dispose()


def test_csv_import_batches_database_lookups(client, app_instance):
    login_as_admin(client)
    with app_instance.app_context():
        scholarship = Scholarship.query.first()
        scholarship_id = scholarship.scholarship_id
        for index in range(5):
            student = Student(
                student_name=f"Batch Import Student {index}",
                college_name="Batch Import College",
                mobile_number=f"998800000{index}",
                current_year="II",
            )
            db.session.add(student)
            db.session.flush()
            db.session.add(
                Application(
                    student_id=student.student_id,
                    scholarship_id=scholarship.scholarship_id,
                    academic_year="2025",
                    application_date=date(2025, 1, 1),
                    cgpa=80,
                )
            )
        db.session.commit()
        engine = db.engine

    statements = []

    def record_selects(connection, cursor, statement, parameters, context, executemany):
        normalized = " ".join(statement.lower().split())
        if normalized.startswith("select"):
            statements.append(normalized)

    event.listen(engine, "before_cursor_execute", record_selects)
    rows = [
        "Student Name,College,Year,Mobile Number,Percentage / Grade (CGPA)",
        *[
            f"Batch Import Student {index},Batch Import College,II,998800000{index},80"
            for index in range(5)
        ],
    ]
    try:
        response = client.post(
            "/api/applications/upload-csv",
            data={
                "csv_file": (io.BytesIO("\n".join(rows).encode()), "batch_2025.csv"),
                "scholarship_id": str(scholarship_id),
            },
            content_type="multipart/form-data",
        )
    finally:
        event.remove(engine, "before_cursor_execute", record_selects)

    assert response.status_code == 200
    assert response.get_json()["updated_count"] == 5
    assert sum(" from students " in f" {sql} " for sql in statements) == 1
    assert sum(" from applications " in f" {sql} " for sql in statements) <= 3


def test_csv_upload_and_excel_export(client, app_instance):
    from openpyxl import load_workbook
    from routes.helpers import EXCEL_COLUMNS

    login_as_admin(client)

    csv_content = (
        "Sr.No.,Location,College,Student Name,Course,Year,Community,"
        "Community Certificate Attached,Income,Income Certifcate Attached,"
        "Percentage / Grade (CGPA),Bank Name,Bank Location/ Branch,Account No.,IFSCCode,Mobile number\n"
        "9,Madurai,Madurai Institute of Engineering,Karthik Raja,B.E. CSE,3rd Year,BC,Yes,"
        "180000,Yes,89.5%,Indian Bank,Tallakulam Madurai,654321098765,IDIB000T012,9876512340\n"
    ).encode("utf-8")

    upload_res = client.post(
        "/api/applications/upload-csv",
        data={
            "csv_file": (io.BytesIO(csv_content), "students_2025.csv"),
            "academic_year": "2025",
            "application_status": "Pending",
        },
        content_type="multipart/form-data",
    )
    assert upload_res.status_code == 200
    payload = upload_res.get_json()
    assert payload["created_count"] == 1
    assert payload["stats"]["total_applications"] == 1
    imported_applications = client.get(
        "/api/applications?student_name=Karthik+Raja"
    ).get_json()["applications"]
    assert len(imported_applications) == 1
    assert imported_applications[0]["scholarship_id"] is None
    assert imported_applications[0]["scholarship"] is None

    with app_instance.app_context():
        scholarship_id = Scholarship.query.first().scholarship_id
    assigned_csv = (
        "Student Name,College,Year,Mobile Number,Percentage / Grade (CGPA)\n"
        "Assigned Import Student,Assigned College,II,9876512340,88\n"
    ).encode("utf-8")
    assigned_import = client.post(
        "/api/applications/upload-csv",
        data={
            "csv_file": (io.BytesIO(assigned_csv), "assigned_2025.csv"),
            "academic_year": "2025",
            "scholarship_id": str(scholarship_id),
        },
        content_type="multipart/form-data",
    )
    assert assigned_import.status_code == 200
    imported_assigned = client.get(
        "/api/applications?student_name=Assigned+Import+Student"
    ).get_json()["applications"]
    assert imported_assigned[0]["scholarship_id"] == scholarship_id

    # Verify exported Excel has exact 16 column headers and the imported row
    exp_res = client.get("/api/applications/export-excel?student_name=Karthik+Raja")
    assert exp_res.status_code == 200
    wb = load_workbook(io.BytesIO(exp_res.data))
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    assert list(rows[0]) == EXCEL_COLUMNS
    assert rows[1][1] == "Madurai"
    assert rows[1][3] == "Karthik Raja"
    assert rows[1][10] == "89.5%"
    assert rows[1][13] == "654321098765"
    assert rows[1][14] == "IDIB000T012"
    assert rows[1][15] == "9876512340"

    with app_instance.app_context():
        report = ExportReport.query.one()
        report_id = report.report_id
        assert report.record_count == 1
        assert report.filters == {"student_name": "Karthik Raja"}

    reports_page = client.get("/reports")
    assert reports_page.status_code == 200
    assert b"Scholarship Reports &amp; Exports" in reports_page.data
    assert b"Report Filters" in reports_page.data
    assert b"Complete Student Report" in reports_page.data
    assert b"student_scholarship_details_" in reports_page.data
    saved_export = client.get(f"/reports/exports/{report_id}/download")
    assert saved_export.status_code == 200
    assert saved_export.data == exp_res.data

    latest_res = client.get("/api/applications/latest-import")
    assert latest_res.status_code == 200
    assert latest_res.get_json()["count"] == 1

    delete_res = client.delete("/api/applications/latest-import")
    assert delete_res.status_code == 200
    assert delete_res.get_json()["deleted_count"] == 1
    assert client.get("/api/applications/latest-import").get_json()["count"] == 0
    deleted_import = client.get(
        "/api/deleted-applications?academic_year=2025"
    ).get_json()["applications"]
    assert len(deleted_import) == 1
    assert client.post(
        f"/api/deleted-applications/{deleted_import[0]['deleted_record_id']}/restore"
    ).status_code == 200

    # Verify CSV and XLSX template downloads
    assert client.get("/api/applications/csv-template").status_code == 200
    assert client.get("/api/applications/csv-template?format=xlsx").status_code == 200


def test_excel_export_keeps_untrusted_text_as_literal(client):
    from openpyxl import load_workbook

    login_as_admin(client)
    csv_content = (
        "Student Name,College,Year,Mobile Number,Percentage / Grade (CGPA)\n"
        "=1+1,Formula Test College,II,9876543210,80\n"
    ).encode("utf-8")
    uploaded = client.post(
        "/api/applications/upload-csv",
        data={
            "csv_file": (io.BytesIO(csv_content), "formula_2025.csv"),
            "academic_year": "2025",
        },
        content_type="multipart/form-data",
    )
    assert uploaded.status_code == 200

    exported = client.get(
        "/api/applications/export-excel?student_name=%3D1%2B1"
    )
    assert exported.status_code == 200
    worksheet = load_workbook(io.BytesIO(exported.data)).active

    assert worksheet["D2"].value == "=1+1"
    assert worksheet["D2"].data_type == "s"
    assert not any(
        cell.data_type == "f"
        for row in worksheet.iter_rows()
        for cell in row
    )


def test_year_named_csv_upload_filters_dashboard_stats_and_exports(client, app_instance):
    from openpyxl import load_workbook

    login_as_admin(client)

    def upload_year(filename, student_name, mobile_number, year):
        csv_content = (
            "Student Name,College,Year,Mobile Number,Percentage / Grade (CGPA),Academic Year\n"
            f"{student_name},Year College,II,{mobile_number},88,1999\n"
        ).encode("utf-8")
        return client.post(
            "/api/applications/upload-csv",
            data={
                "csv_file": (io.BytesIO(csv_content), filename),
                "academic_year": year,
            },
            content_type="multipart/form-data",
        )

    imported_2025 = upload_year(
        "scholarship_2025.csv", "Student 2025", "9876502025", "2025"
    )
    assert imported_2025.status_code == 200
    assert imported_2025.get_json()["academic_year"] == "2025"
    assert "Academic year 2025" in imported_2025.get_json()["message"]
    first_dashboard = client.get("/dashboard")
    assert b'<option value="2025" selected>2025</option>' in first_dashboard.data

    imported_2026 = upload_year(
        "scholarship_2026.csv", "Student 2026", "9876502026", "2026"
    )
    assert imported_2026.status_code == 200
    assert imported_2026.get_json()["academic_year"] == "2026"
    assert imported_2026.get_json()["created_count"] == 1

    dashboard = client.get("/dashboard")
    assert b'<option value="2026" selected>2026</option>' in dashboard.data
    assert b'value="2025"' in dashboard.data
    assert b">2025</option>" in dashboard.data
    dashboard_2025 = client.get("/dashboard?academic_year=2025")
    for route in ("dashboard", "reports", "verification", "history"):
        assert f'href="/{route}?academic_year=2025"'.encode() in dashboard_2025.data

    reports_2025 = client.get("/reports?academic_year=2025")
    assert b"Showing records for academic year 2025." in reports_2025.data
    assert b"Student 2025" in reports_2025.data
    assert b"Student 2026" not in reports_2025.data
    verification_2025 = client.get("/api/verification-audit?academic_year=2025").get_json()
    assert [row["student_name"] for row in verification_2025["records"]] == [
        "Student 2025"
    ]

    available_years = client.get("/api/filters/options").get_json()[
        "academic_years"
    ]
    assert available_years == ["2026", "2025"]
    assert all(year.isdigit() and len(year) == 4 for year in available_years)

    all_2025 = client.get("/api/applications?academic_year=2025").get_json()
    assert [row["student"]["student_name"] for row in all_2025["applications"]] == [
        "Student 2025"
    ]
    assert all_2025["stats"]["total_applications"] == 1
    assert all_2025["stats"]["pending_applications"] == 1

    application_2025_id = all_2025["applications"][0]["application_id"]
    approved_2025 = client.patch(
        f"/api/applications/{application_2025_id}/status",
        json={"application_status": "Approved"},
    )
    assert approved_2025.status_code == 200
    scoped_stats = client.get("/api/dashboard/stats?academic_year=2025").get_json()
    assert scoped_stats["total_applications"] == 1
    assert scoped_stats["approved_applications"] == 1
    assert scoped_stats["pending_applications"] == 0

    combined_filter = client.get(
        "/api/applications?academic_year=2025&student_name=Student+2025"
    ).get_json()
    assert len(combined_filter["applications"]) == 1
    assert client.get(
        "/api/applications?academic_year=2025&student_name=Student+2026"
    ).get_json()["applications"] == []

    year_2026 = client.get("/api/applications?academic_year=2026").get_json()
    assert [row["student"]["student_name"] for row in year_2026["applications"]] == [
        "Student 2026"
    ]
    assert year_2026["stats"]["pending_applications"] == 1

    export_2025 = client.get("/api/applications/export-excel?academic_year=2025")
    workbook_2025 = load_workbook(io.BytesIO(export_2025.data))
    assert workbook_2025.active.max_row == 2
    assert workbook_2025.active["D2"].value == "Student 2025"

    export_2026 = client.get("/api/applications/export-excel?academic_year=2026")
    workbook_2026 = load_workbook(io.BytesIO(export_2026.data))
    assert workbook_2026.active.max_row == 2
    assert workbook_2026.active["D2"].value == "Student 2026"

    deleted_2025 = client.delete(f"/api/applications/{application_2025_id}")
    assert deleted_2025.status_code == 200
    deleted_page_2025 = client.get("/deleted-records?academic_year=2025")
    assert b'<option value="2025" selected>2025</option>' in deleted_page_2025.data
    assert client.get("/api/deleted-applications?academic_year=2025").get_json()[
        "total"
    ] == 1
    assert client.get("/api/deleted-applications?academic_year=2026").get_json()[
        "total"
    ] == 0

    invalid_filename = client.post(
        "/api/applications/upload-csv",
        data={
            "csv_file": (
                io.BytesIO(b"Student Name,College,Year,Mobile Number\nBad,College,I,1234567"),
                "scholarship_2027_data.csv",
            ),
            "academic_year": "2027",
        },
        content_type="multipart/form-data",
    )
    assert invalid_filename.status_code == 400
    assert b"filename must end with _YYYY.csv" in invalid_filename.data

    missing_year = client.post(
        "/api/applications/upload-csv",
        data={
            "csv_file": (
                io.BytesIO(
                    b"Student Name,College,Year,Mobile Number,Percentage / Grade (CGPA)\n"
                    b"Filename Year Student,College,I,9876502027,85"
                ),
                "scholarship_2027.csv",
            ),
        },
        content_type="multipart/form-data",
    )
    assert missing_year.status_code == 200
    assert missing_year.get_json()["academic_year"] == "2027"
    imported_2027 = client.get(
        "/api/applications?academic_year=2027"
    ).get_json()["applications"]
    assert imported_2027[0]["academic_year"] == "2027"

    mismatched_year = upload_year(
        "scholarship_2028.csv", "Filename Overrides Form Year", "9876502028", "2026"
    )
    assert mismatched_year.status_code == 200
    assert mismatched_year.get_json()["academic_year"] == "2028"
    imported_2028 = client.get(
        "/api/applications?academic_year=2028"
    ).get_json()["applications"]
    assert imported_2028[0]["academic_year"] == "2028"

    invalid_year_filename = client.post(
        "/api/applications/upload-csv",
        data={
            "csv_file": (
                io.BytesIO(
                    b"Student Name,College,Year,Mobile Number,Percentage / Grade (CGPA)\n"
                    b"Valid Row,Partial College,II,9876502030,80\n"
                ),
                "partial_2029_backup.csv",
            ),
        },
        content_type="multipart/form-data",
    )
    assert invalid_year_filename.status_code == 400
    assert client.get("/api/applications?academic_year=2029").get_json()[
        "applications"
    ] == []
    unchanged_dashboard = client.get("/dashboard")
    assert b'<option value="2028" selected>2028</option>' in unchanged_dashboard.data


def test_csv_upload_accepts_nonstandard_ifsc_codes(client):
    login_as_admin(client)
    csv_content = (
        "Student Name,College,Year,Mobile Number,IFSCCode,Percentage / Grade (CGPA)\n"
        "Flexible IFSC Student,IFSC College,II,9876502035,bank-code #A7,82\n"
    ).encode("utf-8")

    response = client.post(
        "/api/applications/upload-csv",
        data={
            "csv_file": (io.BytesIO(csv_content), "ifsc_upload_2026.csv"),
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    application = client.get(
        "/api/applications?student_name=Flexible+IFSC+Student"
    ).get_json()["applications"][0]
    assert application["student"]["ifsc_code"] == "bank-code #A7"


def test_csv_upload_only_rejects_year_filename_not_row_values(client):
    login_as_admin(client)
    csv_content = (
        "Student Name,College,Year,Mobile Number,IFSCCode,Account No.,"
        "Percentage / Grade (CGPA),Status,Scholarship Name\n"
        ",,,not a phone,bank-code #A7,!,120%,Rejected,Unknown Scheme\n"
    ).encode("utf-8")

    response = client.post(
        "/api/applications/upload-csv",
        data={"csv_file": (io.BytesIO(csv_content), "loose_values_2026.csv")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    assert response.get_json()["created_count"] == 1
    application = client.get("/api/applications?academic_year=2026").get_json()[
        "applications"
    ][0]
    assert application["student"]["student_name"] == ""
    assert application["student"]["college_name"] == ""
    assert application["student"]["mobile_number"] == "not a phone"
    assert application["student"]["account_no"] == "!"
    assert application["student"]["ifsc_code"] == "bank-code #A7"
    assert application["percentage_grade"] == "120%"
    assert application["application_status"] == "Rejected"
    assert application["scholarship_id"] is None


def test_xlsx_import_converts_percentages_to_points_and_preserves_numbers(client):
    from openpyxl import Workbook
    from routes.helpers import EXCEL_COLUMNS

    login_as_admin(client)
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.append(EXCEL_COLUMNS)

    def excel_row(sr_no, name, grade, account_no, mobile_number):
        return [
            sr_no,
            "Madurai",
            "Excel College",
            name,
            "B.E. CSE",
            "3rd Year",
            "BC",
            "Yes",
            "180000",
            "Yes",
            grade,
            "Indian Bank",
            "Madurai",
            account_no,
            "IDIB000T012",
            mobile_number,
        ]

    worksheet.append(
        excel_row(1, "Excel Grade Student", 88.7654, "654321098765", "9876512340")
    )
    worksheet.append(
        excel_row(2, "Excel Percent Student", 0.47, "654321098766", "9876512341")
    )
    worksheet["K3"].number_format = "0%"
    worksheet.append(
        excel_row(3, "Excel Decimal Percent Student", 0.498, "654321098767", "9876512342")
    )
    worksheet.append(
        excel_row(4, "Excel Numeric Student", 76, "654321098768", "9876512343")
    )
    worksheet["K4"].number_format = "0.0%"
    worksheet.append(
        excel_row(5, "Excel Text Percent Student", "47%", "654321098769", "9876512344")
    )
    worksheet.append(
        excel_row(6, "Excel Decimal Student", 49.8, "654321098770", "9876512345")
    )
    workbook_data = io.BytesIO()
    workbook.save(workbook_data)
    workbook_data.seek(0)

    upload_res = client.post(
        "/api/applications/upload-csv",
        data={
            "csv_file": (workbook_data, "grades_2025.xlsx"),
            "academic_year": "2025",
        },
        content_type="multipart/form-data",
    )

    assert upload_res.status_code == 200
    applications = client.get("/api/applications").get_json()["applications"]
    imported = {application["student"]["student_name"]: application for application in applications}
    assert imported["Excel Grade Student"]["percentage_grade"] == "88.7654"
    assert imported["Excel Percent Student"]["percentage_grade"] == "47"
    assert imported["Excel Percent Student"]["display_percentage_grade"] == "47"
    assert imported["Excel Decimal Percent Student"]["percentage_grade"] == "49.8"
    assert imported["Excel Decimal Percent Student"]["display_percentage_grade"] == "49.8"
    assert imported["Excel Numeric Student"]["percentage_grade"] == "76"
    assert imported["Excel Text Percent Student"]["percentage_grade"] == "47"
    assert imported["Excel Decimal Student"]["percentage_grade"] == "49.8"
    assert imported["Excel Decimal Student"]["display_percentage_grade"] == "49.8"

    export_res = client.get(
        "/api/applications/export-excel?student_name=Excel+Grade+Student"
    )
    from openpyxl import load_workbook

    exported_rows = list(
        load_workbook(io.BytesIO(export_res.data), data_only=True)
        .active.iter_rows(values_only=True)
    )
    assert exported_rows[1][10] == "88.7654"


def test_display_percentage_grade_corrects_fractional_legacy_values():
    from models import Application

    assert Application(percentage_grade="49%").display_percentage_grade == "49"
    assert Application(percentage_grade="0.498").display_percentage_grade == "49.8"
    assert Application(percentage_grade="49.8").display_percentage_grade == "49.8"
    assert Application(percentage_grade="9.10").display_percentage_grade == "9.10"


def test_reports_filter_database_students_and_export_csv_excel(client, app_instance):
    from openpyxl import load_workbook

    login_as_admin(client)
    with app_instance.app_context():
        db.session.add_all(
            [
                Student(
                    student_name="Asha Nair",
                    mobile_number="9876500001",
                    college_name="North College",
                    course="B.Com",
                    current_year="II",
                    location="Madurai",
                    community="BC",
                    income_certificate_attached="No",
                    community_certificate_attached="Yes",
                    bank_name="Indian Bank",
                    account_no="112233445566",
                    ifsc_code="IDIB000T012",
                ),
                Student(
                    student_name="Dev Kumar",
                    mobile_number="9876500002",
                    college_name="South College",
                    course="B.Sc",
                    current_year="I",
                    location="Chennai",
                    community="OC",
                    income_certificate_attached="Yes",
                    community_certificate_attached="No",
                    bank_name="State Bank",
                    account_no="665544332211",
                    ifsc_code="SBIN0001234",
                ),
            ]
        )
        db.session.flush()
        asha = Student.query.filter_by(student_name="Asha Nair").one()
        db.session.add(
            Application(
                sr_no=57,
                student_id=asha.student_id,
                scholarship_id=Scholarship.query.first().scholarship_id,
                academic_year="I",
                application_date=date.today(),
                cgpa=0,
                application_status="Pending",
            )
        )
        db.session.commit()

    filtered = client.get(
        "/reports?report_type=college&college=North+College&course=B.Com&location=Madurai"
    )
    assert filtered.status_code == 200
    assert b"College-wise Student Report" in filtered.data
    assert b"1 matching record" in filtered.data
    assert b"Asha Nair" in filtered.data
    assert b"Dev Kumar" not in filtered.data
    assert b"North College" in filtered.data
    assert b"South College" in filtered.data
    assert b"<td>57</td>" in filtered.data
    assert filtered.data.count(b'class="report-sort-button"') == 11

    for keyword in (
        "Asha Nair",
        "North College",
        "IDIB000T012",
        "Indian Bank",
        "112233445566",
    ):
        search_response = client.get(f"/reports?keyword={keyword.replace(' ', '+')}")
        assert b"Asha Nair" in search_response.data
        assert b"Dev Kumar" not in search_response.data

    course_report = client.get("/reports?report_type=course")
    assert b"Course-wise Student Report" in course_report.data
    assert b"Course: B.Com" in course_report.data

    certificate_report = client.get("/reports?report_type=income_certificate")
    assert b"Income Certificate Status Report" in certificate_report.data
    assert b"Pending" in certificate_report.data
    assert b"Verified" not in certificate_report.data

    csv_response = client.get(
        "/reports/export/csv?report_type=college&college=North+College"
    )
    assert csv_response.status_code == 200
    assert b"Asha Nair" in csv_response.data
    assert b"Dev Kumar" not in csv_response.data

    excel_response = client.get(
        "/reports/export/xlsx?report_type=college&college=North+College"
    )
    workbook = load_workbook(io.BytesIO(excel_response.data))
    rows = list(workbook.active.iter_rows(values_only=True))
    assert rows[0][0] == "Sr.No."
    assert rows[0][1] == "Student Name"
    assert rows[1][0] == 57
    assert rows[1][1] == "Asha Nair"
    assert len(rows) == 2


def test_reports_and_verification_are_scoped_to_latest_year(client, app_instance):
    login_as_admin(client)
    with app_instance.app_context():
        scholarship_id = Scholarship.query.first().scholarship_id
        previous = Student(
            student_name="Previous Year Student",
            mobile_number="9876500101",
            college_name="Previous College",
            course="B.Com",
            current_year="II",
            location="Madurai",
            community="BC",
            community_certificate_attached="Yes",
            account_no="112233445501",
            ifsc_code="IDIB000T012",
        )
        current = Student(
            student_name="Current Year Student",
            mobile_number="9876500102",
            college_name="Current College",
            course="B.Sc",
            current_year="I",
            location="Chennai",
            community="OC",
            community_certificate_attached="Yes",
            account_no="112233445502",
            ifsc_code="SBIN0001234",
        )
        db.session.add_all([previous, current])
        db.session.flush()
        db.session.add_all(
            [
                Application(
                    sr_no=2025,
                    student_id=previous.student_id,
                    scholarship_id=scholarship_id,
                    academic_year="2025",
                    application_date=date.today(),
                ),
                Application(
                    sr_no=2026,
                    student_id=current.student_id,
                    scholarship_id=scholarship_id,
                    academic_year="2026",
                    application_date=date.today(),
                ),
            ]
        )
        db.session.commit()

    with client.session_transaction() as session:
        session["latest_uploaded_academic_year"] = "2026"

    reports = client.get("/reports")
    assert b"Showing records for academic year 2026" in reports.data
    assert b"Current Year Student" in reports.data
    assert b"Previous Year Student" not in reports.data
    assert b"Current College" in reports.data
    assert b"Previous College" not in reports.data

    exported = client.get("/reports/export/csv")
    assert b"Current Year Student" in exported.data
    assert b"Previous Year Student" not in exported.data

    audit = client.get("/api/verification-audit").get_json()
    assert audit["academic_year"] == "2026"
    assert audit["summary"]["total_audited"] == 1
    assert len(audit["records"]) == 1
    assert audit["records"][0]["student_name"] == "Current Year Student"
    assert audit["records"][0]["student_id"] != audit["records"][0]["sr_no"]
    assert audit["records"][0]["sr_no"] == 2026

    visualisations = client.get("/api/verification-audit/visualisations").get_json()
    assert visualisations["courses"] == [{"course": "B.Sc", "students": 1}]
    assert visualisations["income_certificates"] == {"yes": 0, "no": 1}
    verification_page = client.get("/verification")
    assert b"Showing records for academic year 2026" in verification_page.data
    assert verification_page.data.count(b'class="report-sort-button"') == 10
    assert b'data-sort-key="Sr.No."' in verification_page.data


def test_reports_certificate_status_tracks_application_approval(client, app_instance):
    login_as_admin(client)
    with app_instance.app_context():
        student = Student(
            student_name="Verification Report Student",
            mobile_number="9876500003",
            college_name="Verification College",
            course="B.Sc",
            current_year="I",
            income_certificate_attached="No",
            community_certificate_attached="No",
        )
        db.session.add(student)
        db.session.flush()
        application = Application(
            student_id=student.student_id,
            scholarship_id=Scholarship.query.first().scholarship_id,
            academic_year="I",
            application_date=date.today(),
            cgpa=0,
            application_status="Pending",
        )
        db.session.add(application)
        db.session.commit()
        application_id = application.application_id

    pending_report = client.get("/reports")
    assert b"Application Verification" not in pending_report.data
    pending_row = pending_report.data.split(
        b"Verification Report Student", 1
    )[1].split(b"</tr>", 1)[0]
    assert pending_row.count(b">Pending</span>") == 2
    assert b">Verified</span>" not in pending_row

    pending_csv = client.get("/reports/export/csv")
    assert b"Application Verification" not in pending_csv.data
    assert b"Pending" in pending_csv.data

    approval_response = client.patch(
        f"/api/applications/{application_id}/approval",
        json={"action": "approve"},
    )
    assert approval_response.status_code == 200

    approved_report = client.get("/reports")
    assert b"Verification Report Student" in approved_report.data
    approved_row = approved_report.data.split(b"Verification Report Student", 1)[1].split(
        b"</tr>", 1
    )[0]
    assert approved_row.count(b">Verified</span>") == 2
    assert b">Pending</span>" not in approved_row

    csv_report = client.get("/reports/export/csv")
    assert b"Application Verification" not in csv_report.data
    assert b"Verification Report Student" in csv_report.data
    assert b"Verified" in csv_report.data


def test_verification_summary_filters_actions_and_audit_history(client, app_instance):
    login_as_admin(client)
    with app_instance.app_context():
        db.session.add_all(
            [
                Student(
                    student_name="Valid Student",
                    mobile_number="9876543210",
                    college_name="Good College",
                    course="B.Com",
                    current_year="II",
                    location="Chennai",
                    account_no="123456789012",
                    ifsc_code="IDIB000T012",
                    income_certificate_attached="Yes",
                    community_certificate_attached="Yes",
                ),
                Student(
                    student_name="",
                    mobile_number="123",
                    college_name="",
                    course="",
                    degree="",
                    department="",
                    current_year="I",
                    location="12345",
                    account_no="",
                    ifsc_code="bad",
                    income_certificate_attached="No",
                    community_certificate_attached=None,
                ),
                Student(
                    student_name="Twin Student",
                    mobile_number="9876543211",
                    register_number="TWIN-EXACT-A",
                    college_name="Twin College",
                    course="B.Sc",
                    current_year="I",
                    location="Madurai",
                    account_no="998877665544",
                    ifsc_code="SBIN0001234",
                    income_certificate_attached="Yes",
                    community_certificate_attached="Yes",
                ),
                Student(
                    student_name="Twin Student",
                    mobile_number="9876543212",
                    college_name="Twin College",
                    course="B.Sc",
                    current_year="I",
                    location="Madurai",
                    account_no="887766554433",
                    ifsc_code="HDFC0001234",
                    income_certificate_attached="Yes",
                    community_certificate_attached="Yes",
                ),
                Student(
                    student_name="Twin Student",
                    mobile_number="9876543211",
                    register_number="TWIN-EXACT-B",
                    college_name="Twin College",
                    course="B.Sc",
                    current_year="I",
                    location="Madurai",
                    account_no="998877665544",
                    ifsc_code="SBIN0001234",
                    income_certificate_attached="Yes",
                    community_certificate_attached="Yes",
                ),
                Student(
                    student_name="Twin Student",
                    mobile_number="9876543211",
                    register_number="TWIN-GRADE-1",
                    college_name="Twin College",
                    course="B.Sc",
                    current_year="I",
                    location="Madurai",
                    account_no="998877665544",
                    ifsc_code="SBIN0001234",
                    income_certificate_attached="Yes",
                    community_certificate_attached="Yes",
                ),
                Student(
                    student_name="Twin Student",
                    mobile_number="9876543211",
                    register_number="TWIN-GRADE-2",
                    college_name="Twin College",
                    course="B.Sc",
                    current_year="I",
                    location="Madurai",
                    account_no="998877665544",
                    ifsc_code="SBIN0001234",
                    income_certificate_attached="Yes",
                    community_certificate_attached="Yes",
                ),
            ]
        )
        db.session.commit()
        scholarship_id = Scholarship.query.first().scholarship_id
        grade_rows = [
            ("TWIN-EXACT-A", "85%"),
            ("TWIN-EXACT-B", "85%"),
            ("TWIN-GRADE-1", "86%"),
            ("TWIN-GRADE-2", "87%"),
        ]
        for register_number, grade in grade_rows:
            student = Student.query.filter_by(register_number=register_number).one()
            db.session.add(
                Application(
                    student_id=student.student_id,
                    sr_no=392 if register_number.startswith("TWIN-EXACT-") else None,
                    scholarship_id=scholarship_id,
                    academic_year="I",
                    application_date=date(2026, 1, 1),
                    percentage_grade=grade,
                )
            )
        db.session.commit()
        broken_id = Student.query.filter_by(student_name="").one().student_id
        nonduplicate_twin_id = Student.query.filter_by(
            account_no="887766554433"
        ).one().student_id
        exact_duplicate_ids = {
            Student.query.filter_by(register_number=register_number).one().student_id
            for register_number in ("TWIN-EXACT-A", "TWIN-EXACT-B")
        }

    dashboard = client.get("/verification")
    assert dashboard.status_code == 200
    assert b"Data Verification &amp; Quality Audit" in dashboard.data
    assert b"Record-Level Validation Status" in dashboard.data

    all_results = client.get("/api/verification-audit").get_json()
    assert all_results["summary"] == {
        "total_audited": 7,
        "valid_records": 4,
        "needs_review": 3,
        "invalid_ifsc": 1,
        "duplicates": 2,
    }
    assert len({record["student_id"] for record in all_results["records"]}) == 7
    assert all_results["counts"]["all"] == 7
    assert all_results["counts"]["valid"] == 4
    assert all_results["counts"]["needs_review"] == 3
    assert all_results["counts"]["duplicates"] == 2
    assert all_results["counts"]["no_community_cert"] == 1
    assert all_results["counts"]["missing_college"] == 1
    assert all_results["counts"]["missing_account"] == 1
    assert all_results["counts"]["invalid_mobile"] == 1
    assert all_results["counts"]["missing_course"] == 1
    assert all_results["counts"]["missing_location"] == 0
    assert all_results["counts"]["invalid_pin"] == 1

    broken = next(record for record in all_results["records"] if record["student_id"] == broken_id)
    assert broken["status"] == "needs_review"
    assert "Missing Student Name" in broken["issues"]
    assert "Invalid IFSC Code" in broken["issues"]
    assert all("Income Certificate" not in issue for issue in broken["issues"])
    assert "Community Certificate Status Missing" in broken["issues"]
    assert "123456789012" not in str(all_results)
    assert broken["account_masked"] == "—"
    valid_row = next(record for record in all_results["records"] if record["status"] == "valid")
    assert valid_row["account_masked"] == "••••9012"
    assert all(
        record["account_masked"] not in {
            "123456789012",
            "998877665544",
            "887766554433",
        }
        for record in all_results["records"]
    )

    premature_revalidate = client.post(
        f"/api/verification-audit/students/{broken_id}/revalidate",
        json={},
    )
    assert premature_revalidate.status_code == 400
    assert "Resolve all validation issues" in premature_revalidate.get_json()["error"]

    assert len(client.get("/api/verification-audit?issue=invalid_ifsc").get_json()["records"]) == 1
    assert len(client.get("/api/verification-audit?issue=missing_name").get_json()["records"]) == 1
    duplicate_results = client.get("/api/verification-audit?issue=duplicates").get_json()
    assert len(duplicate_results["records"]) == 2
    assert {
        record["student_id"] for record in duplicate_results["records"]
    } == exact_duplicate_ids
    assert nonduplicate_twin_id not in exact_duplicate_ids
    assert len(client.get("/api/verification-audit?issue=missing_college").get_json()["records"]) == 1
    assert len(client.get("/api/verification-audit?issue=missing_account").get_json()["records"]) == 1
    assert len(client.get("/api/verification-audit?issue=invalid_mobile").get_json()["records"]) == 1

    before_verify = all_results["summary"]
    verify_response = client.post(
        f"/api/verification-audit/students/{broken_id}/verify",
        json={},
    )
    assert verify_response.status_code == 200
    assert "status was not changed" in verify_response.get_json()["message"]
    assert client.get("/api/verification-audit").get_json()["summary"] == before_verify

    partial_correction = client.patch(
        f"/api/students/{broken_id}",
        json={"student_name": "Partially Corrected Student"},
    )
    assert partial_correction.status_code == 200
    partial_row = next(
        record
        for record in client.get("/api/verification-audit?issue=needs_review").get_json()[
            "records"
        ]
        if record["student_id"] == broken_id
    )
    assert partial_row["awaiting_revalidation"] is True
    assert partial_row["issues"]
    unresolved_revalidate = client.post(
        f"/api/verification-audit/students/{broken_id}/revalidate",
        json={},
    )
    assert unresolved_revalidate.status_code == 400

    correction = client.patch(
        f"/api/students/{broken_id}",
        json={
            "student_name": "Corrected Student",
            "college_name": "Corrected College",
            "location": "Madurai",
            "course": "BBA",
            "account_no": "445566778899",
            "ifsc_code": "IDIB000T012",
            "mobile_number": "9876543213",
            "income_certificate_attached": "Yes",
            "community_certificate_attached": "Yes",
        },
    )
    assert correction.status_code == 200
    pending = client.get("/api/verification-audit?issue=needs_review").get_json()
    corrected_row = next(
        record for record in pending["records"] if record["student_id"] == broken_id
    )
    assert corrected_row["status"] == "needs_review"
    assert corrected_row["awaiting_revalidation"] is True
    assert corrected_row["issues"] == []

    revalidate = client.post(
        f"/api/verification-audit/students/{broken_id}/revalidate",
        json={},
    )
    assert revalidate.status_code == 200
    corrected = client.get("/api/verification-audit").get_json()
    revalidated_row = next(
        record for record in corrected["records"] if record["student_id"] == broken_id
    )
    assert revalidated_row["awaiting_revalidation"] is False
    assert revalidated_row["status"] == "valid"
    assert corrected["summary"]["total_audited"] == 7
    assert corrected["summary"]["valid_records"] == 5
    assert corrected["summary"]["needs_review"] == 2

    history = client.get(
        f"/api/verification-audit/students/{broken_id}/history"
    ).get_json()["history"]
    assert {entry["action"] for entry in history} == {"reviewed", "corrected", "revalidated"}
    account_history = next(entry for entry in history if entry["issue"] == "Updated account no")
    assert account_history["corrected_value"] == "[REDACTED]"
    assert "445566778899" not in str(history)


def test_verification_visualisations_reflect_student_database_changes(client, app_instance):
    login_as_admin(client)
    empty = client.get("/api/verification-audit/visualisations").get_json()
    assert empty == {
        "courses": [],
        "income_certificates": {"yes": 0, "no": 0},
    }

    with app_instance.app_context():
        db.session.add_all(
            [
                Student(
                    student_name="Chart Student One",
                    mobile_number="9876543001",
                    college_name="Chart College",
                    course="BBA",
                    current_year="I",
                    income_certificate_attached="Yes",
                ),
                Student(
                    student_name="Chart Student Two",
                    mobile_number="9876543002",
                    college_name="Chart College",
                    course="BBA",
                    current_year="I",
                    income_certificate_attached="No",
                ),
                Student(
                    student_name="Chart Student Three",
                    mobile_number="9876543003",
                    college_name="Chart College",
                    degree="B.Com",
                    current_year="I",
                    income_certificate_attached=None,
                ),
            ]
        )
        db.session.commit()
        first_id = Student.query.filter_by(student_name="Chart Student One").one().student_id
        second_id = Student.query.filter_by(student_name="Chart Student Two").one().student_id

    initial = client.get("/api/verification-audit/visualisations").get_json()
    assert initial["courses"] == [
        {"course": "B.Com", "students": 1},
        {"course": "BBA", "students": 2},
    ]
    assert initial["income_certificates"] == {"yes": 1, "no": 2}

    update = client.patch(
        f"/api/students/{second_id}",
        json={"course": "BCA", "income_certificate_attached": "Yes"},
    )
    assert update.status_code == 200
    after_update = client.get("/api/verification-audit/visualisations").get_json()
    assert after_update["courses"] == [
        {"course": "B.Com", "students": 1},
        {"course": "BBA", "students": 1},
        {"course": "BCA", "students": 1},
    ]
    assert after_update["income_certificates"] == {"yes": 2, "no": 1}

    deletion = client.delete(f"/api/students/{first_id}")
    assert deletion.status_code == 200
    after_delete = client.get("/api/verification-audit/visualisations").get_json()
    assert after_delete["courses"] == [
        {"course": "B.Com", "students": 1},
        {"course": "BCA", "students": 1},
    ]
    assert after_delete["income_certificates"] == {"yes": 1, "no": 1}


def test_new_student_16_attributes_only(client):
    login_as_admin(client)

    res = client.post(
        "/api/applications",
        data={
            "student_mode": "new",
            "sr_no": "10",
            "location": "Coimbatore",
            "college_name": "PSG College of Technology",
            "student_name": "Arjun Balaji",
            "course": "B.E. ECE",
            "current_year": "3rd Year",
            "community": "BC",
            "community_certificate_attached": "Yes",
            "income": "2,40,000",
            "income_certificate_attached": "Yes",
            "percentage_grade": "91.2%",
            "bank_name": "Canara Bank",
            "bank_branch": "Peelamedu, Coimbatore",
            "account_no": "112299887766",
            "ifsc_code": "CNRB0001234",
            "mobile_number": "9842211223",
        },
        content_type="multipart/form-data",
    )
    assert res.status_code == 201
    created = res.get_json()["application"]
    assert created["sr_no"] == 10
    assert created["percentage_grade"] == "91.2%"
    assert created["student"]["location"] == "Coimbatore"
    assert created["student"]["bank_name"] == "Canara Bank"
    assert created["student"]["ifsc_code"] == "CNRB0001234"
    assert res.get_json()["stats"]["total_applications"] == 1


def test_missing_certificate_pending_and_manual_reject_permission(client):
    login_as_admin(client)

    # 1. CSV row with certificate = No must be placed in Pending even if default status is Approved
    csv_content = (
        "Sr.No.,Location,College,Student Name,Course,Year,Community,"
        "Community Certificate Attached,Income,Income Certifcate Attached,"
        "Percentage / Grade (CGPA),Bank Name,Bank Location/ Branch,Account No.,IFSCCode,Mobile number\n"
        "11,Trichy,NIT Trichy,Deepak Kumar,B.Tech IT,2nd Year,OBC,No,"
        "150000,Yes,84.0%,SBI,Trichy Main,991122334455,SBIN0001122,9876001122\n"
    ).encode("utf-8")

    csv_res = client.post(
        "/api/applications/upload-csv",
        data={
            "csv_file": (io.BytesIO(csv_content), "missing_cert_2025.csv"),
            "academic_year": "2025",
            "application_status": "Approved",
        },
        content_type="multipart/form-data",
    )
    assert csv_res.status_code == 200

    list_res = client.get("/api/applications?student_name=Deepak+Kumar")
    deepak_app = list_res.get_json()["applications"][0]
    assert deepak_app["application_status"] == "Pending"
    app_id = deepak_app["application_id"]

    # 2. New student POST with Income Cert = No and status = Rejected without manual permission -> Pending
    post_res = client.post(
        "/api/applications",
        data={
            "student_mode": "new",
            "sr_no": "12",
            "location": "Salem",
            "college_name": "GCE Salem",
            "student_name": "Nithya Sri",
            "course": "B.E. Civil",
            "current_year": "1st Year",
            "community": "BC",
            "community_certificate_attached": "Yes",
            "income": "120000",
            "income_certificate_attached": "No",
            "percentage_grade": "78.0%",
            "bank_name": "Indian Bank",
            "bank_branch": "Salem",
            "account_no": "445566778899",
            "ifsc_code": "IDIB000S001",
            "mobile_number": "9876112233",
            "application_status": "Rejected",
        },
        content_type="multipart/form-data",
    )
    assert post_res.status_code == 201
    assert post_res.get_json()["application"]["application_status"] == "Pending"

    # 3. Attempting to reject without manual_reject_confirmed must be blocked (400)
    unconfirmed_reject = client.patch(
        f"/api/applications/{app_id}/status",
        json={"application_status": "Rejected", "admin_remarks": "Auto attempt"},
    )
    assert unconfirmed_reject.status_code == 400
    assert "Manual administrator permission" in unconfirmed_reject.get_json()["error"]

    # 4. Rejecting WITH explicit manual_reject_confirmed=True succeeds
    confirmed_reject = client.patch(
        f"/api/applications/{app_id}/status",
        json={
            "application_status": "Rejected",
            "admin_remarks": "Verified manually and rejected by admin.",
            "manual_reject_confirmed": True,
        },
    )
    assert confirmed_reject.status_code == 200
    assert confirmed_reject.get_json()["application"]["application_status"] == "Rejected"
    assert confirmed_reject.get_json()["stats"]["rejected_applications"] == 1


def test_college_name_search_and_11_char_ifsc_validation(client):
    login_as_admin(client)

    # Search by college_name
    col_res = client.get("/api/applications?college_name=Anna+Institute")
    assert col_res.status_code == 200
    apps = col_res.get_json()["applications"]
    assert apps == []

    # Reject IFSC shorter or longer than 11 characters
    for bad_ifsc in ("SBIN000123", "SBIN00012345"):
        bad_res = client.post(
            "/api/applications",
            data={
                "student_mode": "new",
                "college_name": "Test College",
                "student_name": "IFSC Test",
                "current_year": "1st Year",
                "percentage_grade": "85%",
                "ifsc_code": bad_ifsc,
                "mobile_number": "9876543210",
            },
            content_type="multipart/form-data",
        )
        assert bad_res.status_code == 400
        assert "11 alphanumeric characters" in bad_res.get_json()["error"]


def test_section_wise_history_tracks_all_changes_with_admin(client, app_instance):
    from models import Admin, Application, Scholarship, Student, db

    with app_instance.app_context():
        reviewer = Admin(username="reviewer_admin")
        reviewer.set_password("Reviewer@123")
        db.session.add(reviewer)

        scholarship = Scholarship(
            scholarship_name="History Test Grant",
            scholarship_category="Merit-Based",
        )
        db.session.add(scholarship)
        db.session.flush()

        # Student 1: Needs Review (invalid IFSC + missing account)
        needs_review_student = Student(
            student_name="Meera Review",
            college_name="History College",
            location="Chennai",
            course="B.Tech",
            current_year="2nd Year",
            mobile_number="9876543210",
            account_no="",
            ifsc_code="BADIFSC",
            community_certificate_attached="Yes",
            income_certificate_attached="Yes",
        )
        db.session.add(needs_review_student)
        db.session.flush()
        nr_app = Application(
            sr_no=1,
            student_id=needs_review_student.student_id,
            scholarship_id=scholarship.scholarship_id,
            academic_year="2026",
            application_date=date(2026, 4, 1),
            cgpa=8.4,
            percentage_grade="84",
            application_status="Pending",
        )
        db.session.add(nr_app)

        # Duplicate pair (identical displayed values & sr_no)
        dup_student_1 = Student(
            student_name="Duplicate Arun",
            college_name="Dup College",
            location="Madurai",
            course="B.E.",
            current_year="3rd Year",
            community="BC",
            community_certificate_attached="Yes",
            income="90000",
            income_certificate_attached="Yes",
            bank_name="SBI",
            bank_branch="Madurai",
            account_no="1234567890",
            ifsc_code="SBIN0001234",
            mobile_number="9876501111",
        )
        dup_student_2 = Student(
            student_name="Duplicate Arun",
            college_name="Dup College",
            location="Madurai",
            course="B.E.",
            current_year="3rd Year",
            community="BC",
            community_certificate_attached="Yes",
            income="90000",
            income_certificate_attached="Yes",
            bank_name="SBI",
            bank_branch="Madurai",
            account_no="1234567890",
            ifsc_code="SBIN0001234",
            mobile_number="9876501111",
        )
        db.session.add_all([dup_student_1, dup_student_2])
        db.session.flush()
        dup_app_1 = Application(
            sr_no=55,
            student_id=dup_student_1.student_id,
            scholarship_id=scholarship.scholarship_id,
            academic_year="2026",
            application_date=date(2026, 4, 2),
            cgpa=8.0,
            percentage_grade="80",
            application_status="Pending",
        )
        dup_app_2 = Application(
            sr_no=55,
            student_id=dup_student_2.student_id,
            scholarship_id=scholarship.scholarship_id,
            academic_year="2026",
            application_date=date(2026, 4, 2),
            cgpa=8.0,
            percentage_grade="80",
            application_status="Pending",
        )
        db.session.add_all([dup_app_1, dup_app_2])
        db.session.commit()

        nr_student_id = needs_review_student.student_id
        nr_app_id = nr_app.application_id
        dup_ids = [dup_app_1.application_id, dup_app_2.application_id]

    # Sign in as default admin ("admin")
    login_as_admin(client)

    # 1. History page renders 4 summary boxes + default 1-month panel, hiding category panels until clicked
    history_page = client.get("/history?academic_year=2026")
    assert history_page.status_code == 200
    assert b'class="ssms-panel mb-4" id="section-recent-month"' in history_page.data
    assert b'data-history-section="deleted_records"' in history_page.data
    assert b'data-history-section="edited_records"' in history_page.data
    assert b'data-history-section="duplicates"' in history_page.data
    assert b"Merge Option" in history_page.data
    assert b"3. Merge Option" in history_page.data
    assert b"Changes Made to Duplicates" not in history_page.data
    assert b'data-history-section="needs_review"' in history_page.data
    assert b'class="ssms-panel mb-4 d-none" id="section-deleted-records"' in history_page.data
    assert b'class="ssms-panel mb-4 d-none" id="section-edited-records"' in history_page.data
    assert b'class="ssms-panel mb-4 d-none" id="section-duplicates"' in history_page.data
    assert b'class="ssms-panel mb-4 d-none" id="section-needs-review"' in history_page.data

    # 2. Edit application status + fields as "admin"
    edit_res = client.put(
        f"/api/applications/{nr_app_id}",
        json={
            "academic_year": "2026",
            "application_date": "2026-04-01",
            "percentage_grade": "88",
            "application_status": "Approved",
            "admin_remarks": "Grade verified",
        },
    )
    assert edit_res.status_code == 200

    # 3. Switch to second administrator ("reviewer_admin") for Needs Review, Duplicates, and Delete/Restore
    client.post("/logout")
    login_res = client.post(
        "/login",
        data={"username": "reviewer_admin", "password": "Reviewer@123"},
        follow_redirects=True,
    )
    assert login_res.status_code == 200

    # Needs Review correction + revalidation
    fix_res = client.patch(
        f"/api/students/{nr_student_id}?academic_year=2026&verification_context=needs_review",
        json={"account_no": "9988776655", "ifsc_code": "SBIN0001234"},
    )
    assert fix_res.status_code == 200

    reval_res = client.post(
        f"/api/verification-audit/students/{nr_student_id}/revalidate?academic_year=2026"
    )
    assert reval_res.status_code == 200

    # Duplicate merge
    merge_res = client.post(
        "/api/verification-audit/duplicates/merge?academic_year=2026",
        json={"application_ids": dup_ids},
    )
    assert merge_res.status_code == 200

    # Delete and restore application
    del_res = client.delete(f"/api/applications/{nr_app_id}")
    assert del_res.status_code == 200

    archived = client.get("/api/history?academic_year=2026").get_json()
    deleted_items = archived["sections"]["deleted_records"]
    assert len(deleted_items) == 1
    assert deleted_items[0]["deleted_by"] == "reviewer_admin"

    restore_res = client.post(
        f"/api/deleted-applications/{deleted_items[0]['deleted_record_id']}/restore"
    )
    assert restore_res.status_code == 200

    # Verify section-wise History payload and admin attribution
    history_data = client.get("/api/history?academic_year=2026").get_json()
    sections = history_data["sections"]

    assert len(sections["deleted_records"]) == 0
    assert [e["action"] for e in sections["deleted_activity"]] == ["restored", "deleted"]
    assert all(e["performed_by"] == "reviewer_admin" for e in sections["deleted_activity"])

    edited_targets = {(e["field_or_target"], e["performed_by"]) for e in sections["edited_records"]}
    assert ("Percentage / Grade", "admin") in edited_targets
    assert ("Application Status", "admin") in edited_targets
    assert ("Ifsc Code", "reviewer_admin") in edited_targets
    assert ("Account No", "reviewer_admin") in edited_targets
    # Sensitive account number must remain redacted
    acct_entry = next(
        e for e in sections["edited_records"] if e["field_or_target"] == "Account No"
    )
    assert acct_entry["new_value"] == "[REDACTED]"

    assert any(
        e["action"] == "merged_duplicates" and e["performed_by"] == "reviewer_admin"
        for e in sections["duplicates"]
    )

    nr_actions = {(e["action"], e["performed_by"]) for e in sections["needs_review"]}
    assert ("corrected", "reviewer_admin") in nr_actions
    assert ("revalidated", "reviewer_admin") in nr_actions

    # Admin filter scopes across all sections
    admin_only = client.get("/api/history?academic_year=2026&admin=admin").get_json()
    assert len(admin_only["sections"]["edited_records"]) >= 2
    assert all(
        e["performed_by"] == "admin" for e in admin_only["sections"]["edited_records"]
    )
    assert admin_only["sections"]["duplicates"] == []
    assert admin_only["sections"]["needs_review"] == []

    # Older entry (> 30 days) is excluded from recent_one_month default view,
    # but included when viewing the category section (current month + all)
    from datetime import datetime, timedelta, timezone
    from models import ChangeHistory

    with app_instance.app_context():
        old_entry = ChangeHistory(
            section="edited_records",
            action="edited",
            academic_year="2026",
            student_id=nr_student_id,
            application_id=nr_app_id,
            record_label="Older Edit Record",
            field_or_target="College Name",
            previous_value="Old College",
            new_value="New College",
            performed_by="admin",
            created_at=datetime.now(timezone.utc) - timedelta(days=60),
        )
        db.session.add(old_entry)
        db.session.commit()

    refreshed = client.get("/api/history?academic_year=2026").get_json()
    assert all(
        item["record_label"] != "Older Edit Record"
        for item in refreshed["recent_one_month"]
    )
    assert any(
        item["record_label"] == "Older Edit Record"
        for item in refreshed["sections"]["edited_records"]
    )


def test_history_schema_auto_migrates_when_init_db_is_false(tmp_path):
    from sqlalchemy import create_engine, text
    from app import create_app

    db_path = tmp_path / "legacy_vercel.db"
    db_uri = f"sqlite:///{db_path}"

    # Create a legacy DB missing change_history table and deleted_applications.deleted_by
    legacy_app = create_app(type("InitCfg", (TestConfig,), {"SQLALCHEMY_DATABASE_URI": db_uri}), init_db=True)
    with legacy_app.app_context():
        from models import Application, Scholarship, Student, db

        scholarship = Scholarship.query.first()
        student = Student(
            student_name="Legacy Student",
            college_name="Legacy College",
            current_year="1st Year",
            mobile_number="9876543210",
            community_certificate_attached="Yes",
            income_certificate_attached="Yes",
        )
        db.session.add(student)
        db.session.flush()
        application = Application(
            student_id=student.student_id,
            scholarship_id=scholarship.scholarship_id,
            academic_year="2025",
            application_date=date(2025, 6, 1),
            cgpa=8.5,
            percentage_grade="85",
            application_status="Pending",
        )
        db.session.add(application)
        db.session.commit()
        legacy_app_id = application.application_id
        db.session.remove()
        db.engine.dispose()

    engine = create_engine(db_uri)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS change_history"))
        conn.execute(
            text(
                "CREATE TABLE deleted_applications_old ("
                "deleted_record_id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "original_application_id INTEGER NOT NULL, "
                "academic_year VARCHAR(20) NOT NULL, "
                "snapshot JSON NOT NULL, "
                "deleted_at DATETIME NOT NULL)"
            )
        )
        conn.execute(text("DROP TABLE deleted_applications"))
        conn.execute(
            text("ALTER TABLE deleted_applications_old RENAME TO deleted_applications")
        )
    engine.dispose()

    class LegacyVercelConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = db_uri

    # Simulate Vercel runtime (init_db=False)
    runtime_app = create_app(LegacyVercelConfig, init_db=False)
    runtime_client = runtime_app.test_client()
    login_as_admin(runtime_client)

    approve_res = runtime_client.patch(
        f"/api/applications/{legacy_app_id}/approval",
        json={"action": "approve", "admin_remarks": "Approved on Vercel"},
    )
    assert approve_res.status_code == 200

    delete_res = runtime_client.delete(f"/api/applications/{legacy_app_id}")
    assert delete_res.status_code == 200

    history_res = runtime_client.get("/api/history?academic_year=2025")
    assert history_res.status_code == 200
    payload = history_res.get_json()
    assert len(payload["sections"]["deleted_records"]) == 1
    assert payload["sections"]["deleted_records"][0]["deleted_by"] == "admin"
    assert len(payload["sections"]["edited_records"]) == 1


def test_api_500_returns_json_and_unassigned_put_keeps_none(client, app_instance, monkeypatch):
    login_as_admin(client)
    with app_instance.app_context():
        from models import Application, Student, db

        student = Student(
            student_name="Unassigned Student",
            college_name="Test College",
            current_year="1st Year",
            mobile_number="9876543210",
        )
        db.session.add(student)
        db.session.flush()
        app_row = Application(
            student_id=student.student_id,
            scholarship_id=None,
            academic_year="2025",
            application_date=date(2025, 6, 1),
            cgpa=8.0,
            percentage_grade="80",
            application_status="Pending",
        )
        db.session.add(app_row)
        db.session.commit()
        app_id = app_row.application_id

    put_res = client.put(
        f"/api/applications/{app_id}",
        json={"percentage_grade": "85", "application_status": "Pending"},
    )
    assert put_res.status_code == 200
    assert put_res.get_json()["application"]["scholarship_id"] is None

    def boom(*args, **kwargs):
        raise RuntimeError("Simulated database failure")

    monkeypatch.setattr("routes.applications.db.get_or_404", boom)
    app_instance.config["PROPAGATE_EXCEPTIONS"] = False
    err_res = client.delete(f"/api/applications/{app_id}")
    assert err_res.status_code == 500
    err_json = err_res.get_json()
    assert err_json == {"error": "Internal server error."}
    assert "Simulated database failure" not in err_res.get_data(as_text=True)


def test_delete_applications_by_year_archives_all_year_records(client, app_instance):
    login_as_admin(client)
    with app_instance.app_context():
        from models import Application, ChangeHistory, DeletedApplication, Scholarship, Student, db

        scholarship = Scholarship.query.first()
        s1 = Student(
            student_name="Year2025 A",
            college_name="College A",
            current_year="1st Year",
            mobile_number="9876543211",
        )
        s2 = Student(
            student_name="Year2025 B",
            college_name="College B",
            current_year="2nd Year",
            mobile_number="9876543212",
        )
        s3 = Student(
            student_name="Year2026 C",
            college_name="College C",
            current_year="1st Year",
            mobile_number="9876543213",
        )
        db.session.add_all([s1, s2, s3])
        db.session.flush()
        db.session.add_all(
            [
                Application(
                    student_id=s1.student_id,
                    scholarship_id=scholarship.scholarship_id,
                    academic_year="2025",
                    application_date=date(2025, 6, 1),
                    cgpa=8.0,
                    percentage_grade="80",
                ),
                Application(
                    student_id=s2.student_id,
                    scholarship_id=scholarship.scholarship_id,
                    academic_year="2025",
                    application_date=date(2025, 6, 2),
                    cgpa=8.5,
                    percentage_grade="85",
                ),
                Application(
                    student_id=s3.student_id,
                    scholarship_id=scholarship.scholarship_id,
                    academic_year="2026",
                    application_date=date(2026, 6, 1),
                    cgpa=9.0,
                    percentage_grade="90",
                ),
            ]
        )
        db.session.commit()

    missing_year = client.delete("/api/applications/by-year")
    assert missing_year.status_code == 400

    res = client.delete("/api/applications/by-year?academic_year=2025")
    assert res.status_code == 200
    assert res.get_json()["deleted_count"] == 2

    assert client.get("/api/applications?academic_year=2025").get_json()["total_filtered"] == 0
    assert client.get("/api/applications?academic_year=2026").get_json()["total_filtered"] == 1

    history_payload = client.get("/api/history?academic_year=2025").get_json()
    assert len(history_payload["sections"]["deleted_records"]) == 2
    assert len(history_payload["sections"]["deleted_activity"]) == 2









