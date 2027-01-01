-- IntelliVendor MySQL Schema (MySQL 8.0+)
-- Matches SBU24CS6DSC300 Project Plan §3.2 + Vendor Portal, UPI Records & Admin Notifications.

CREATE DATABASE IF NOT EXISTS intellivendor
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;

USE intellivendor;

CREATE TABLE IF NOT EXISTS vendors (
    vendor_id      INT AUTO_INCREMENT PRIMARY KEY,
    vendor_name    VARCHAR(150) NOT NULL,
    contact_person VARCHAR(100),
    email          VARCHAR(150),
    phone          VARCHAR(40),
    address        VARCHAR(255),
    upi_id         VARCHAR(100),
    category       VARCHAR(80) NOT NULL DEFAULT 'General',
    status         ENUM('Active', 'Inactive', 'Under Review', 'Pending Approval') NOT NULL DEFAULT 'Active',
    created_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS users (
    user_id       INT AUTO_INCREMENT PRIMARY KEY,
    name          VARCHAR(100) NOT NULL,
    email         VARCHAR(150) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    role          ENUM('admin', 'staff', 'vendor') NOT NULL DEFAULT 'staff',
    vendor_id     INT NULL,
    is_active     TINYINT(1) NOT NULL DEFAULT 1,
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (vendor_id) REFERENCES vendors(vendor_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS purchase_orders (
    order_id      INT AUTO_INCREMENT PRIMARY KEY,
    po_number     VARCHAR(40) NOT NULL UNIQUE,
    vendor_id     INT NOT NULL,
    created_by    INT,
    order_date    DATE NOT NULL,
    expected_date DATE NOT NULL,
    total_amount  DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    status        ENUM('Pending', 'Approved', 'Completed', 'Cancelled') NOT NULL DEFAULT 'Pending',
    notes         VARCHAR(255),
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (vendor_id) REFERENCES vendors(vendor_id) ON DELETE RESTRICT,
    FOREIGN KEY (created_by) REFERENCES users(user_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS order_items (
    item_id     INT AUTO_INCREMENT PRIMARY KEY,
    order_id    INT NOT NULL,
    item_name   VARCHAR(150) NOT NULL,
    ordered_qty INT NOT NULL DEFAULT 1,
    unit_price  DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
    FOREIGN KEY (order_id) REFERENCES purchase_orders(order_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS deliveries (
    delivery_id     INT AUTO_INCREMENT PRIMARY KEY,
    order_id        INT NOT NULL,
    delivery_date   DATE,
    ordered_qty     INT NOT NULL,
    received_qty    INT NOT NULL,
    accepted_qty    INT NOT NULL,
    delay_days      INT NOT NULL DEFAULT 0,
    delivery_status ENUM('On Time', 'Delayed', 'Pending') NOT NULL DEFAULT 'Pending',
    remarks         VARCHAR(255),
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (order_id) REFERENCES purchase_orders(order_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS payments (
    payment_id     INT AUTO_INCREMENT PRIMARY KEY,
    voucher_no     VARCHAR(40) NOT NULL UNIQUE,
    order_id       INT NOT NULL,
    amount         DECIMAL(12, 2) NOT NULL,
    payment_date   DATE,
    payment_method ENUM('Bank Transfer (NEFT/RTGS)', 'UPI', 'Cheque', 'Cash', 'Not Recorded') NOT NULL DEFAULT 'Bank Transfer (NEFT/RTGS)',
    reference_no   VARCHAR(80),
    status         ENUM('Unpaid', 'Partially Paid', 'Paid', 'Pending Verification') NOT NULL DEFAULT 'Unpaid',
    notes          VARCHAR(255),
    created_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (order_id) REFERENCES purchase_orders(order_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS risk_reviews (
    review_id         INT AUTO_INCREMENT PRIMARY KEY,
    vendor_id         INT,
    order_id          INT,
    input_late_rate   DECIMAL(5, 3) NOT NULL,
    input_avg_delay   DECIMAL(6, 2) NOT NULL,
    input_accept_rate DECIMAL(5, 3) NOT NULL,
    input_lead_days   INT NOT NULL,
    input_order_value DECIMAL(12, 2) NOT NULL,
    input_category    VARCHAR(80) NOT NULL,
    risk_level        ENUM('Low', 'Medium', 'High') NOT NULL,
    probability       DECIMAL(5, 2) NOT NULL,
    model_version     VARCHAR(40) NOT NULL,
    review_status     ENUM('Pending Review', 'Acknowledged', 'Escalated', 'Dismissed') NOT NULL DEFAULT 'Pending Review',
    reviewer_note     VARCHAR(255),
    reviewed_by       INT,
    created_at        TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (vendor_id) REFERENCES vendors(vendor_id) ON DELETE SET NULL,
    FOREIGN KEY (order_id) REFERENCES purchase_orders(order_id) ON DELETE SET NULL,
    FOREIGN KEY (reviewed_by) REFERENCES users(user_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    notification_id   INT AUTO_INCREMENT PRIMARY KEY,
    user_id           INT NOT NULL,
    title             VARCHAR(150) NOT NULL,
    message           VARCHAR(500) NOT NULL,
    alert_type        ENUM('info', 'success', 'warning', 'registration', 'payment') NOT NULL DEFAULT 'info',
    link_url          VARCHAR(255),
    related_vendor_id INT NULL,
    is_read           TINYINT(1) NOT NULL DEFAULT 0,
    created_at        TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS app_settings (
    setting_key   VARCHAR(80) PRIMARY KEY,
    setting_value VARCHAR(255) NOT NULL,
    updated_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);
