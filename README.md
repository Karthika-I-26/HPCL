# Student Scholarship Management System

A full-stack web application built with **Python Flask**, **Flask-SQLAlchemy**, **Flask-Login**, **Bootstrap 5**, and **MySQL** (`student_scholarship_db`) for managing student scholarship applications, verification, documents, and administrative reviews.

## Features

- **Admin Authentication**: Secure login/logout with Werkzeug password hashing and session-based CSRF protection. Administrators can create additional administrator accounts from the Administrators page; each account signs in through the same `/login` page with its own username and password.
- **Scholarship Assignment**: New and imported applications remain unassigned by default. An administrator can select a scholarship while creating an application or assign/change it later from the edit form.
- **Academic Year Imports & Filtering**: CSV uploads derive their required academic year from a `filename_YYYY.csv` suffix. The dashboard defaults to the latest uploaded year, supports filtering across stored years, and carries the selected year through Reports, Data Verification, and Deleted Records.
- **College Portal**: Administrators can create unique college logins. The separate `/college/login` portal shows each college's own existing applications, current Admin statuses, and an auto-refreshing approval/rejection/correction chart.
- **Dynamic Dashboard Statistics**: Total, Approved, Pending, and Rejected application counts queried live from the database.
- **Reports & Analytics**: View current application status, scholarship, and academic-year insights, and download previously exported Excel reports with their filter and row-count details.
- **Search & Filter Panel**: Filter student applications by name, location, college, course, year, community, mobile number, application status, and existing application attributes; includes Reset, live table quick-search, and column sorting.
- **Student Scholarship Details**: The dashboard displays the requested student and scholarship columns. Clicking the eye icon expands additional personal, academic, application, and document details. The Schemes page is reserved for scholarship scheme management.
- **Admin Application Approval**: Approve, Reject, and Request Correction actions are integrated into each Student Scholarship Details row and update the application status directly. Administrators can review complete applications and uploaded documents before acting; rejection reasons and correction remarks are required, and decisions are audited with reviewer and date.
- **Application & Student Management**: Add new applications (for new or existing students), edit records, approve/reject/change status with remarks, and move records to the Deleted Records area with confirmation.
- **Deleted Records & Restore**: Dashboard deletions, including imported batches, are archived by academic year on the Deleted Records page beside Data Verification and can be restored.
- **Document Upload, Preview & Download**: Securely upload, view inline, download, and remove supporting documents (Aadhaar, Income Certificate, Community Certificate, Bonafide Certificate, Marksheet, etc.).

Excel exports are saved for authenticated administrators under the Reports page. Export files are stored in the private `instance/reports/` directory, which is excluded from version control because it may contain student and banking information.

## Deploying to Vercel

Vercel detects the Flask application through the root `wsgi.py` entrypoint. Static assets are kept in `public/static/`, and Vercel uses Python 3.12.

1. Import this GitHub repository as a Vercel project and leave the project root at the repository root.
2. Add these environment variables in the Vercel project settings for each deployment environment:
   - `DATABASE_URL`: a PostgreSQL connection string from Supabase's **Transaction pooler** (port `6543`). The app uses psycopg, requires SSL on Vercel, limits each function instance to one pooled connection, and disables prepared statements for Supabase transaction pooling.
   - `SECRET_KEY`: a unique random value of at least 32 characters.
   - `ADMIN_USERNAME` and `ADMIN_PASSWORD`: the initial administrator credentials. The password must contain at least 12 characters. The administrator is created on first database initialization; store these credentials securely.
3. Deploy from Vercel or push to the connected GitHub branch.

Vercel skips schema creation and demo seeding during normal startup to keep cold starts fast. For a brand-new, empty Supabase database only, temporarily set `VERCEL_DB_INIT=1` for the first deployment, then remove that variable after the tables and initial admin/scholarship records are created. Existing data in a local MySQL database is not migrated automatically; migrate it separately before directing the deployed app at that database.

The local MySQL database and uploaded files are not included in GitHub. Vercel's `/tmp` directory is temporary and is used only so runtime file operations work; it is **not persistent storage**. Student uploads, deleted-record attachments, and saved report exports can disappear between invocations. Before using real student data, connect a durable, access-controlled object-storage service and update file upload/download handling to use it. Migrate any existing local database and files separately; do not commit them to GitHub.

## Installation & Setup

### 1. Create and Activate Virtual Environment
```powershell
cd student_scholarship_management
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Configure MySQL Database
1. Ensure MySQL Server 8.0+ is running.
2. Create the database and tables using `database/schema.sql`:
   ```powershell
   mysql -u root -p < database/schema.sql
   ```
3. Generate a unique signing key with `python -c "import secrets; print(secrets.token_urlsafe(48))"`, then copy `.env.example` to `.env` and replace every placeholder, including a unique administrator password of at least 12 characters:
   ```env
   SECRET_KEY=
   DB_HOST=localhost
   DB_PORT=3306
   DB_USER=root
   DB_PASSWORD=your_mysql_password
   DB_NAME=student_scholarship_db
   ADMIN_USERNAME=
   ADMIN_PASSWORD=
   ```

### 3. Run the Application
```powershell
python app.py
```
Then open `http://127.0.0.1:5000` in your browser and sign in with the administrator credentials you configured. On first run, the application seeds the administrator account, scholarship schemes, and sample student applications with sample PDF documents if the tables are empty.

The local development server binds to `127.0.0.1` by default. Set `HOST` explicitly if you need to expose it to a container or another device. Vercel uses the `wsgi.py` entrypoint and does not use this local development-server setting.
