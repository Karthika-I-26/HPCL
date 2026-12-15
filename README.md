# Student Scholarship Management System

A full-stack web application built with **Python Flask**, **Flask-SQLAlchemy**, **Flask-Login**, **Bootstrap 5**, and **MySQL** (`student_scholarship_db`) for managing student scholarship applications, verification, documents, and administrative reviews.

## Features

- **Admin Authentication**: Secure login/logout with Werkzeug password hashing and session-based CSRF protection. Administrators can create additional administrator accounts from the Administrators page; each account signs in through the same `/login` page with its own username and password.
- **Scholarship Assignment**: New and imported applications remain unassigned by default. An administrator can select a scholarship while creating an application or assign/change it later from the edit form.
- **Academic Year Imports & Filtering**: CSV uploads derive their required academic year from a `filename_YYYY.csv` suffix. The dashboard defaults to the latest uploaded year, supports filtering across stored years, scopes statistics, and exports only the selected year.
- **College Portal**: Administrators can create unique college logins. The separate `/college/login` portal shows each college's own existing applications, current Admin statuses, and an auto-refreshing approval/rejection/correction chart.
- **Dynamic Dashboard Statistics**: Total, Approved, Pending, and Rejected application counts queried live from the database.
- **Reports & Analytics**: View current application status, scholarship, and academic-year insights, and download previously exported Excel reports with their filter and row-count details.
- **Search & Filter Panel**: Filter student applications by name, location, college, course, year, community, mobile number, application status, and existing application attributes; includes Reset, live table quick-search, and column sorting.
- **Student Scholarship Details**: The dashboard displays the requested student and scholarship columns. Clicking the eye icon expands additional personal, academic, application, and document details. The Schemes page is reserved for scholarship scheme management.
- **Admin Application Approval**: Approve, Reject, and Request Correction actions are integrated into each Student Scholarship Details row and update the application status directly. Administrators can review complete applications and uploaded documents before acting; rejection reasons and correction remarks are required, and decisions are audited with reviewer and date.
- **Application & Student Management**: Add new applications (for new or existing students), edit records, approve/reject/change status with remarks, and delete records with confirmation.
- **Document Upload, Preview & Download**: Securely upload, view inline, download, and remove supporting documents (Aadhaar, Income Certificate, Community Certificate, Bonafide Certificate, Marksheet, etc.).

Excel exports are saved for authenticated administrators under the Reports page. Export files are stored in the private `instance/reports/` directory, which is excluded from version control because it may contain student and banking information.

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
3. Copy `.env.example` to `.env` and update your MySQL credentials:
   ```env
   SECRET_KEY=replace-with-a-strong-random-secret-key
   DB_HOST=localhost
   DB_PORT=3306
   DB_USER=root
   DB_PASSWORD=your_mysql_password
   DB_NAME=student_scholarship_db
   ADMIN_USERNAME=admin
   ADMIN_PASSWORD=Admin@123
   ```

### 3. Run the Application
```powershell
python app.py
```
Then open `http://127.0.0.1:5000` in your browser and sign in with the configured admin credentials (default: `admin` / `Admin@123`). On first run, the application seeds the default admin account, scholarship schemes, and sample student applications with sample PDF documents if the tables are empty.
