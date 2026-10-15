from flask import Flask, render_template, request, redirect, url_for, flash, session
import sqlite3
from pathlib import Path
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
import os
from authlib.integrations.flask_client import OAuth
from flask import abort


app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or os.urandom(32).hex() 

DB = Path(__file__).with_name("problempulse.db")
app.config["GOOGLE_CLIENT_ID"] = os.environ.get("GOOGLE_CLIENT_ID")
app.config["GOOGLE_CLIENT_SECRET"] = os.environ.get("GOOGLE_CLIENT_SECRET")


oauth = OAuth(app)

google = oauth.register(
    name="google",
        client_id=app.config["GOOGLE_CLIENT_ID"],
    client_secret=app.config["GOOGLE_CLIENT_SECRET"],
    server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
    client_kwargs={"scope": "openid email profile"},
)
print("OAuth Client ID:", repr(google.client_id))
print("OAuth Secret Loaded:", bool(google.client_secret))

print("Google Client ID:", repr(google.client_id))
print("Google Client Secret loaded:", bool(google.client_secret))

CATEGORIES = ["Water", "Electricity", "Cleanliness", "Network", "Equipment", "Classroom", "Transport", "Other"]
STATUSES = ["Reported", "In Progress", "Resolved"]
URGENCY_NAMES = {1: "Low", 2: "Medium", 3: "High"}


def db():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c


def init_db():
    c = db()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS users(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      username TEXT UNIQUE NOT NULL,
      password TEXT NOT NULL,
      role TEXT NOT NULL CHECK(role IN ('student','admin')),
      full_name TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS problems(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      title TEXT NOT NULL,
      description TEXT NOT NULL,
      category TEXT NOT NULL,
      location TEXT NOT NULL,
      urgency INTEGER NOT NULL DEFAULT 2,
      votes INTEGER NOT NULL DEFAULT 0,
      status TEXT NOT NULL DEFAULT 'Reported',
      reported_by TEXT NOT NULL DEFAULT 'student',
      created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS votes(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      problem_id INTEGER NOT NULL,
      voter_key TEXT NOT NULL,
      UNIQUE(problem_id, voter_key)
    );
    """)

    columns = [r[1] for r in c.execute("PRAGMA table_info(problems)").fetchall()]
    if "reported_by" not in columns:
        c.execute("ALTER TABLE problems ADD COLUMN reported_by TEXT NOT NULL DEFAULT 'student'")

    users = [
        ("student", generate_password_hash("student123"), "student", "Demo Student"),
        ("admin", generate_password_hash("admin123"), "admin", "Campus Administrator"),
    ]
    for user in users:
        c.execute("INSERT OR IGNORE INTO users(username,password,role,full_name) VALUES(?,?,?,?)", user)

    c.commit()
    c.close()


def score(p):
    return p["votes"] * 2 + p["urgency"] * 5


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in first.")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def role_required(role):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if "user_id" not in session:
                flash("Please log in first.")
                return redirect(url_for("login"))
            if session.get("role") != role:
                flash("You do not have permission to open this page.")
                return redirect(url_for("home" if role == "student" else "admin"))
            return view(*args, **kwargs)
        return wrapped
    return decorator


@app.context_processor
def common_context():
    return {"urgency_names": URGENCY_NAMES}

@app.before_request
def require_approved_google_account():
    public_endpoints = {"static",
    "google_login",
    "google_callback",
    "login",}

    if request.endpoint in public_endpoints:
        return

    if not session.get("google_authenticated") or not session.get("google_email"):
        return redirect(url_for("google_login"))

    allowed_emails = {
        e.strip().lower()
        for e in os.environ.get("ALLOWED_EMAILS", "").split(",")
        if e.strip()
    }

    if session["google_email"].lower() not in allowed_emails:
        session.clear()
        abort(403)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        selected_role = request.form.get("role", "student")
        c = db()
        user = c.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        c.close()
        if user and user["role"] == selected_role and check_password_hash(user["password"], password):
            google_email = session.get("google_email")
            session.clear()
            session["google_email"] = google_email
            session["google_authenticated"] = True
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = user["role"]
            session["full_name"] = user["full_name"]
            return redirect(url_for("admin" if user["role"] == "admin" else "home"))
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = user["role"]
            session["full_name"] = user["full_name"]
            return redirect(url_for("admin" if user["role"] == "admin" else "home"))
        flash("Invalid username, password, or selected role.")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.")
    return redirect(url_for("login"))


@app.route("/")
@role_required("student")
def home():
    c = db()
    total = c.execute("SELECT COUNT(*) n FROM problems").fetchone()["n"]
    active = c.execute("SELECT COUNT(*) n FROM problems WHERE status!='Resolved'").fetchone()["n"]
    resolved = c.execute("SELECT COUNT(*) n FROM problems WHERE status='Resolved'").fetchone()["n"]
    mine = c.execute("SELECT COUNT(*) n FROM problems WHERE reported_by=?", (session["username"],)).fetchone()["n"]
    top = c.execute("SELECT * FROM problems ORDER BY votes DESC, urgency DESC LIMIT 5").fetchall()
    c.close()
    return render_template("index.html", total=total, active=active, resolved=resolved, mine=mine, top=top, score=score)


@app.route("/problems")
@role_required("student")
def problems():
    cat = request.args.get("category", "")
    status = request.args.get("status", "")
    q = request.args.get("q", "")
    sql = "SELECT * FROM problems WHERE 1=1"
    args = []
    if cat:
        sql += " AND category=?"
        args.append(cat)
    if status:
        sql += " AND status=?"
        args.append(status)
    if q:
        sql += " AND (title LIKE ? OR description LIKE ? OR location LIKE ?)"
        x = f"%{q}%"
        args += [x, x, x]
    sql += " ORDER BY votes DESC, urgency DESC, id DESC"
    c = db()
    rows = c.execute(sql, args).fetchall()
    c.close()
    return render_template("problems.html", problems=rows, categories=CATEGORIES, statuses=STATUSES,
                           selected_category=cat, selected_status=status, q=q, score=score)


@app.route("/report", methods=["GET", "POST"])
@role_required("student")
def report():
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        desc = request.form.get("description", "").strip()
        cat = request.form.get("category", "")
        loc = request.form.get("location", "").strip()
        urgency = int(request.form.get("urgency", 2))
        if not title or not desc or not loc or cat not in CATEGORIES:
            flash("Please fill all required fields.")
            return redirect(url_for("report"))
        c = db()
        c.execute("""INSERT INTO problems(title,description,category,location,urgency,reported_by)
                     VALUES(?,?,?,?,?,?)""",
                  (title, desc, cat, loc, max(1, min(3, urgency)), session["username"]))
        c.commit()
        c.close()
        flash("Problem reported successfully.")
        return redirect(url_for("problems"))
    return render_template("report.html", categories=CATEGORIES)


@app.post("/vote/<int:problem_id>")
@role_required("student")
def vote(problem_id):
    key = session["username"]
    c = db()
    try:
        c.execute("INSERT INTO votes(problem_id,voter_key) VALUES(?,?)", (problem_id, key))
        c.execute("UPDATE problems SET votes=votes+1 WHERE id=?", (problem_id,))
        c.commit()
        flash("Your support was recorded.")
    except sqlite3.IntegrityError:
        flash("You have already supported this problem.")
    c.close()
    return redirect(request.referrer or url_for("problems"))


@app.route("/my-reports")
@role_required("student")
def my_reports():
    c = db()
    rows = c.execute("SELECT * FROM problems WHERE reported_by=? ORDER BY id DESC", (session["username"],)).fetchall()
    c.close()
    return render_template("my_reports.html", problems=rows, score=score)


@app.route("/admin")
@role_required("admin")
def admin():
    status = request.args.get("status", "")
    category = request.args.get("category", "")
    q = request.args.get("q", "")
    sql = "SELECT * FROM problems WHERE 1=1"
    args = []
    if status:
        sql += " AND status=?"
        args.append(status)
    if category:
        sql += " AND category=?"
        args.append(category)
    if q:
        sql += " AND (title LIKE ? OR description LIKE ? OR location LIKE ? OR reported_by LIKE ?)"
        x = f"%{q}%"
        args += [x, x, x, x]
    sql += " ORDER BY CASE status WHEN 'Reported' THEN 1 WHEN 'In Progress' THEN 2 ELSE 3 END, votes DESC, urgency DESC, id DESC"
    c = db()
    rows = c.execute(sql, args).fetchall()
    stats = {
        "total": c.execute("SELECT COUNT(*) n FROM problems").fetchone()["n"],
        "reported": c.execute("SELECT COUNT(*) n FROM problems WHERE status='Reported'").fetchone()["n"],
        "progress": c.execute("SELECT COUNT(*) n FROM problems WHERE status='In Progress'").fetchone()["n"],
        "resolved": c.execute("SELECT COUNT(*) n FROM problems WHERE status='Resolved'").fetchone()["n"],
        "high": c.execute("SELECT COUNT(*) n FROM problems WHERE urgency=3 AND status!='Resolved'").fetchone()["n"],
    }
    c.close()
    return render_template("admin.html", problems=rows, statuses=STATUSES, categories=CATEGORIES,
                           selected_status=status, selected_category=category, q=q, score=score, stats=stats)


@app.post("/admin/status/<int:problem_id>")
@role_required("admin")
def update_status(problem_id):
    s = request.form.get("status")
    if s in STATUSES:
        c = db()
        c.execute("UPDATE problems SET status=? WHERE id=?", (s, problem_id))
        c.commit()
        c.close()
        flash("Problem status updated.")
    return redirect(request.referrer or url_for("admin"))


@app.route("/seed")
@role_required("admin")
def seed():
    sample = [
        ("Water cooler not working", "Water cooler on second floor is not dispensing water.", "Water", "IT Block - 2nd Floor", 3, "student"),
        ("Projector issue", "Projector in classroom 204 frequently stops working.", "Equipment", "Room 204", 2, "student"),
        ("Wi-Fi connectivity problem", "Students cannot connect reliably in the computer lab.", "Network", "Computer Lab 3", 3, "student"),
        ("Overflowing dustbin", "The dustbin near the canteen is often full.", "Cleanliness", "Canteen Entrance", 2, "student"),
    ]
    c = db()
    for x in sample:
        c.execute("INSERT INTO problems(title,description,category,location,urgency,reported_by) VALUES(?,?,?,?,?,?)", x)
    c.commit()
    c.close()
    flash("Demo problems added.")
    return redirect(url_for("admin"))

from flask import request, redirect, url_for, session, flash
import os

@app.route("/google-login")
def google_login():
    print("CLIENT ID:", repr(google.client_id))

    redirect_uri = url_for("google_callback", _external=True)
    print("REDIRECT URI:", redirect_uri)

    return google.authorize_redirect(redirect_uri)
@app.route("/auth/callback")
def google_callback():
    token = google.authorize_access_token()
    userinfo = token.get("userinfo") or google.userinfo()

    email = userinfo.get("email", "").strip().lower()

    allowed_emails = {
        e.strip().lower()
        for e in os.environ.get("ALLOWED_EMAILS", "").split(",")
        if e.strip()
    }

    if not email or email not in allowed_emails:
        flash("This Google account is not authorized.")
        return redirect(url_for("login"))

    session["google_authenticated"] = True
    session["google_email"] = email

    return redirect(url_for("login"))

if __name__ == "__main__":
    init_db()
    app.run(debug=True)
