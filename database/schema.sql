-- =============================================================================
-- Student Scholarship Management System - MySQL Schema
-- Database: student_scholarship_db
-- =============================================================================

CREATE DATABASE IF NOT EXISTS student_scholarship_db
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE student_scholarship_db;

-- 1. Admin Table
CREATE TABLE IF NOT EXISTS admin (
    admin_id INT AUTO_INCREMENT PRIMARY KEY,
    username VARCHAR(80) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 2. College Portal Accounts
CREATE TABLE IF NOT EXISTS colleges (
    college_id INT AUTO_INCREMENT PRIMARY KEY,
    college_name VARCHAR(200) NOT NULL UNIQUE,
    college_key VARCHAR(200) NOT NULL UNIQUE,
    username VARCHAR(80) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 3. Students Table
CREATE TABLE IF NOT EXISTS students (
    student_id INT AUTO_INCREMENT PRIMARY KEY,
    register_number VARCHAR(50) NULL UNIQUE,
    student_name VARCHAR(150) NOT NULL,
    location VARCHAR(150) NULL,
    date_of_birth DATE NULL,
    gender ENUM('Male', 'Female', 'Other') NULL,
    mobile_number VARCHAR(20) NOT NULL,
    account_no VARCHAR(30) NULL,
    bank_name VARCHAR(150) NULL,
    bank_branch VARCHAR(150) NULL,
    ifsc_code VARCHAR(30) NULL,
    email VARCHAR(150) NULL,
    address TEXT NULL,
    department VARCHAR(120) NULL,
    college_name VARCHAR(200) NOT NULL,
    course VARCHAR(120) NULL,
    degree VARCHAR(100) NULL,
    current_year VARCHAR(30) NOT NULL,
    community VARCHAR(80) NULL,
    community_certificate_attached VARCHAR(30) NULL,
    income VARCHAR(60) NULL,
    income_certificate_attached VARCHAR(30) NULL,
    photo_path VARCHAR(255) NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_student_name (student_name),
    INDEX idx_department (department),
    INDEX idx_location (location),
    INDEX idx_account_no (account_no),
    INDEX idx_mobile_number (mobile_number)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 4. Scholarships Table
CREATE TABLE IF NOT EXISTS scholarships (
    scholarship_id INT AUTO_INCREMENT PRIMARY KEY,
    scholarship_name VARCHAR(150) NOT NULL UNIQUE,
    scholarship_category VARCHAR(100) NOT NULL,
    scholarship_description TEXT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 5. Applications Table
CREATE TABLE IF NOT EXISTS applications (
    application_id INT AUTO_INCREMENT PRIMARY KEY,
    sr_no INT NULL,
    student_id INT NOT NULL,
    scholarship_id INT NULL,
    academic_year VARCHAR(20) NOT NULL,
    application_date DATE NOT NULL,
    scholarship_amount DECIMAL(12, 2) NULL,
    cgpa DECIMAL(5, 2) NOT NULL DEFAULT 0.00,
    percentage_grade VARCHAR(50) NULL,
    application_status ENUM('Pending', 'Approved', 'Rejected') NOT NULL DEFAULT 'Pending',
    admin_remarks TEXT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_applications_student
        FOREIGN KEY (student_id) REFERENCES students(student_id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_applications_scholarship
        FOREIGN KEY (scholarship_id) REFERENCES scholarships(scholarship_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT uq_student_scholarship_year
        UNIQUE (student_id, scholarship_id, academic_year),
    INDEX idx_application_status (application_status),
    INDEX idx_academic_year (academic_year)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 5. Deleted Application Archive
CREATE TABLE IF NOT EXISTS deleted_applications (
    deleted_record_id INT AUTO_INCREMENT PRIMARY KEY,
    original_application_id INT NOT NULL,
    academic_year VARCHAR(20) NOT NULL,
    snapshot JSON NOT NULL,
    deleted_by VARCHAR(80) NULL,
    deleted_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_deleted_application_id (original_application_id),
    INDEX idx_deleted_academic_year (academic_year)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 5b. Section-wise Change History
CREATE TABLE IF NOT EXISTS change_history (
    change_id INT AUTO_INCREMENT PRIMARY KEY,
    section VARCHAR(40) NOT NULL,
    action VARCHAR(50) NOT NULL,
    academic_year VARCHAR(20) NULL,
    student_id INT NULL,
    application_id INT NULL,
    record_label VARCHAR(200) NOT NULL,
    field_or_target VARCHAR(200) NOT NULL,
    previous_value TEXT NULL,
    new_value TEXT NULL,
    details TEXT NULL,
    performed_by VARCHAR(80) NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_history_section (section),
    INDEX idx_history_academic_year (academic_year),
    INDEX idx_history_performed_by (performed_by),
    INDEX idx_history_created_at (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 6. Documents Table
CREATE TABLE IF NOT EXISTS documents (
    document_id INT AUTO_INCREMENT PRIMARY KEY,
    application_id INT NOT NULL,
    document_name VARCHAR(120) NOT NULL,
    document_path VARCHAR(255) NOT NULL,
    upload_date DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_documents_application
        FOREIGN KEY (application_id) REFERENCES applications(application_id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    INDEX idx_doc_application (application_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- =============================================================================
-- Seed Scholarships (Idempotent)
-- =============================================================================
INSERT IGNORE INTO scholarships (scholarship_name, scholarship_category, scholarship_description) VALUES
('Merit Excellence Scholarship', 'Merit-Based', 'Awarded to top academic performers maintaining CGPA above 8.5.'),
('Post-Matric Financial Aid', 'Need-Based', 'Financial support for students from economically weaker backgrounds.'),
('STEM Innovation Grant', 'Research & Technical', 'Supports engineering and science undergraduates pursuing technical innovation.'),
('First Graduate Tuition Waiver', 'Government / State', 'Tuition assistance for first-generation college graduates.'),
('Women in Engineering Fellowship', 'Diversity & Inclusion', 'Encourages women pursuing undergraduate and postgraduate STEM degrees.'),
('Sports & Cultural Achievers Award', 'Extracurricular', 'Recognizes state and national level student athletes and artists.');
