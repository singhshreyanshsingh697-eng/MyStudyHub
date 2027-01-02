import os
import sqlite3
import secrets
import getpass
from pathlib import Path
from functools import wraps

from flask import (
    Flask, render_template, request, redirect, url_for,
    flash, session, send_from_directory, abort
)
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DATA_DIR", BASE_DIR))
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "studyhub.db"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

app = Flask(__name__)
from datetime import timedelta

app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=30)
app.config["SESSION_COOKIE_PERMANENT"] = True
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-only-change-this-secret")
app.config["MAX_CONTENT_LENGTH"] = 25 * 1024 * 1024  # 25 MB per upload
ALLOWED_EXTENSIONS = {"pdf"}

SUBJECTS = {
    "chemistry": {"name": "Chemistry", "icon": "⚗", "description": "Chemical principles, reactions and practicals."},
    "botany": {"name": "Botany", "icon": "🌿", "description": "Plant diversity, structure and physiology."},
    "zoology": {"name": "Zoology", "icon": "🧬", "description": "Animal diversity, anatomy and physiology."},
}

def get_db():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db

def init_db():
    with get_db() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS admin (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS students (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS units (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subject TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT DEFAULT '',
            UNIQUE(subject, title)
        );
        CREATE TABLE IF NOT EXISTS chapters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            unit_id INTEGER NOT NULL REFERENCES units(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            description TEXT DEFAULT '',
            UNIQUE(unit_id, title)
        );
        CREATE TABLE IF NOT EXISTS notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chapter_id INTEGER NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            filename TEXT NOT NULL,
            original_name TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS advertisements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            message TEXT DEFAULT '',
            image_url TEXT DEFAULT '',
            link_url TEXT DEFAULT '',
            active INTEGER DEFAULT 1,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        """)

def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("admin_logged_in"):
            flash("Please log in as the administrator first.", "warning")
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapper

def allowed_pdf(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS

@app.context_processor
def inject_globals():
    advertisement = None

    if session.get("student_id"):
        with get_db() as db:
            advertisement = db.execute("""
                SELECT * FROM advertisements
                WHERE active = 1
                ORDER BY RANDOM()
                LIMIT 1
            """).fetchone()

    return {
        "subjects": SUBJECTS,
        "admin_logged_in": session.get("admin_logged_in", False),
        "advertisement": advertisement
    }
@app.route("/")
def home():
    with get_db() as db:
        stats = {}
        for slug, subject in SUBJECTS.items():
            unit_count = db.execute("SELECT COUNT(*) FROM units WHERE subject=?", (slug,)).fetchone()[0]
            note_count = db.execute("""
                SELECT COUNT(*) FROM notes n
                JOIN chapters c ON n.chapter_id=c.id
                JOIN units u ON c.unit_id=u.id
                WHERE u.subject=?
            """, (slug,)).fetchone()[0]
            stats[slug] = {"units": unit_count, "notes": note_count}
        recent = db.execute("""
            SELECT n.id, n.title, n.original_name, n.created_at,
                   c.title AS chapter_title, u.title AS unit_title, u.subject
            FROM notes n
            JOIN chapters c ON n.chapter_id=c.id
            JOIN units u ON c.unit_id=u.id
            ORDER BY n.id DESC LIMIT 6
        """).fetchall()
    return render_template("index.html", stats=stats, recent=recent)

@app.route("/subject/<slug>")
def subject_page(slug):
    if slug not in SUBJECTS:
        abort(404)
    with get_db() as db:
        units = db.execute("""
            SELECT u.*,
              (SELECT COUNT(*) FROM chapters c WHERE c.unit_id=u.id) AS chapter_count,
              (SELECT COUNT(*) FROM notes n JOIN chapters c ON n.chapter_id=c.id WHERE c.unit_id=u.id) AS note_count
            FROM units u WHERE u.subject=? ORDER BY u.id
        """, (slug,)).fetchall()
    return render_template("subject.html", slug=slug, subject=SUBJECTS[slug], units=units)

@app.route("/unit/<int:unit_id>")
def unit_page(unit_id):
    with get_db() as db:
        unit = db.execute("SELECT * FROM units WHERE id=?", (unit_id,)).fetchone()
        if not unit:
            abort(404)
        chapters = db.execute("""
            SELECT c.*,
              (SELECT COUNT(*) FROM notes n WHERE n.chapter_id=c.id) AS note_count
            FROM chapters c WHERE c.unit_id=? ORDER BY c.id
        """, (unit_id,)).fetchall()
    return render_template("unit.html", unit=unit, chapters=chapters,
                           subject=SUBJECTS[unit["subject"]])

@app.route("/chapter/<int:chapter_id>")
def chapter_page(chapter_id):
    with get_db() as db:
        chapter = db.execute("""
            SELECT c.*, u.title AS unit_title, u.subject
            FROM chapters c JOIN units u ON c.unit_id=u.id
            WHERE c.id=?
        """, (chapter_id,)).fetchone()
        if not chapter:
            abort(404)
        notes = db.execute("SELECT * FROM notes WHERE chapter_id=? ORDER BY id DESC",
                           (chapter_id,)).fetchall()
    return render_template("chapter.html", chapter=chapter, notes=notes,
                           subject=SUBJECTS[chapter["subject"]])

@app.route("/search")
def search():
    q = request.args.get("q", "").strip()
    results = []
    if q:
        pattern = f"%{q}%"
        with get_db() as db:
            results = db.execute("""
                SELECT n.*, c.title AS chapter_title, u.title AS unit_title, u.subject
                FROM notes n
                JOIN chapters c ON n.chapter_id=c.id
                JOIN units u ON c.unit_id=u.id
                WHERE n.title LIKE ? OR n.original_name LIKE ?
                   OR c.title LIKE ? OR u.title LIKE ?
                ORDER BY n.id DESC
            """, (pattern, pattern, pattern, pattern)).fetchall()
    return render_template("search.html", q=q, results=results)


@app.route("/note/<int:note_id>")
def open_note(note_id):
    # Require student login
    if not session.get("student_id"):
        flash("Please log in to view study notes.", "warning")
        return redirect(url_for("student_login", next=request.path))

    with get_db() as db:
        note = db.execute(
            "SELECT * FROM notes WHERE id=?", (note_id,)
        ).fetchone()

    if not note:
        abort(404)

    path = UPLOAD_DIR / note["filename"]
    if not path.is_file():
        abort(404)

    return send_from_directory(
        UPLOAD_DIR,
        note["filename"],
        as_attachment=False,
        download_name=note["original_name"],
        mimetype="application/pdf"
    )


@app.route("/download/<int:note_id>")
def download_note(note_id):
    # Require student login
    if not session.get("student_id"):
        flash("Please log in to download study notes.", "warning")
        return redirect(url_for("student_login", next=request.path))

    with get_db() as db:
        note = db.execute(
            "SELECT * FROM notes WHERE id=?", (note_id,)
        ).fetchone()

    if not note:
        abort(404)

    if not (UPLOAD_DIR / note["filename"]).is_file():
        abort(404)

    return send_from_directory(
        UPLOAD_DIR,
        note["filename"],
        as_attachment=True,
        download_name=note["original_name"],
        mimetype="application/pdf"
    )

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        with get_db() as db:
            admin = db.execute(
                "SELECT * FROM admin WHERE username=?", (username,)
            ).fetchone()

        if admin and check_password_hash(admin["password_hash"], password):
            session.clear()
            session.permanent = True
            session["admin_logged_in"] = True
            flash("Welcome back. You are logged in.", "success")
            return redirect(url_for("admin_dashboard"))

        flash("Incorrect username or password.", "error")

    return render_template("login.html")



@app.route("/register", methods=["GET", "POST"])
def register():

    # Already logged in? Go to dashboard.
    if session.get("student_id"):
        return redirect(url_for("student_dashboard"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        if not name or not email or not password:
            flash("Please complete all fields.", "error")

        elif len(password) < 8:
            flash("Password must be at least 8 characters.", "error")

        elif password != confirm:
            flash("Passwords do not match.", "error")

        else:
            try:
                with get_db() as db:
                    db.execute(
                        "INSERT INTO students(name, email, password_hash) VALUES(?,?,?)",
                        (name, email, generate_password_hash(password))
                    )

                flash("Registration successful. Please log in.", "success")
                return redirect(url_for("student_login"))

            except sqlite3.IntegrityError:
                flash("An account with that email already exists.", "error")

    return render_template("register.html")


@app.route("/student-login", methods=["GET", "POST"])
def student_login():

    # Already logged in? Go to dashboard.
    if session.get("student_id"):
        return redirect(url_for("student_dashboard"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        with get_db() as db:
            student = db.execute(
                "SELECT * FROM students WHERE email=?", (email,)
            ).fetchone()

        if student and check_password_hash(student["password_hash"], password):
            session.clear()
            session.permanent = True
            session["student_id"] = student["id"]
            session["student_name"] = student["name"]

            flash("Welcome to MyStudyHub.", "success")
            return redirect(url_for("student_dashboard"))

        flash("Incorrect email or password.", "error")

    return render_template("student_login.html")

@app.route("/student-dashboard")
def student_dashboard():

    if not session.get("student_id"):
        flash("Please log in to open your student dashboard.", "warning")
        return redirect(url_for("student_login"))

    with get_db() as db:
        recent_notes = db.execute("""
            SELECT
                n.id,
                n.title,
                n.original_name,
                n.created_at,
                c.title AS chapter_title,
                u.title AS unit_title,
                u.subject
            FROM notes n
            JOIN chapters c ON n.chapter_id = c.id
            JOIN units u ON c.unit_id = u.id
            ORDER BY n.id DESC
            LIMIT 6
        """).fetchall()

    return render_template(
        "student_dashboard.html",
        student_name=session.get("student_name", "Student"),
        recent_notes=recent_notes
    )

@app.route("/student-logout")
def student_logout():

    session.pop("student_id", None)
    session.pop("student_name", None)

    flash("You have been logged out.", "success")
    return redirect(url_for("home"))

@app.route("/logout")
def logout():

    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("home"))

@app.route("/admin")
@admin_required
def admin_dashboard():
    with get_db() as db:

        units = db.execute("""
            SELECT u.*,
            (SELECT COUNT(*) FROM chapters c
             WHERE c.unit_id = u.id) AS chapter_count
            FROM units u
            ORDER BY u.subject, u.id
        """).fetchall()

        chapters = db.execute("""
            SELECT c.*, u.title AS unit_title, u.subject
            FROM chapters c
            JOIN units u ON c.unit_id = u.id
            ORDER BY u.subject, u.id, c.id
        """).fetchall()

        notes = db.execute("""
            SELECT n.*,
                   c.title AS chapter_title,
                   u.title AS unit_title,
                   u.subject
            FROM notes n
            JOIN chapters c ON n.chapter_id = c.id
            JOIN units u ON c.unit_id = u.id
            ORDER BY n.id DESC
        """).fetchall()

        advertisements = db.execute("""
            SELECT * FROM advertisements
            ORDER BY id DESC
        """).fetchall()

    return render_template(
        "admin.html",
        units=units,
        chapters=chapters,
        notes=notes,
        advertisements=advertisements
    )

@app.route("/admin/unit/add", methods=["POST"])
@admin_required
def add_unit():
    subject = request.form.get("subject", "")
    title = request.form.get("title", "").strip()
    description = request.form.get("description", "").strip()
    if subject not in SUBJECTS or not title:
        flash("Choose a subject and enter a unit title.", "error")
    else:
        try:
            with get_db() as db:
                db.execute("INSERT INTO units(subject,title,description) VALUES(?,?,?)",
                           (subject, title, description))
            flash("Unit added.", "success")
        except sqlite3.IntegrityError:
            flash("That unit already exists in this subject.", "error")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/chapter/add", methods=["POST"])
@admin_required
def add_chapter():
    unit_id = request.form.get("unit_id", type=int)
    title = request.form.get("title", "").strip()
    description = request.form.get("description", "").strip()
    if not unit_id or not title:
        flash("Choose a unit and enter a chapter title.", "error")
    else:
        with get_db() as db:
            unit = db.execute("SELECT id FROM units WHERE id=?", (unit_id,)).fetchone()
            if not unit:
                flash("Selected unit was not found.", "error")
            else:
                try:
                    db.execute("INSERT INTO chapters(unit_id,title,description) VALUES(?,?,?)",
                               (unit_id, title, description))
                    flash("Chapter added.", "success")
                except sqlite3.IntegrityError:
                    flash("That chapter already exists in this unit.", "error")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/note/add", methods=["POST"])
@admin_required
def add_note():
    chapter_id = request.form.get("chapter_id", type=int)
    title = request.form.get("title", "").strip()
    file = request.files.get("note_file")
    if not chapter_id or not title or not file or not file.filename:
        flash("Enter a note title, choose a chapter and select a PDF.", "error")
        return redirect(url_for("admin_dashboard"))
    if not allowed_pdf(file.filename):
        flash("Only PDF files are accepted.", "error")
        return redirect(url_for("admin_dashboard"))
    with get_db() as db:
        chapter = db.execute("SELECT id FROM chapters WHERE id=?", (chapter_id,)).fetchone()
        if not chapter:
            flash("Selected chapter was not found.", "error")
            return redirect(url_for("admin_dashboard"))
        original = secure_filename(file.filename)
        stored = f"{secrets.token_hex(16)}.pdf"
        file.save(UPLOAD_DIR / stored)
        db.execute("INSERT INTO notes(chapter_id,title,filename,original_name) VALUES(?,?,?,?)",
                   (chapter_id, title, stored, original))
    flash("PDF note uploaded successfully.", "success")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/note/<int:note_id>/delete", methods=["POST"])
@admin_required
def delete_note(note_id):

    with get_db() as db:
        note = db.execute(
            "SELECT * FROM notes WHERE id=?", (note_id,)
        ).fetchone()

        if not note:
            flash("Note not found.", "error")
            return redirect(url_for("admin_dashboard"))

        try:
            (UPLOAD_DIR / note["filename"]).unlink(missing_ok=True)
        except OSError:
            flash("Could not delete the uploaded file.", "error")
            return redirect(url_for("admin_dashboard"))

        db.execute(
            "DELETE FROM notes WHERE id=?", (note_id,)
        )

    flash("PDF note deleted successfully.", "success")
    return redirect(url_for("admin_dashboard"))

@app.errorhandler(413)
def too_large(_error):
    flash("That file is too large. The maximum upload size is 25 MB.", "error")
    return redirect(request.referrer or url_for("home"))

@app.route("/admin/advertisement/add", methods=["POST"])
@admin_required
def add_advertisement():

    title = request.form.get("title", "").strip()
    message = request.form.get("message", "").strip()
    image_url = request.form.get("image_url", "").strip()
    link_url = request.form.get("link_url", "").strip()

    if not title:
        flash("Advertisement title is required.", "error")
        return redirect(url_for("admin_dashboard"))

    with get_db() as db:
        db.execute("""
            INSERT INTO advertisements
            (title, message, image_url, link_url, active)
            VALUES (?, ?, ?, ?, 1)
        """, (title, message, image_url, link_url))

    flash("Advertisement added successfully.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/advertisement/<int:ad_id>/toggle", methods=["POST"])
@admin_required
def toggle_advertisement(ad_id):

    with get_db() as db:
        ad = db.execute(
            "SELECT * FROM advertisements WHERE id=?", (ad_id,)
        ).fetchone()

        if not ad:
            flash("Advertisement not found.", "error")
        else:
            db.execute(
                "UPDATE advertisements SET active=? WHERE id=?",
                (0 if ad["active"] else 1, ad_id)
            )
            flash("Advertisement status updated.", "success")

    return redirect(url_for("admin_dashboard"))


@app.route("/admin/advertisement/<int:ad_id>/edit", methods=["POST"])
@admin_required
def edit_advertisement(ad_id):

    title = request.form.get("title", "").strip()
    message = request.form.get("message", "").strip()
    image_url = request.form.get("image_url", "").strip()
    link_url = request.form.get("link_url", "").strip()

    if not title:
        flash("Advertisement title is required.", "error")
        return redirect(url_for("admin_dashboard"))

    with get_db() as db:
        db.execute("""
            UPDATE advertisements
            SET title=?, message=?, image_url=?, link_url=?
            WHERE id=?
        """, (title, message, image_url, link_url, ad_id))

    flash("Advertisement updated.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/advertisement/<int:ad_id>/delete", methods=["POST"])
@admin_required
def delete_advertisement(ad_id):

    with get_db() as db:
        db.execute(
            "DELETE FROM advertisements WHERE id=?", (ad_id,)
        )

    flash("Advertisement deleted.", "success")
    return redirect(url_for("admin_dashboard"))

@app.cli.command("create-admin")
def create_admin():
    """Create or replace the single administrator account."""
    username = input("Admin username: ").strip()
    password = getpass.getpass("Admin password (minimum 12 characters): ")
    if not username or len(password) < 12:
        print("Username is required and password must be at least 12 characters.")
        return
    init_db()
    with get_db() as db:
        db.execute("""
            INSERT INTO admin(id, username, password_hash) VALUES(1, ?, ?)
            ON CONFLICT(id) DO UPDATE SET username=excluded.username,
            password_hash=excluded.password_hash
        """, (username, generate_password_hash(password)))
    print("Administrator account created/updated.")

init_db()

def ensure_admin():
    username = os.environ.get("ADMIN_USERNAME", "").strip()
    password = os.environ.get("ADMIN_PASSWORD", "")

    if not username or len(password) < 12:
        print("Admin environment variables are missing or invalid.")
        return

    with get_db() as db:
        db.execute("""
            INSERT INTO admin (id, username, password_hash)
            VALUES (1, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                username = excluded.username,
                password_hash = excluded.password_hash
        """, (username, generate_password_hash(password)))

    print("Admin credentials synchronized successfully.")

ensure_admin()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")

    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
