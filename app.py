import os
import io
import csv
import uuid
import zipfile
from datetime import datetime, date
from functools import wraps

import pymysql
from flask import (Flask, render_template, request, redirect, url_for,
                   session, flash, send_from_directory, send_file, abort)
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = "ganti-dengan-kunci-rahasia-anda"
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024  # maks 20 MB

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)
KK_DIR = os.path.join(UPLOAD_DIR, "kk")
os.makedirs(KK_DIR, exist_ok=True)
INFO_DIR = os.path.join(UPLOAD_DIR, "informasi")          # gambar Informasi Resmi Desa
os.makedirs(INFO_DIR, exist_ok=True)
ALLOWED_GAMBAR = {"jpg", "jpeg", "png", "webp"}
BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli",
         "Agustus", "September", "Oktober", "November", "Desember"]
ALLOWED_FOTO = {"jpg", "jpeg", "png", "pdf"}
ALLOWED = {"pdf", "doc", "docx", "xls", "xlsx", "jpg", "jpeg", "png"}
JENIS = ["Surat Masuk", "Surat Keluar", "Dokumen Administrasi"]

# Pilihan isian data penduduk
AGAMA = ["Islam", "Kristen", "Katolik", "Hindu", "Buddha", "Konghucu"]
PENDIDIKAN = ["Tidak/Belum Sekolah", "SD", "SMP", "SMA", "Diploma", "S1", "S2", "S3"]
STATUS_KAWIN = ["Belum Kawin", "Kawin", "Cerai Hidup", "Cerai Mati"]
HUBUNGAN = ["Kepala Keluarga", "Istri", "Suami", "Anak", "Menantu", "Cucu",
            "Orang Tua", "Mertua", "Famili Lain", "Lainnya"]
STATUS_PEND = ["Tetap", "Pindah", "Meninggal"]
OPSI = dict(agama=AGAMA, pendidikan=PENDIDIKAN, status_kawin=STATUS_KAWIN,
            hubungan=HUBUNGAN, status=STATUS_PEND)

# Data profil bawaan (dipakai kalau belum pernah diedit lewat menu Profil Desa).
DESA = dict(
    nama="Desa Lueng Baro",
    kabupaten="Kabupaten Nagan Raya",
    provinsi="Aceh",
    alamat="Isi alamat lengkap Kantor Desa Lueng Baro",
    telepon="Isi nomor telepon",
    email="Isi email desa",
    jam_kerja="Senin - Jumat, 08.00 - 16.00 WIB",
    luas="Isi luas wilayah",
    penduduk="Isi jumlah penduduk",
    dusun="Isi jumlah dusun",
    sejarah="Isi sejarah atau gambaran singkat Desa Lueng Baro di sini. Teks ini tampil di bagian Profil Desa pada halaman beranda.",
    visi="Isi visi desa di sini.",
    misi=[
        "Isi misi pertama desa.",
        "Isi misi kedua desa.",
        "Isi misi ketiga desa.",
    ],
)

DB = dict(host="localhost", user="root", password="", database="arsip_desa",
          charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor)


# ---------- helper database ----------
def query(sql, args=(), one=False, commit=False):
    conn = pymysql.connect(**DB)
    try:
        with conn.cursor() as cur:
            cur.execute(sql, args)
            if commit:
                conn.commit()
                return cur.lastrowid
            rows = cur.fetchall()
            return (rows[0] if rows else None) if one else rows
    finally:
        conn.close()


def ensure_admin():
    if not query("SELECT id FROM users LIMIT 1", one=True):
        query("INSERT INTO users (username,password_hash,nama,role) VALUES (%s,%s,%s,'admin')",
              ("admin", generate_password_hash("admin123"), "Administrator"), commit=True)


# ---------- profil desa (bisa diedit dari aplikasi) ----------
FIELD_PROFIL = ["luas", "penduduk", "dusun", "sejarah", "visi", "misi",
                "alamat", "telepon", "email", "jam_kerja"]


def ambil_desa():
    """Gabungkan data bawaan (DESA) dengan data yang disimpan di database."""
    d = dict(DESA)
    try:
        for r in query("SELECT kunci, nilai FROM pengaturan"):
            if r["kunci"] in FIELD_PROFIL:
                d[r["kunci"]] = r["nilai"] or ""
    except pymysql.err.Error:
        pass
    if isinstance(d["misi"], str):               # misi disimpan 1 baris = 1 poin
        d["misi"] = [m.strip() for m in d["misi"].splitlines() if m.strip()]
    return d


# ---------- hak akses ----------
def login_required(f):
    @wraps(f)
    def w(*a, **k):
        if "uid" not in session:
            return redirect(url_for("login"))
        return f(*a, **k)
    return w


def admin_required(f):
    # Semua petugas yang punya akun boleh memakai semua fitur.
    return login_required(f)


def allowed(name):
    return "." in name and name.rsplit(".", 1)[1].lower() in ALLOWED


# ---------- pembagian akses ----------
# Terbuka untuk umum: beranda, halaman login, file statis, serta informasi resmi
# (halaman baca + gambarnya). Semua halaman lain khusus operator yang sudah login.
HALAMAN_PUBLIK = {"static", "login", "beranda", "informasi_detail", "informasi_gambar"}


@app.before_request
def wajib_login():
    if request.endpoint is None or request.endpoint in HALAMAN_PUBLIK:
        return None
    if "uid" not in session:
        return redirect(url_for("login"))
    return None


# ---------- beranda & login ----------
@app.route("/")
def beranda():
    hari_ini = date.today().isoformat()
    try:
        if session.get("hit") != hari_ini:  # hitung 1x per pengunjung per hari
            query("""INSERT INTO pengunjung (tanggal, jumlah) VALUES (CURDATE(), 1)
                     ON DUPLICATE KEY UPDATE jumlah = jumlah + 1""", commit=True)
            session["hit"] = hari_ini
        row = query("SELECT jumlah FROM pengunjung WHERE tanggal=CURDATE()", one=True)
        pengunjung = row["jumlah"] if row else 0
        total_arsip = query("SELECT COUNT(*) c FROM arsip", one=True)["c"]
    except pymysql.err.Error:
        pengunjung, total_arsip = 0, 0
    try:
        siapkan_informasi()
        informasi = query("""SELECT id, judul, isi, gambar, tanggal FROM informasi
                             WHERE tampil=1 ORDER BY tanggal DESC, id DESC LIMIT 6""")
    except pymysql.err.Error:
        informasi = []
    return render_template("beranda.html", d=ambil_desa(), pengunjung=pengunjung,
                           total_arsip=total_arsip, informasi=informasi)


@app.route("/login", methods=["GET", "POST"])
def login():
    if "uid" in session:
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        u = query("SELECT * FROM users WHERE username=%s",
                  (request.form["username"].strip(),), one=True)
        if u and check_password_hash(u["password_hash"], request.form["password"]):
            session.update(uid=u["id"], nama=u["nama"], role=u["role"])
            return redirect(url_for("dashboard"))
        flash("Username atau password salah.", "error")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("beranda"))


# ---------- edit profil desa ----------
@app.route("/profil", methods=["GET", "POST"])
@login_required
def profil():
    if request.method == "POST":
        for k in FIELD_PROFIL:
            query("""INSERT INTO pengaturan (kunci, nilai) VALUES (%s, %s)
                     ON DUPLICATE KEY UPDATE nilai = VALUES(nilai)""",
                  (k, request.form.get(k, "").strip()), commit=True)
        flash("Profil desa berhasil disimpan. Perubahan sudah tampil di Beranda.", "ok")
        return redirect(url_for("profil"))
    d = ambil_desa()
    d["misi_teks"] = "\n".join(d["misi"])
    return render_template("profil_form.html", d=d)


# ---------- dashboard ----------
@app.route("/dashboard")
@login_required
def dashboard():
    total = query("SELECT COUNT(*) c FROM arsip", one=True)["c"]
    per_jenis = {j: 0 for j in JENIS}
    for r in query("SELECT jenis, COUNT(*) c FROM arsip GROUP BY jenis"):
        per_jenis[r["jenis"]] = r["c"]
    terbaru = query("""SELECT a.*, k.nama kategori FROM arsip a
                       LEFT JOIN kategori k ON a.kategori_id=k.id
                       ORDER BY a.id DESC LIMIT 5""")
    return render_template("dashboard.html", total=total, per_jenis=per_jenis, terbaru=terbaru)


# ---------- arsip: daftar + pencarian + pengelompokan ----------
@app.route("/arsip")
@login_required
def arsip():
    q = request.args.get("q", "").strip()
    jenis = request.args.get("jenis", "")
    kat = request.args.get("kategori", "")
    sql = """SELECT a.*, k.nama kategori FROM arsip a
             LEFT JOIN kategori k ON a.kategori_id=k.id WHERE 1=1"""
    args = []
    if q:
        sql += " AND (a.nomor LIKE %s OR a.judul LIKE %s OR a.keterangan LIKE %s)"
        args += [f"%{q}%"] * 3
    if jenis:
        sql += " AND a.jenis=%s"
        args.append(jenis)
    if kat:
        sql += " AND a.kategori_id=%s"
        args.append(kat)
    sql += " ORDER BY a.tanggal DESC, a.id DESC"
    return render_template("arsip.html", data=query(sql, args), jenis_list=JENIS,
                           kategori=query("SELECT * FROM kategori ORDER BY nama"),
                           q=q, jenis=jenis, kat=kat)


def simpan_file(f):
    if not f or not f.filename:
        return None, None
    if not allowed(f.filename):
        raise ValueError("Tipe file tidak diizinkan (pdf, doc, docx, xls, xlsx, jpg, png).")
    ext = f.filename.rsplit(".", 1)[1].lower()
    nama = f"{uuid.uuid4().hex}.{ext}"
    f.save(os.path.join(UPLOAD_DIR, nama))
    return nama, f.filename


# ---------- arsip: tambah ----------
@app.route("/arsip/tambah", methods=["GET", "POST"])
@login_required
def arsip_tambah():
    kategori = query("SELECT * FROM kategori ORDER BY nama")
    if request.method == "POST":
        f = request.form
        try:
            nama, asli = simpan_file(request.files.get("file"))
        except ValueError as e:
            flash(str(e), "error")
            return render_template("arsip_form.html", a=f, kategori=kategori, jenis_list=JENIS, mode="Tambah")
        query("""INSERT INTO arsip (nomor,judul,jenis,kategori_id,tanggal,keterangan,nama_file,nama_asli,uploaded_by)
                 VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
              (f["nomor"], f["judul"], f["jenis"], f.get("kategori_id") or None,
               f["tanggal"], f["keterangan"], nama, asli, session["uid"]), commit=True)
        flash("Arsip berhasil ditambahkan.", "ok")
        return redirect(url_for("arsip"))
    return render_template("arsip_form.html", a={}, kategori=kategori, jenis_list=JENIS, mode="Tambah")


# ---------- arsip: ubah ----------
@app.route("/arsip/<int:id>/ubah", methods=["GET", "POST"])
@login_required
def arsip_ubah(id):
    a = query("SELECT * FROM arsip WHERE id=%s", (id,), one=True)
    if not a:
        abort(404)
    kategori = query("SELECT * FROM kategori ORDER BY nama")
    if request.method == "POST":
        f = request.form
        try:
            nama, asli = simpan_file(request.files.get("file"))
        except ValueError as e:
            flash(str(e), "error")
            return render_template("arsip_form.html", a=a, kategori=kategori, jenis_list=JENIS, mode="Ubah")
        if nama:  # ganti file lama
            if a["nama_file"]:
                try:
                    os.remove(os.path.join(UPLOAD_DIR, a["nama_file"]))
                except OSError:
                    pass
        else:
            nama, asli = a["nama_file"], a["nama_asli"]
        query("""UPDATE arsip SET nomor=%s,judul=%s,jenis=%s,kategori_id=%s,tanggal=%s,
                 keterangan=%s,nama_file=%s,nama_asli=%s WHERE id=%s""",
              (f["nomor"], f["judul"], f["jenis"], f.get("kategori_id") or None,
               f["tanggal"], f["keterangan"], nama, asli, id), commit=True)
        flash("Arsip berhasil diubah.", "ok")
        return redirect(url_for("arsip"))
    return render_template("arsip_form.html", a=a, kategori=kategori, jenis_list=JENIS, mode="Ubah")


# ---------- arsip: hapus ----------
@app.route("/arsip/<int:id>/hapus", methods=["POST"])
@admin_required
def arsip_hapus(id):
    a = query("SELECT * FROM arsip WHERE id=%s", (id,), one=True)
    if a:
        if a["nama_file"]:
            try:
                os.remove(os.path.join(UPLOAD_DIR, a["nama_file"]))
            except OSError:
                pass
        query("DELETE FROM arsip WHERE id=%s", (id,), commit=True)
        flash("Arsip dihapus.", "ok")
    return redirect(url_for("arsip"))


# ---------- unduh ----------
@app.route("/arsip/<int:id>/unduh")
@login_required
def arsip_unduh(id):
    a = query("SELECT * FROM arsip WHERE id=%s", (id,), one=True)
    if not a or not a["nama_file"]:
        abort(404)
    return send_from_directory(UPLOAD_DIR, a["nama_file"], as_attachment=True,
                               download_name=a["nama_asli"])


# ---------- kategori ----------
@app.route("/kategori", methods=["GET", "POST"])
@admin_required
def kategori():
    if request.method == "POST":
        nama = request.form["nama"].strip()
        if nama:
            try:
                query("INSERT INTO kategori (nama) VALUES (%s)", (nama,), commit=True)
                flash("Kategori ditambahkan.", "ok")
            except pymysql.err.IntegrityError:
                flash("Kategori sudah ada.", "error")
        return redirect(url_for("kategori"))
    return render_template("kategori.html", data=query("""SELECT k.*, COUNT(a.id) jumlah FROM kategori k
                           LEFT JOIN arsip a ON a.kategori_id=k.id GROUP BY k.id ORDER BY k.nama"""))


@app.route("/kategori/<int:id>/hapus", methods=["POST"])
@admin_required
def kategori_hapus(id):
    query("DELETE FROM kategori WHERE id=%s", (id,), commit=True)
    flash("Kategori dihapus.", "ok")
    return redirect(url_for("kategori"))


# ---------- pengguna ----------
@app.route("/users", methods=["GET", "POST"])
@admin_required
def users():
    if request.method == "POST":
        f = request.form
        try:
            query("INSERT INTO users (username,password_hash,nama,role) VALUES (%s,%s,%s,%s)",
                  (f["username"].strip(), generate_password_hash(f["password"]), f["nama"], "petugas"),
                  commit=True)
            flash("Pengguna ditambahkan.", "ok")
        except pymysql.err.IntegrityError:
            flash("Username sudah dipakai.", "error")
        return redirect(url_for("users"))
    return render_template("users.html", data=query("SELECT * FROM users ORDER BY id"))


@app.route("/users/<int:id>/hapus", methods=["POST"])
@admin_required
def users_hapus(id):
    if id == session["uid"]:
        flash("Tidak bisa menghapus akun yang sedang dipakai.", "error")
    else:
        query("DELETE FROM users WHERE id=%s", (id,), commit=True)
        flash("Pengguna dihapus.", "ok")
    return redirect(url_for("users"))


@app.route("/users/<int:id>/password", methods=["POST"])
@admin_required
def users_password(id):
    pw = request.form["password"]
    if len(pw) < 6:
        flash("Password minimal 6 karakter.", "error")
    else:
        query("UPDATE users SET password_hash=%s WHERE id=%s",
              (generate_password_hash(pw), id), commit=True)
        flash("Password diperbarui.", "ok")
    return redirect(url_for("users"))


# ---------- kependudukan: data dusun ----------
@app.route("/kependudukan")
@login_required
def kependudukan():
    dusun = query("""
        SELECT d.*,
          (SELECT COUNT(*) FROM kk WHERE kk.dusun_id=d.id) AS jml_kk,
          (SELECT COUNT(*) FROM penduduk p WHERE p.dusun_id=d.id AND p.status='Tetap') AS jiwa,
          (SELECT COUNT(*) FROM penduduk p WHERE p.dusun_id=d.id AND p.status='Tetap' AND p.jenis_kelamin='L') AS laki,
          (SELECT COUNT(*) FROM penduduk p WHERE p.dusun_id=d.id AND p.status='Tetap' AND p.jenis_kelamin='P') AS perempuan
        FROM dusun d ORDER BY d.id""")
    total = dict(
        kk=sum(x["jml_kk"] for x in dusun),
        jiwa=sum(x["jiwa"] for x in dusun),
        laki=sum(x["laki"] for x in dusun),
        perempuan=sum(x["perempuan"] for x in dusun),
    )
    return render_template("kependudukan.html", dusun=dusun, total=total)


@app.route("/dusun/<int:id>")
@login_required
def dusun_detail(id):
    d = query("SELECT * FROM dusun WHERE id=%s", (id,), one=True)
    if not d:
        abort(404)
    daftar_kk = query("""SELECT k.*,
                         (SELECT COUNT(*) FROM penduduk p WHERE p.kk_id=k.id AND p.status='Tetap') AS anggota
                         FROM kk k WHERE k.dusun_id=%s ORDER BY k.kepala_keluarga""", (id,))
    warga = query("SELECT * FROM penduduk WHERE dusun_id=%s ORDER BY nama LIMIT 200", (id,))
    return render_template("dusun_detail.html", d=d, daftar_kk=daftar_kk, warga=warga)


@app.route("/dusun/<int:id>/ubah", methods=["POST"])
@admin_required
def dusun_ubah(id):
    nama = request.form["nama"].strip()
    kepala = request.form.get("kepala_dusun", "").strip() or None
    if not nama:
        flash("Nama dusun tidak boleh kosong.", "error")
    else:
        try:
            query("UPDATE dusun SET nama=%s, kepala_dusun=%s WHERE id=%s",
                  (nama, kepala, id), commit=True)
            flash("Data dusun diperbarui.", "ok")
        except pymysql.err.IntegrityError:
            flash("Nama dusun sudah dipakai.", "error")
    return redirect(url_for("dusun_detail", id=id))


# ---------- kependudukan: data KK ----------
def validasi_kk(f):
    no_kk = f.get("no_kk", "").strip()
    if not (no_kk.isdigit() and len(no_kk) == 16):
        return "No. KK harus 16 digit angka."
    if not f.get("kepala_keluarga", "").strip():
        return "Nama kepala keluarga wajib diisi."
    if not f.get("dusun_id"):
        return "Dusun wajib dipilih."
    return None


def simpan_foto_kk(f):
    """Simpan foto/scan KK. Mengembalikan (nama_tersimpan, nama_asli) atau (None, None)."""
    if not f or not f.filename:
        return None, None
    ext = f.filename.rsplit(".", 1)[-1].lower() if "." in f.filename else ""
    if ext not in ALLOWED_FOTO:
        raise ValueError("Foto KK harus berformat JPG, PNG, atau PDF.")
    nama = f"{uuid.uuid4().hex}.{ext}"
    f.save(os.path.join(KK_DIR, nama))
    return nama, f.filename


def hapus_file_kk(nama):
    if nama:
        try:
            os.remove(os.path.join(KK_DIR, nama))
        except OSError:
            pass


@app.route("/kk")
@login_required
def kk_daftar():
    q = request.args.get("q", "").strip()
    dus = request.args.get("dusun", "")
    sql = """SELECT k.*, d.nama AS dusun,
             (SELECT COUNT(*) FROM penduduk p WHERE p.kk_id=k.id AND p.status='Tetap') AS anggota
             FROM kk k JOIN dusun d ON k.dusun_id=d.id WHERE 1=1"""
    args = []
    if q:
        sql += " AND (k.no_kk LIKE %s OR k.kepala_keluarga LIKE %s)"
        args += [f"%{q}%"] * 2
    if dus:
        sql += " AND k.dusun_id=%s"
        args.append(dus)
    sql += " ORDER BY d.id, k.kepala_keluarga"
    return render_template("kk.html", data=query(sql, args),
                           dusun=query("SELECT * FROM dusun ORDER BY id"), q=q, dus=dus)


@app.route("/kk/tambah", methods=["GET", "POST"])
@login_required
def kk_tambah():
    dusun = query("SELECT * FROM dusun ORDER BY id")
    if request.method == "POST":
        f = request.form
        err = validasi_kk(f)
        if err:
            flash(err, "error")
            return render_template("kk_form.html", k=f, dusun=dusun, mode="Tambah")
        try:
            nama, asli = simpan_foto_kk(request.files.get("foto"))
        except ValueError as e:
            flash(str(e), "error")
            return render_template("kk_form.html", k=f, dusun=dusun, mode="Tambah")
        try:
            new_id = query("""INSERT INTO kk (no_kk,kepala_keluarga,dusun_id,foto_kk,foto_asli)
                              VALUES (%s,%s,%s,%s,%s)""",
                           (f["no_kk"].strip(), f["kepala_keluarga"].strip(),
                            f["dusun_id"], nama, asli), commit=True)
        except pymysql.err.IntegrityError:
            hapus_file_kk(nama)
            flash("No. KK sudah terdaftar.", "error")
            return render_template("kk_form.html", k=f, dusun=dusun, mode="Tambah")
        flash("Data KK berhasil ditambahkan.", "ok")
        return redirect(url_for("kk_detail", id=new_id))
    return render_template("kk_form.html", k={"dusun_id": request.args.get("dusun", type=int)},
                           dusun=dusun, mode="Tambah")


@app.route("/kk/<int:id>")
@login_required
def kk_detail(id):
    k = query("""SELECT k.*, d.nama AS dusun FROM kk k
                 JOIN dusun d ON k.dusun_id=d.id WHERE k.id=%s""", (id,), one=True)
    if not k:
        abort(404)
    anggota = query("SELECT * FROM penduduk WHERE kk_id=%s ORDER BY tanggal_lahir, id", (id,))
    return render_template("kk_detail.html", k=k, anggota=anggota)


@app.route("/kk/<int:id>/foto")
@login_required
def kk_foto(id):
    k = query("SELECT foto_kk, foto_asli FROM kk WHERE id=%s", (id,), one=True)
    if not k or not k["foto_kk"]:
        abort(404)
    return send_from_directory(KK_DIR, k["foto_kk"],
                               as_attachment=(request.args.get("unduh") == "1"),
                               download_name=k["foto_asli"])


@app.route("/kk/<int:id>/ubah", methods=["GET", "POST"])
@login_required
def kk_ubah(id):
    k = query("SELECT * FROM kk WHERE id=%s", (id,), one=True)
    if not k:
        abort(404)
    dusun = query("SELECT * FROM dusun ORDER BY id")
    if request.method == "POST":
        f = request.form
        err = validasi_kk(f)
        if err:
            flash(err, "error")
            return render_template("kk_form.html", k=k, dusun=dusun, mode="Ubah")
        try:
            nama, asli = simpan_foto_kk(request.files.get("foto"))
        except ValueError as e:
            flash(str(e), "error")
            return render_template("kk_form.html", k=k, dusun=dusun, mode="Ubah")

        foto_baru, asli_baru = k["foto_kk"], k["foto_asli"]
        if nama:                                   # ada foto baru -> ganti yang lama
            hapus_file_kk(k["foto_kk"])
            foto_baru, asli_baru = nama, asli
        elif f.get("hapus_foto"):                  # centang "hapus foto"
            hapus_file_kk(k["foto_kk"])
            foto_baru, asli_baru = None, None
        try:
            query("""UPDATE kk SET no_kk=%s, kepala_keluarga=%s, dusun_id=%s,
                     foto_kk=%s, foto_asli=%s WHERE id=%s""",
                  (f["no_kk"].strip(), f["kepala_keluarga"].strip(), f["dusun_id"],
                   foto_baru, asli_baru, id), commit=True)
            # anggota keluarga ikut pindah dusun jika KK dipindah
            query("UPDATE penduduk SET dusun_id=%s WHERE kk_id=%s", (f["dusun_id"], id), commit=True)
        except pymysql.err.IntegrityError:
            flash("No. KK sudah dipakai KK lain.", "error")
            return render_template("kk_form.html", k=k, dusun=dusun, mode="Ubah")
        flash("Data KK berhasil diubah.", "ok")
        return redirect(url_for("kk_detail", id=id))
    return render_template("kk_form.html", k=k, dusun=dusun, mode="Ubah")


@app.route("/kk/<int:id>/hapus", methods=["POST"])
@admin_required
def kk_hapus(id):
    n = query("SELECT COUNT(*) c FROM penduduk WHERE kk_id=%s", (id,), one=True)["c"]
    if n > 0:
        flash(f"KK tidak bisa dihapus karena masih punya {n} anggota. Hapus atau pindahkan anggotanya dulu.", "error")
        return redirect(url_for("kk_detail", id=id))
    k = query("SELECT foto_kk FROM kk WHERE id=%s", (id,), one=True)
    if k:
        hapus_file_kk(k["foto_kk"])
    query("DELETE FROM kk WHERE id=%s", (id,), commit=True)
    flash("Data KK dihapus.", "ok")
    return redirect(url_for("kk_daftar"))


# ---------- kependudukan: data penduduk ----------
def daftar_kk_pilihan():
    return query("""SELECT k.id, k.no_kk, k.kepala_keluarga, d.nama AS dusun
                    FROM kk k JOIN dusun d ON k.dusun_id=d.id
                    ORDER BY d.id, k.kepala_keluarga""")


def validasi_penduduk(f):
    nik = f.get("nik", "").strip()
    if not (nik.isdigit() and len(nik) == 16):
        return "NIK harus 16 digit angka."
    if not f.get("nama", "").strip():
        return "Nama wajib diisi."
    if f.get("jenis_kelamin") not in ("L", "P"):
        return "Jenis kelamin wajib dipilih."
    if not f.get("kk_id"):
        return "Kartu Keluarga wajib dipilih."
    return None


def nilai_penduduk(f):
    """Susun nilai untuk INSERT/UPDATE. Dusun otomatis mengikuti dusun KK."""
    kk = query("SELECT dusun_id FROM kk WHERE id=%s", (f["kk_id"],), one=True)
    if not kk:
        return None

    def v(k):
        return f.get(k, "").strip() or None

    return (f["nik"].strip(), f["nama"].strip(), f["jenis_kelamin"],
            v("tempat_lahir"), v("tanggal_lahir"), v("agama"), v("pendidikan"),
            v("pekerjaan"), v("status_kawin"), v("hubungan_keluarga"),
            f["kk_id"], kk["dusun_id"], f.get("status") or "Tetap")


@app.route("/penduduk")
@login_required
def penduduk_daftar():
    q = request.args.get("q", "").strip()
    dus = request.args.get("dusun", "")
    jk = request.args.get("jk", "")
    st = request.args.get("status", "")
    sql = """SELECT p.*, d.nama AS dusun, k.no_kk,
             TIMESTAMPDIFF(YEAR, p.tanggal_lahir, CURDATE()) AS umur
             FROM penduduk p JOIN dusun d ON p.dusun_id=d.id
             LEFT JOIN kk k ON p.kk_id=k.id WHERE 1=1"""
    args = []
    if q:
        sql += " AND (p.nik LIKE %s OR p.nama LIKE %s)"
        args += [f"%{q}%"] * 2
    if dus:
        sql += " AND p.dusun_id=%s"
        args.append(dus)
    if jk:
        sql += " AND p.jenis_kelamin=%s"
        args.append(jk)
    if st:
        sql += " AND p.status=%s"
        args.append(st)
    sql += " ORDER BY d.id, p.nama LIMIT 500"
    return render_template("penduduk.html", data=query(sql, args),
                           dusun=query("SELECT * FROM dusun ORDER BY id"),
                           q=q, dus=dus, jk=jk, st=st, opsi=OPSI)
def form_penduduk(p, mode, daftar_kk):
    """Tampilkan form penduduk (dengan daftar semua dusun untuk penyaring KK)."""
    return render_template("penduduk_form.html", p=p, daftar_kk=daftar_kk, opsi=OPSI,
                           mode=mode, dusun=query("SELECT * FROM dusun ORDER BY id"))


@app.route("/penduduk/tambah", methods=["GET", "POST"])
@login_required
def penduduk_tambah():
    daftar_kk = daftar_kk_pilihan()
    if request.method == "POST":
        f = request.form
        err = validasi_penduduk(f)
        vals = None if err else nilai_penduduk(f)
        if not err and vals is None:
            err = "Kartu Keluarga tidak ditemukan."
        if err:
            flash(err, "error")
            return form_penduduk(f, "Tambah", daftar_kk)
        try:
            query("""INSERT INTO penduduk (nik,nama,jenis_kelamin,tempat_lahir,tanggal_lahir,
                     agama,pendidikan,pekerjaan,status_kawin,hubungan_keluarga,kk_id,dusun_id,status)
                     VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""", vals, commit=True)
        except pymysql.err.IntegrityError:
            flash("NIK sudah terdaftar.", "error")
            return form_penduduk(f, "Tambah", daftar_kk)
        flash("Data penduduk berhasil ditambahkan.", "ok")
        return redirect(url_for("kk_detail", id=f["kk_id"]))
    awal = {"kk_id": request.args.get("kk", type=int), "status": "Tetap"}
    return form_penduduk(awal, "Tambah", daftar_kk)


@app.route("/penduduk/<int:id>/ubah", methods=["GET", "POST"])
@login_required
def penduduk_ubah(id):
    p = query("SELECT * FROM penduduk WHERE id=%s", (id,), one=True)
    if not p:
        abort(404)
    daftar_kk = daftar_kk_pilihan()
    if request.method == "POST":
        f = request.form
        err = validasi_penduduk(f)
        vals = None if err else nilai_penduduk(f)
        if not err and vals is None:
            err = "Kartu Keluarga tidak ditemukan."
        if err:
            flash(err, "error")
            return form_penduduk(f, "Ubah", daftar_kk)
        try:
            query("""UPDATE penduduk SET nik=%s,nama=%s,jenis_kelamin=%s,tempat_lahir=%s,
                     tanggal_lahir=%s,agama=%s,pendidikan=%s,pekerjaan=%s,status_kawin=%s,
                     hubungan_keluarga=%s,kk_id=%s,dusun_id=%s,status=%s WHERE id=%s""",
                  vals + (id,), commit=True)
        except pymysql.err.IntegrityError:
            flash("NIK sudah dipakai penduduk lain.", "error")
            return form_penduduk(f, "Ubah", daftar_kk)
        flash("Data penduduk berhasil diubah.", "ok")
        return redirect(url_for("kk_detail", id=f["kk_id"]))
    return form_penduduk(p, "Ubah", daftar_kk)


@app.route("/penduduk/<int:id>/hapus", methods=["POST"])
@admin_required
def penduduk_hapus(id):
    query("DELETE FROM penduduk WHERE id=%s", (id,), commit=True)
    flash("Data penduduk dihapus.", "ok")
    kembali = request.form.get("kembali", "")
    if not kembali.startswith("/") or kembali.startswith("//"):   # hanya alamat di dalam aplikasi
        kembali = url_for("penduduk_daftar")
    return redirect(kembali)


# ---------- informasi resmi desa (tampil di Beranda, dikelola operator) ----------
_info_siap = False


def siapkan_informasi():
    """Buat tabel informasi otomatis kalau belum ada."""
    global _info_siap
    if not _info_siap:
        query("""CREATE TABLE IF NOT EXISTS informasi (
                   id INT AUTO_INCREMENT PRIMARY KEY,
                   judul VARCHAR(200) NOT NULL,
                   isi TEXT,
                   gambar VARCHAR(255),
                   tanggal DATE NOT NULL,
                   tampil TINYINT(1) NOT NULL DEFAULT 1,
                   dibuat_oleh INT NULL,
                   created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                 ) CHARACTER SET utf8mb4""", commit=True)
        _info_siap = True


@app.template_filter("tgl_id")
def tgl_id(d):
    try:
        return f"{d.day} {BULAN[d.month - 1]} {d.year}"
    except Exception:
        return str(d or "")


def simpan_gambar_info(f):
    """Simpan gambar informasi. Mengembalikan nama file tersimpan atau None."""
    if not f or not f.filename:
        return None
    ext = f.filename.rsplit(".", 1)[-1].lower() if "." in f.filename else ""
    if ext not in ALLOWED_GAMBAR:
        raise ValueError("Gambar harus berformat JPG, PNG, atau WEBP.")
    nama = f"{uuid.uuid4().hex}.{ext}"
    f.save(os.path.join(INFO_DIR, nama))
    return nama


def hapus_gambar_info(nama):
    if nama:
        try:
            os.remove(os.path.join(INFO_DIR, nama))
        except OSError:
            pass


def validasi_info(f):
    judul = f.get("judul", "").strip()
    if not judul:
        return "Judul wajib diisi."
    if len(judul) > 200:
        return "Judul maksimal 200 karakter."
    try:
        datetime.strptime(f.get("tanggal", ""), "%Y-%m-%d")
    except ValueError:
        return "Tanggal tidak valid."
    return None


@app.route("/informasi")
@login_required
def informasi_daftar():
    siapkan_informasi()
    data = query("SELECT * FROM informasi ORDER BY tanggal DESC, id DESC")
    return render_template("informasi.html", data=data)


@app.route("/informasi/tambah", methods=["GET", "POST"])
@login_required
def informasi_tambah():
    siapkan_informasi()
    if request.method == "POST":
        f = request.form
        err = validasi_info(f)
        nama = None
        if not err:
            try:
                nama = simpan_gambar_info(request.files.get("gambar"))
            except ValueError as e:
                err = str(e)
        if err:
            flash(err, "error")
            i = dict(f)
            i["tampil"] = 1 if f.get("tampil") else 0
            return render_template("informasi_form.html", i=i, mode="Tambah")
        query("""INSERT INTO informasi (judul, isi, gambar, tanggal, tampil, dibuat_oleh)
                 VALUES (%s,%s,%s,%s,%s,%s)""",
              (f["judul"].strip(), f.get("isi", "").strip(), nama, f["tanggal"],
               1 if f.get("tampil") else 0, session["uid"]), commit=True)
        flash("Informasi berhasil ditambahkan dan tampil di Beranda.", "ok")
        return redirect(url_for("informasi_daftar"))
    return render_template("informasi_form.html", mode="Tambah",
                           i={"tanggal": date.today().isoformat(), "tampil": 1})


@app.route("/informasi/<int:id>/ubah", methods=["GET", "POST"])
@login_required
def informasi_ubah(id):
    siapkan_informasi()
    i = query("SELECT * FROM informasi WHERE id=%s", (id,), one=True)
    if not i:
        abort(404)
    if request.method == "POST":
        f = request.form
        err = validasi_info(f)
        nama_baru = None
        if not err:
            try:
                nama_baru = simpan_gambar_info(request.files.get("gambar"))
            except ValueError as e:
                err = str(e)
        if err:
            flash(err, "error")
            data = dict(i)
            data.update(dict(f))
            data["tampil"] = 1 if f.get("tampil") else 0
            return render_template("informasi_form.html", i=data, mode="Ubah")
        gambar = i["gambar"]
        if nama_baru:                                  # ganti gambar
            hapus_gambar_info(gambar)
            gambar = nama_baru
        elif f.get("hapus_gambar") == "1":             # hapus gambar saja
            hapus_gambar_info(gambar)
            gambar = None
        query("""UPDATE informasi SET judul=%s, isi=%s, gambar=%s, tanggal=%s, tampil=%s
                 WHERE id=%s""",
              (f["judul"].strip(), f.get("isi", "").strip(), gambar, f["tanggal"],
               1 if f.get("tampil") else 0, id), commit=True)
        flash("Informasi berhasil diperbarui.", "ok")
        return redirect(url_for("informasi_daftar"))
    return render_template("informasi_form.html", i=i, mode="Ubah")


@app.route("/informasi/<int:id>/hapus", methods=["POST"])
@login_required
def informasi_hapus(id):
    i = query("SELECT gambar FROM informasi WHERE id=%s", (id,), one=True)
    if i:
        hapus_gambar_info(i["gambar"])
        query("DELETE FROM informasi WHERE id=%s", (id,), commit=True)
        flash("Informasi dihapus.", "ok")
    return redirect(url_for("informasi_daftar"))


@app.route("/informasi/<int:id>")
def informasi_detail(id):
    # Publik: hanya informasi yang berstatus "Tampil". Yang disembunyikan hanya untuk operator.
    siapkan_informasi()
    i = query("SELECT * FROM informasi WHERE id=%s", (id,), one=True)
    if not i or (not i["tampil"] and "uid" not in session):
        abort(404)
    return render_template("informasi_detail.html", i=i)


@app.route("/informasi/<int:id>/gambar")
def informasi_gambar(id):
    i = query("SELECT gambar, tampil FROM informasi WHERE id=%s", (id,), one=True)
    if not i or not i["gambar"] or (not i["tampil"] and "uid" not in session):
        abort(404)
    return send_from_directory(INFO_DIR, i["gambar"])


# ---------- pencadangan ----------
@app.route("/backup")
@admin_required
def backup():
    rows = query("""SELECT a.nomor,a.judul,a.jenis,k.nama kategori,a.tanggal,a.keterangan,a.nama_file,a.nama_asli
                    FROM arsip a LEFT JOIN kategori k ON a.kategori_id=k.id ORDER BY a.id""")
    csv_buf = io.StringIO()
    w = csv.writer(csv_buf)
    w.writerow(["nomor", "judul", "jenis", "kategori", "tanggal", "keterangan", "nama_file", "nama_asli"])
    for r in rows:
        w.writerow([r["nomor"], r["judul"], r["jenis"], r["kategori"], r["tanggal"],
                    r["keterangan"], r["nama_file"], r["nama_asli"]])
    mem = io.BytesIO()
    with zipfile.ZipFile(mem, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("data_arsip.csv", csv_buf.getvalue().encode("utf-8-sig"))
        for root, _, files in os.walk(UPLOAD_DIR):
            for fn in files:
                full = os.path.join(root, fn)
                rel = os.path.relpath(full, UPLOAD_DIR).replace("\\", "/")
                z.write(full, f"berkas/{rel}")
    mem.seek(0)
    return send_file(mem, as_attachment=True, mimetype="application/zip",
                     download_name=f"backup_arsip_{datetime.now():%Y%m%d_%H%M}.zip")


if __name__ == "__main__":
    import threading
    import webbrowser

    ensure_admin()
    try:
        siapkan_informasi()
    except pymysql.err.Error:
        pass

    # Buka browser otomatis hanya sekali (bukan saat auto-reload)
    if os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        def buka_browser():
            url = "http://127.0.0.1:5000"
            chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
            if os.path.exists(chrome):
                webbrowser.register("chrome", None, webbrowser.BackgroundBrowser(chrome))
                webbrowser.get("chrome").open(url)
            else:
                webbrowser.open(url)  # pakai browser bawaan sistem
        threading.Timer(1.5, buka_browser).start()

    app.run(host="0.0.0.0", port=5000, debug=True, use_reloader=False)