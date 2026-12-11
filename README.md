# Student Scholarship Management System

A full-stack web application built with **Python Flask**, **Flask-SQLAlchemy**, **Flask-Login**, **Bootstrap 5**, and **MySQL** (`student_scholarship_db`) for managing student scholarship applications, verification, documents, and administrative reviews.

## Features

- **Admin Authentication**: Secure login/logout with Werkzeug password hashing and session-based CSRF protection.
- **Dynamic Dashboard Statistics**: Total, Approved, Pending, and Rejected application counts queried live from the database.
- **Search & Filter Panel**: Filter by Student Name, Application ID (`APP-0001` or `1`), Register Number, Scholarship Name, Department, Academic Year, and Application Status, plus Reset and live table quick-search & column sorting.
- **Expandable Student Details (`+` / `-`)**: Clicking the green `+` button expands a 4-section detail view directly beneath the student row (Personal Information, Academic Information, Scholarship Information, and Document Information) and switches to a red `-` collapse button.
- **Application & Student Management**: Add new applications (for new or existing students), edit records, approve/reject/change status with remarks, and delete records with confirmation.
- **Document Upload, Preview & Download**: Securely upload, view inline, download, and remove supporting documents (Aadhaar, Income Certificate, Community Certificate, Bonafide Certificate, Marksheet, etc.).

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
