import io
import os
import tempfile
import unittest

import pytest

from app import create_app
from config import TestConfig
from models import Admin, Application, Document, Scholarship, Student, db


@pytest.fixture()
def app_instance():
    with tempfile.TemporaryDirectory() as tmpdir:
        class LocalTestConfig(TestConfig):
            UPLOAD_FOLDER = tmpdir
            PHOTO_UPLOAD_FOLDER = os.path.join(tmpdir, "photos")
            DOCUMENT_UPLOAD_FOLDER = os.path.join(tmpdir, "documents")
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
        data={"username": "admin", "password": "Admin@123"},
        follow_redirects=True,
    )


def test_unauthorized_access_blocked(client):
    res_page = client.get("/dashboard")
    assert res_page.status_code == 302
    assert "/login" in res_page.headers["Location"]

    res_api = client.get("/api/applications")
    assert res_api.status_code == 401

    res_doc = client.get("/documents/1/view")
    assert res_doc.status_code == 302


def test_admin_login_and_logout(client):
    bad = client.post("/login", data={"username": "admin", "password": "wrong"})
    assert bad.status_code == 401
    assert b"Invalid username or password" in bad.data

    ok = login_as_admin(client)
    assert ok.status_code == 200
    assert b"Scholarship Applications Dashboard" in ok.data

    out = client.post("/logout", follow_redirects=True)
    assert out.status_code == 200
    assert b"Administrator Portal Sign In" in out.data


def test_seeded_dashboard_stats_and_filters(client):
    login_as_admin(client)

    res = client.get("/api/applications")
    assert res.status_code == 200
    data = res.get_json()
    assert data["stats"]["total_applications"] == 8
    assert data["stats"]["approved_applications"] == 4
    assert data["stats"]["pending_applications"] == 4
    assert data["stats"]["rejected_applications"] == 0

    # Filter by student_name
    r_name = client.get("/api/applications?student_name=Aarav")
    assert r_name.get_json()["total_filtered"] == 1

    # Filter by location
    r_loc = client.get("/api/applications?location=Kochi")
    assert r_loc.get_json()["total_filtered"] == 1

    # Filter by department & status
    r_dept = client.get("/api/applications?department=Mechanical+Engineering&status=Pending")
    assert r_dept.get_json()["total_filtered"] == 2

    # Filter by academic year
    r_year = client.get("/api/applications?academic_year=2024-2025")
    assert r_year.get_json()["total_filtered"] == 1

    # Filter by account_no and mobile_number on applications and students
    r_acct = client.get("/api/applications?account_no=304810294811")
    assert r_acct.get_json()["total_filtered"] == 1
    assert r_acct.get_json()["applications"][0]["student"]["student_name"] == "Aarav Sharma"

    r_mob = client.get("/api/applications?mobile_number=9876543210")
    assert r_mob.get_json()["total_filtered"] == 1
    assert r_mob.get_json()["applications"][0]["student"]["student_name"] == "Priya Nair"

    r_st_acct = client.get("/api/students?account_no=501928374650")
    assert len(r_st_acct.get_json()["students"]) == 1

    r_st_mob = client.get("/api/students?mobile_number=9845123401")
    assert len(r_st_mob.get_json()["students"]) == 1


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
        "academic_year": "2025-2026",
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
    assert len(created["documents"]) == 1
    assert create_res.get_json()["stats"]["total_applications"] == 9
    assert create_res.get_json()["stats"]["pending_applications"] == 5

    # Duplicate application for same student, scholarship, and academic_year must be blocked (409)
    dup_payload = {
        "student_mode": "existing",
        "student_id": str(new_student_id),
        "scholarship_id": str(sch_id),
        "academic_year": "2025-2026",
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
    assert status_res.get_json()["stats"]["approved_applications"] == 5
    assert status_res.get_json()["stats"]["pending_applications"] == 4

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
    assert client.get("/students").status_code == 200

    # Delete application
    del_res = client.delete(f"/api/applications/{new_app_id}")
    assert del_res.status_code == 200
    assert del_res.get_json()["stats"]["total_applications"] == 8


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

    # Delete student
    del_student = client.delete(f"/api/students/{sid}")
    assert del_student.status_code == 200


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
        res = c.post("/login", data={"username": "admin", "password": "Admin@123"})
        assert res.status_code == 403

        with app.app_context():
            assert safe_resolve_upload("../../Windows/System32/drivers/etc/hosts") is None
            assert safe_resolve_upload("documents/sample.pdf") is not None
            db.session.remove()
            db.engine.dispose()


def test_csv_upload_and_excel_export(client):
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
            "csv_file": (io.BytesIO(csv_content), "students.csv"),
            "academic_year": "2025-2026",
            "application_status": "Pending",
        },
        content_type="multipart/form-data",
    )
    assert upload_res.status_code == 200
    payload = upload_res.get_json()
    assert payload["created_count"] == 1
    assert payload["stats"]["total_applications"] == 9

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

    # Verify CSV and XLSX template downloads
    assert client.get("/api/applications/csv-template").status_code == 200
    assert client.get("/api/applications/csv-template?format=xlsx").status_code == 200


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
    assert res.get_json()["stats"]["total_applications"] == 9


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
            "csv_file": (io.BytesIO(csv_content), "missing_cert.csv"),
            "academic_year": "2025-2026",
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
    assert len(apps) == 1
    assert apps[0]["student"]["student_name"] == "Sneha Krishnan"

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





