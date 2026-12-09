CREATE DATABASE IF NOT EXISTS arsip_desa CHARACTER SET utf8mb4;
USE arsip_desa;

CREATE TABLE IF NOT EXISTS users (
  id INT AUTO_INCREMENT PRIMARY KEY,
  username VARCHAR(50) NOT NULL UNIQUE,
  password_hash VARCHAR(255) NOT NULL,
  nama VARCHAR(100) NOT NULL,
  role ENUM('admin','operator') NOT NULL DEFAULT 'operator'
);

CREATE TABLE IF NOT EXISTS kategori (
  id INT AUTO_INCREMENT PRIMARY KEY,
  nama VARCHAR(100) NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS arsip (
  id INT AUTO_INCREMENT PRIMARY KEY,
  nomor VARCHAR(100) NOT NULL,
  judul VARCHAR(255) NOT NULL,
  jenis ENUM('Surat Masuk','Surat Keluar','Dokumen Administrasi') NOT NULL,
  kategori_id INT NULL,
  tanggal DATE NOT NULL,
  keterangan TEXT,
  nama_file VARCHAR(255),
  nama_asli VARCHAR(255),
  uploaded_by INT,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (kategori_id) REFERENCES kategori(id) ON DELETE SET NULL,
  FOREIGN KEY (uploaded_by) REFERENCES users(id) ON DELETE SET NULL
);

INSERT IGNORE INTO kategori (nama) VALUES
 ('Kependudukan'), ('Keuangan'), ('Pemerintahan'), ('Pembangunan'), ('Umum');

 CREATE TABLE IF NOT EXISTS informasi (
  id INT AUTO_INCREMENT PRIMARY KEY,
  judul VARCHAR(200) NOT NULL,
  isi TEXT,
  gambar VARCHAR(255),
  tanggal DATE NOT NULL,
  tampil TINYINT(1) NOT NULL DEFAULT 1,
  dibuat_oleh INT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) CHARACTER SET utf8mb4;