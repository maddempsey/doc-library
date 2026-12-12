"""Document Library — a small self-hosted PDF and Markdown document management system."""
import hashlib
import hmac
import io
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import threading
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import (Flask, g, jsonify, redirect, render_template, request,
                   send_file, session, url_for, abort)

# --------------------------------------------------------------------------- config
DATA_DIR = os.path.realpath(os.environ.get("DATA_DIR", "/data/documents"))
FILES_DIR = os.path.join(DATA_DIR, "files")
THUMBS_DIR = os.path.join(DATA_DIR, "thumbs")
DB_PATH = os.path.join(DATA_DIR, "library.db")
MAX_MB = int(os.environ.get("MAX_UPLOAD_MB", "200"))
APP_USER = os.environ.get("APP_USERNAME", "").strip()
APP_PASS = os.environ.get("APP_PASSWORD", "")
AUTH_ON = bool(APP_USER and APP_PASS)
TRASH_DAYS = int(os.environ.get("TRASH_RETENTION_DAYS", "30"))  # 0 = keep forever
# Set to "true" when the site is served over HTTPS (e.g. behind a reverse proxy).
COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "false").strip().lower() in ("1", "true", "yes")
# Behind a reverse proxy, set to the number of proxies so the real client IP is used for login limits.
TRUSTED_PROXIES = int(os.environ.get("TRUSTED_PROXIES", "0"))

for d in (DATA_DIR, FILES_DIR, THUMBS_DIR):
    os.makedirs(d, exist_ok=True)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("doclib")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_MB * 1024 * 1024
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=30)
app.config["SESSION_COOKIE_SECURE"] = COOKIE_SECURE
if TRUSTED_PROXIES > 0:
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=TRUSTED_PROXIES, x_proto=TRUSTED_PROXIES, x_host=TRUSTED_PROXIES)


def _secret_key():
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    path = os.path.join(DATA_DIR, ".secret_key")
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(secrets.token_hex(32))
    with open(path) as f:
        return f.read().strip()


app.secret_key = _secret_key()

# --------------------------------------------------------------------------- database
SCHEMA = """
CREATE TABLE IF NOT EXISTS folders(
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS documents(
    id INTEGER PRIMARY KEY,
    uid TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    original_name TEXT,
    folder_id INTEGER REFERENCES folders(id) ON DELETE SET NULL,
    notes TEXT NOT NULL DEFAULT '',
    size INTEGER NOT NULL DEFAULT 0,
    pages INTEGER,
    sha256 TEXT,
    created TEXT NOT NULL,
    modified TEXT NOT NULL,
    deleted TEXT,
    processed INTEGER NOT NULL DEFAULT 0,   -- 0 pending, 1 done, -1 failed
    content TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'pdf');      -- pdf | md
CREATE INDEX IF NOT EXISTS ix_docs_folder ON documents(folder_id);
CREATE INDEX IF NOT EXISTS ix_docs_sha ON documents(sha256);
CREATE TABLE IF NOT EXISTS tags(
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE);
CREATE TABLE IF NOT EXISTS doc_tags(
    doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY(doc_id, tag_id));
CREATE VIRTUAL TABLE IF NOT EXISTS doc_fts USING fts5(
    title, notes, tags, content, tokenize='unicode61 remove_diacritics 2');
"""

_db_lock = threading.Lock()


def connect():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def db():
    if "db" not in g:
        g.db = connect()
    return g.db


@app.teardown_appcontext
def _close_db(_exc):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def utcnow():
    """Current time in UTC, without a zone marker (the page marks it as UTC when showing it)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def now():
    return utcnow().isoformat(timespec="seconds")


def reindex(conn, doc_id):
    row = conn.execute("SELECT title, notes, content, deleted FROM documents WHERE id=?", (doc_id,)).fetchone()
    conn.execute("DELETE FROM doc_fts WHERE rowid=?", (doc_id,))
    if row is None:
        return
    tags = " ".join(r[0] for r in conn.execute(
        "SELECT t.name FROM tags t JOIN doc_tags dt ON dt.tag_id=t.id WHERE dt.doc_id=?", (doc_id,)))
    conn.execute("INSERT INTO doc_fts(rowid, title, notes, tags, content) VALUES(?,?,?,?,?)",
                 (doc_id, row["title"], row["notes"], tags, row["content"]))


# --------------------------------------------------------------------------- helpers
_BAD = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*]')


def clean(s, maxlen=200):
    s = _BAD.sub("", str(s or ""))
    s = re.sub(r"\s+", " ", s).strip().strip(".").strip()
    return s[:maxlen]


def fail(msg, code=400):
    resp = jsonify(error=msg)
    resp.status_code = code
    abort(resp)


KINDS = {"pdf": ".pdf", "md": ".md"}
MD_EXTS = (".md", ".markdown", ".mdown", ".mkd")


def file_path(uid, kind="pdf"):
    return os.path.join(FILES_DIR, f"{uid}{KINDS.get(kind, '.pdf')}")


def row_path(row):
    return file_path(row["uid"], row["kind"])


def thumb_path(uid):
    return os.path.join(THUMBS_DIR, f"{uid}.png")


def get_doc(doc_id, include_deleted=True):
    row = db().execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
    if row is None or (not include_deleted and row["deleted"]):
        fail("Document not found", 404)
    return row


def folder_or_none(folder_id):
    if folder_id in (None, "", "unfiled", 0, "0"):
        return None
    try:
        fid = int(folder_id)
    except (TypeError, ValueError):
        fail("Invalid folder")
    if not db().execute("SELECT 1 FROM folders WHERE id=?", (fid,)).fetchone():
        fail("Folder not found", 404)
    return fid


def tag_id_for(conn, name):
    name = clean(name, 40)
    if not name:
        return None
    row = conn.execute("SELECT id FROM tags WHERE name=?", (name,)).fetchone()
    if row:
        return row["id"]
    return conn.execute("INSERT INTO tags(name) VALUES(?)", (name,)).lastrowid


def prune_tags(conn):
    conn.execute("DELETE FROM tags WHERE id NOT IN (SELECT DISTINCT tag_id FROM doc_tags)")


def download_name(row):
    title = row["title"] or "document"
    ext = KINDS.get(row["kind"], ".pdf")
    return title if title.lower().endswith(ext) else f"{title}{ext}"


def doc_dict(row, tags=None, folder_names=None, snippet=None):
    d = {k: row[k] for k in ("id", "title", "original_name", "folder_id", "size", "pages",
                              "created", "modified", "deleted", "processed", "kind")}
    if row["kind"] == "md":
        d["preview"] = (row["content"] or "")[:320]
    d["tags"] = tags or []
    if folder_names is not None:
        d["folder"] = folder_names.get(row["folder_id"])
    if snippet:
        d["snippet"] = snippet
    return d


def tags_for(conn, ids):
    out = {i: [] for i in ids}
    if not ids:
        return out
    q = ",".join("?" * len(ids))
    for r in conn.execute(f"""SELECT dt.doc_id, t.id, t.name FROM doc_tags dt JOIN tags t ON t.id=dt.tag_id
                              WHERE dt.doc_id IN ({q}) ORDER BY t.name COLLATE NOCASE""", ids):
        out[r["doc_id"]].append({"id": r["id"], "name": r["name"]})
    return out


def fts_query(text):
    terms = re.findall(r"\w+", text, flags=re.UNICODE)
    return " ".join(f'"{t}"*' for t in terms[:12])


# --------------------------------------------------------------------------- processing
# PDFium is not thread-safe: process one document at a time.
executor = ThreadPoolExecutor(max_workers=1)
_pdfium_lock = threading.Lock()


def read_markdown(path):
    with open(path, "rb") as f:
        return f.read().decode("utf-8-sig", errors="replace")


def markdown_plain_text(src):
    """Markdown source -> plain text for searching and card previews."""
    t = re.sub(r"(?is)<(script|style)\b.*?</\1\s*>", " ", src)  # never preview script/style text
    t = re.sub(r"```.*?\n", "", t)                         # code fence markers
    t = re.sub(r"<[^>]+>", " ", t)                          # inline HTML tags
    t = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", t)        # images -> alt text
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)         # links -> link text
    t = re.sub(r"(?m)^\s{0,3}(#{1,6}|>+|[-*+]\s+\[[ xX]\]|[-*+]|\d+[.)])\s+", "", t)
    t = re.sub(r"(?m)^\s*(\|?\s*:?-{3,}:?\s*)+\|?\s*$", " ", t)  # table separator rows
    t = re.sub(r"[*_`|~]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def process_markdown(conn, doc_id, uid):
    try:
        text, status = markdown_plain_text(read_markdown(file_path(uid, "md")))[:3_000_000], 1
    except Exception as e:
        log.warning("processing failed for doc %s: %s", doc_id, e)
        text, status = "", -1
    with _db_lock:
        conn.execute("UPDATE documents SET pages=NULL, content=?, processed=? WHERE id=?", (text, status, doc_id))
        reindex(conn, doc_id)
        conn.commit()


def process_document(doc_id):
    """Extract page count, text and a first-page thumbnail."""
    conn = connect()
    try:
        row = conn.execute("SELECT uid, kind FROM documents WHERE id=?", (doc_id,)).fetchone()
        if row is None:
            return
        uid = row["uid"]
        if row["kind"] == "md":
            process_markdown(conn, doc_id, uid)
            return
        pages, text, status = None, "", 1
        try:
            import pypdfium2 as pdfium
            with _pdfium_lock:
                pdf = pdfium.PdfDocument(file_path(uid))
                try:
                    pages = len(pdf)
                    chunks, total = [], 0
                    for i in range(min(pages, 2000)):
                        page = pdf[i]
                        try:
                            if i == 0:
                                bitmap = page.render(scale=max(0.3, min(3.0, 480 / max(page.get_width(), 1))))
                                bitmap.to_pil().convert("RGB").save(thumb_path(uid), "PNG", optimize=True)
                                bitmap.close()
                            if total <= 3_000_000:
                                tp = page.get_textpage()
                                t = tp.get_text_range()
                                tp.close()
                                chunks.append(t)
                                total += len(t)
                        finally:
                            page.close()
                        if total > 3_000_000:
                            break
                    text = re.sub(r"\s+", " ", " ".join(chunks)).strip()
                finally:
                    pdf.close()
        except Exception as e:  # encrypted / damaged PDFs still stay viewable
            log.warning("processing failed for doc %s: %s", doc_id, e)
            status = -1
        with _db_lock:
            conn.execute("UPDATE documents SET pages=?, content=?, processed=? WHERE id=?",
                         (pages, text, status, doc_id))
            reindex(conn, doc_id)
            conn.commit()
    finally:
        conn.close()


def import_file(conn, src_path, title, folder_id=None, original_name=None, move=False, kind="pdf"):
    """Store a PDF or Markdown file in the library. Returns (doc_id, duplicate_of)."""
    h = hashlib.sha256()
    with open(src_path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    digest = h.hexdigest()
    dup = conn.execute("SELECT id, title FROM documents WHERE sha256=? AND deleted IS NULL", (digest,)).fetchone()
    if dup:
        return None, dup
    uid = uuid.uuid4().hex
    dest = file_path(uid, kind)
    (shutil.move if move else shutil.copyfile)(src_path, dest)
    ts = now()
    doc_id = conn.execute(
        """INSERT INTO documents(uid,title,original_name,folder_id,size,sha256,created,modified,kind)
           VALUES(?,?,?,?,?,?,?,?,?)""",
        (uid, title, original_name, folder_id, os.path.getsize(dest), digest, ts, ts, kind)).lastrowid
    reindex(conn, doc_id)
    return doc_id, None


def startup():
    conn = connect()
    conn.executescript(SCHEMA)
    # Libraries created before Markdown support have no "kind" column yet.
    if "kind" not in [r["name"] for r in conn.execute("PRAGMA table_info(documents)")]:
        conn.execute("ALTER TABLE documents ADD COLUMN kind TEXT NOT NULL DEFAULT 'pdf'")
    # Import PDFs left in the data folder by the earlier version of this app
    # (they lived directly in /data/documents, or in one level of sub-folders).
    for entry in sorted(os.listdir(DATA_DIR)):
        p = os.path.join(DATA_DIR, entry)
        if entry.lower().endswith(".pdf") and os.path.isfile(p):
            doc_id, _ = import_file(conn, p, clean(entry[:-4]) or "document", None, entry, move=True)
            if doc_id is None:
                os.makedirs(os.path.join(DATA_DIR, "_duplicates"), exist_ok=True)
                shutil.move(p, os.path.join(DATA_DIR, "_duplicates", entry))
        elif os.path.isdir(p) and entry not in ("files", "thumbs", "_duplicates") and not entry.startswith("."):
            pdfs = [n for n in os.listdir(p) if n.lower().endswith(".pdf")]
            if not pdfs:
                continue
            name = clean(entry, 64) or "Imported"
            row = conn.execute("SELECT id FROM folders WHERE name=?", (name,)).fetchone()
            fid = row["id"] if row else conn.execute(
                "INSERT INTO folders(name, created) VALUES(?,?)", (name, now())).lastrowid
            for n in pdfs:
                import_file(conn, os.path.join(p, n), clean(n[:-4]) or "document", fid, n, move=True)
    # Empty trash older than the retention period
    if TRASH_DAYS > 0:
        cutoff = (utcnow() - timedelta(days=TRASH_DAYS)).isoformat(timespec="seconds")
        old = [r["id"] for r in conn.execute("SELECT id FROM documents WHERE deleted IS NOT NULL AND deleted < ?", (cutoff,))]
        purge(conn, old)
    conn.commit()
    pending = [r["id"] for r in conn.execute("SELECT id FROM documents WHERE processed=0")]
    conn.close()
    for doc_id in pending:
        executor.submit(process_document, doc_id)
    log.info("Document Library ready: %s (login %s)", DATA_DIR, "on" if AUTH_ON else "off")
    if not AUTH_ON:
        log.warning("No login is set (APP_USERNAME / APP_PASSWORD). Anyone who can reach this site can "
                    "view and delete documents. Only run it this way on a trusted private network.")


def purge(conn, ids):
    for doc_id in ids:
        row = conn.execute("SELECT uid, kind FROM documents WHERE id=?", (doc_id,)).fetchone()
        if not row:
            continue
        for p in (row_path(row), thumb_path(row["uid"])):
            try:
                os.remove(p)
            except FileNotFoundError:
                pass
        conn.execute("DELETE FROM documents WHERE id=?", (doc_id,))
        conn.execute("DELETE FROM doc_fts WHERE rowid=?", (doc_id,))
    prune_tags(conn)


# --------------------------------------------------------------------------- request safety
@app.before_request
def block_cross_site_writes():
    """Refuse changes (upload, delete, rename, login...) that another website tries to make in this browser."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return None
    site = request.headers.get("Sec-Fetch-Site")
    if site is not None:
        if site in ("same-origin", "none"):
            return None
    else:
        origin = request.headers.get("Origin")
        if not origin or origin == request.host_url.rstrip("/"):
            return None
    if request.path.startswith("/api/"):
        return jsonify(error="Cross-site request blocked"), 403
    return "Cross-site request blocked", 403


@app.after_request
def security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    return resp


_fail_lock = threading.Lock()
_failures = {}          # ip -> list of failed-login timestamps
FAIL_WINDOW = 15 * 60   # seconds
FAIL_LIMIT = 10         # failed attempts allowed per window, per IP


def _recent_failures(ip, t):
    hits = [x for x in _failures.get(ip, []) if t - x < FAIL_WINDOW]
    if hits:
        _failures[ip] = hits
    else:
        _failures.pop(ip, None)
    return hits


# --------------------------------------------------------------------------- auth
OPEN_ENDPOINTS = {"login", "healthz", "static"}


@app.before_request
def require_login():
    if not AUTH_ON or request.endpoint in OPEN_ENDPOINTS or session.get("user"):
        return None
    if request.path.startswith("/api/"):
        return jsonify(error="Not signed in"), 401
    return redirect(url_for("login", next=request.full_path if request.query_string else request.path))


@app.route("/login", methods=["GET", "POST"])
def login():
    if not AUTH_ON:
        return redirect("/")
    error = None
    if request.method == "POST":
        import time
        ip, t = request.remote_addr or "?", time.time()
        with _fail_lock:
            blocked = len(_recent_failures(ip, t)) >= FAIL_LIMIT
        if blocked:
            log.warning("login blocked for %s: too many failed attempts", ip)
            return render_template("login.html", error="Too many failed attempts. Try again in 15 minutes."), 429
        u = request.form.get("username", "")
        p = request.form.get("password", "")
        if hmac.compare_digest(u.encode(), APP_USER.encode()) and hmac.compare_digest(p.encode(), APP_PASS.encode()):
            with _fail_lock:
                _failures.pop(ip, None)
            session.clear()
            session["user"] = u
            session.permanent = bool(request.form.get("remember"))
            nxt = request.args.get("next", "/")
            safe = nxt.startswith("/") and not nxt.startswith("//") and "\\" not in nxt and not any(ord(c) < 32 for c in nxt)
            return redirect(nxt if safe else "/")
        with _fail_lock:
            _failures.setdefault(ip, []).append(t)
            if len(_failures) > 10000:   # keep memory bounded
                for k in list(_failures)[:5000]:
                    _failures.pop(k, None)
        log.warning("failed login for user %r from %s", u[:40], ip)
        error = "Incorrect username or password"
    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login") if AUTH_ON else "/")


@app.route("/healthz")
def healthz():
    return "ok"


# --------------------------------------------------------------------------- pages
@app.route("/")
def index():
    return render_template("index.html", max_mb=MAX_MB, auth_on=AUTH_ON, user=session.get("user"))


# --------------------------------------------------------------------------- library state
@app.get("/api/state")
def state():
    conn = db()
    folders = [dict(r) for r in conn.execute(
        """SELECT f.id, f.name, COUNT(d.id) AS count FROM folders f
           LEFT JOIN documents d ON d.folder_id=f.id AND d.deleted IS NULL
           GROUP BY f.id ORDER BY f.name COLLATE NOCASE""")]
    tags = [dict(r) for r in conn.execute(
        """SELECT t.id, t.name, COUNT(d.id) AS count FROM tags t
           JOIN doc_tags dt ON dt.tag_id=t.id JOIN documents d ON d.id=dt.doc_id AND d.deleted IS NULL
           GROUP BY t.id ORDER BY t.name COLLATE NOCASE""")]
    c = conn.execute(
        """SELECT SUM(deleted IS NULL) AS all_count,
                  SUM(deleted IS NULL AND folder_id IS NULL) AS unfiled,
                  SUM(deleted IS NOT NULL) AS trash,
                  SUM(CASE WHEN deleted IS NULL THEN size ELSE 0 END) AS bytes,
                  SUM(deleted IS NULL AND processed=0) AS pending
           FROM documents""").fetchone()
    return jsonify(folders=folders, tags=tags,
                   counts={k: c[k] or 0 for k in ("all_count", "unfiled", "trash", "bytes", "pending")},
                   trash_days=TRASH_DAYS)


# --------------------------------------------------------------------------- documents
SORTS = {"added": "d.created", "modified": "d.modified", "name": "d.title COLLATE NOCASE",
         "size": "d.size", "pages": "d.pages"}


@app.get("/api/documents")
def list_documents():
    conn = db()
    view = request.args.get("view", "all")      # all | unfiled | trash | folder | tag
    ref = request.args.get("id")
    q = request.args.get("q", "").strip()
    sort = SORTS.get(request.args.get("sort", "added"), "d.created")
    order = "ASC" if request.args.get("order") == "asc" else "DESC"

    where, params = [], []
    if view == "trash":
        where.append("d.deleted IS NOT NULL")
    else:
        where.append("d.deleted IS NULL")
        if view == "unfiled":
            where.append("d.folder_id IS NULL")
        elif view == "folder":
            where.append("d.folder_id=?")
            params.append(int(ref or 0))
        elif view == "tag":
            where.append("d.id IN (SELECT doc_id FROM doc_tags WHERE tag_id=?)")
            params.append(int(ref or 0))

    snippets = {}
    if q:
        match = fts_query(q)
        if not match:
            return jsonify([])
        rows = conn.execute(
            "SELECT rowid, snippet(doc_fts, 3, char(2), char(3), '…', 14) AS snip FROM doc_fts WHERE doc_fts MATCH ? LIMIT 2000",
            (match,)).fetchall()
        if not rows:
            return jsonify([])
        snippets = {r["rowid"]: r["snip"] for r in rows}
        where.append(f"d.id IN ({','.join('?' * len(snippets))})")
        params.extend(snippets.keys())

    order_by = f"{sort} {order}"
    if view == "trash" and request.args.get("sort", "added") == "added":
        order_by = f"d.deleted {order}"
    rows = conn.execute(f"SELECT d.* FROM documents d WHERE {' AND '.join(where)} ORDER BY {order_by}, d.id DESC",
                        params).fetchall()
    ids = [r["id"] for r in rows]
    tmap = tags_for(conn, ids)
    fnames = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM folders")}
    out = []
    for r in rows:
        snip = snippets.get(r["id"])
        out.append(doc_dict(r, tmap[r["id"]], fnames, snip if snip and "\x02" in snip else None))
    return jsonify(out)


@app.get("/api/documents/<int:doc_id>")
def document_detail(doc_id):
    conn = db()
    row = get_doc(doc_id)
    fnames = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM folders")}
    d = doc_dict(row, tags_for(conn, [doc_id])[doc_id], fnames)
    d["notes"] = row["notes"]
    d["has_text"] = bool(row["content"])
    return jsonify(d)


@app.patch("/api/documents/<int:doc_id>")
def update_document(doc_id):
    conn = db()
    get_doc(doc_id)
    body = request.get_json(silent=True) or {}
    sets, params = [], []
    if "title" in body:
        title = clean(body["title"])
        if not title:
            fail("Title can't be empty")
        sets.append("title=?"); params.append(title)
    if "notes" in body:
        sets.append("notes=?"); params.append(str(body["notes"] or "")[:20000])
    if "folder_id" in body:
        sets.append("folder_id=?"); params.append(folder_or_none(body["folder_id"]))
    with _db_lock:
        if sets:
            sets.append("modified=?"); params.append(now())
            conn.execute(f"UPDATE documents SET {', '.join(sets)} WHERE id=?", (*params, doc_id))
        if "tags" in body:
            conn.execute("DELETE FROM doc_tags WHERE doc_id=?", (doc_id,))
            for name in body["tags"] or []:
                tid = tag_id_for(conn, name)
                if tid:
                    conn.execute("INSERT OR IGNORE INTO doc_tags VALUES(?,?)", (doc_id, tid))
            prune_tags(conn)
        reindex(conn, doc_id)
        conn.commit()
    return document_detail(doc_id)


@app.post("/api/upload")
def upload():
    conn = db()
    folder_id = folder_or_none(request.form.get("folder_id"))
    saved, rejected, duplicates = [], [], []
    tmp_dir = os.path.join(DATA_DIR, ".incoming")
    os.makedirs(tmp_dir, exist_ok=True)
    for f in request.files.getlist("files"):
        original = os.path.basename((f.filename or "").replace("\\", "/"))
        head = f.stream.read(1024)
        f.stream.seek(0)
        lower = original.lower()
        if lower.endswith(".pdf") and b"%PDF-" in head:
            kind = "pdf"
        elif lower.endswith(MD_EXTS) and b"\x00" not in head:
            kind = "md"
        else:
            rejected.append(original)
            continue
        tmp = os.path.join(tmp_dir, uuid.uuid4().hex)
        f.save(tmp)
        try:
            if kind == "md":
                try:
                    with open(tmp, "rb") as fh:
                        fh.read().decode("utf-8-sig")
                except UnicodeDecodeError:
                    rejected.append(original)
                    continue
            title = clean(os.path.splitext(original)[0]) or "document"
            with _db_lock:
                doc_id, dup = import_file(conn, tmp, title, folder_id, original, move=True, kind=kind)
                conn.commit()
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
        if dup:
            duplicates.append({"name": original, "existing": dup["title"], "id": dup["id"]})
        else:
            saved.append(doc_id)
            executor.submit(process_document, doc_id)
    return jsonify(saved=saved, rejected=rejected, duplicates=duplicates)


@app.post("/api/bulk")
def bulk():
    conn = db()
    body = request.get_json(silent=True) or {}
    action = body.get("action")
    ids = [int(i) for i in body.get("ids", [])][:5000]
    if not ids:
        fail("Nothing selected")
    q = ",".join("?" * len(ids))
    ts = now()
    with _db_lock:
        if action == "move":
            fid = folder_or_none(body.get("folder_id"))
            conn.execute(f"UPDATE documents SET folder_id=?, modified=? WHERE id IN ({q})", (fid, ts, *ids))
        elif action in ("tag", "untag"):
            if action == "tag":
                tid = tag_id_for(conn, body.get("tag"))
                if not tid:
                    fail("Enter a tag name")
                conn.executemany("INSERT OR IGNORE INTO doc_tags VALUES(?,?)", [(i, tid) for i in ids])
            else:
                conn.execute(f"DELETE FROM doc_tags WHERE tag_id=? AND doc_id IN ({q})", (int(body.get("tag_id", 0)), *ids))
                prune_tags(conn)
            for i in ids:
                reindex(conn, i)
        elif action == "trash":
            conn.execute(f"UPDATE documents SET deleted=? WHERE deleted IS NULL AND id IN ({q})", (ts, *ids))
        elif action == "restore":
            conn.execute(f"UPDATE documents SET deleted=NULL WHERE id IN ({q})", ids)
        elif action == "purge":
            purge(conn, [r["id"] for r in conn.execute(f"SELECT id FROM documents WHERE deleted IS NOT NULL AND id IN ({q})", ids)])
        else:
            fail("Unknown action")
        conn.commit()
    return jsonify(ok=True, count=len(ids))


@app.post("/api/trash/empty")
def empty_trash():
    conn = db()
    with _db_lock:
        ids = [r["id"] for r in conn.execute("SELECT id FROM documents WHERE deleted IS NOT NULL")]
        purge(conn, ids)
        conn.commit()
    return jsonify(ok=True, count=len(ids))


# --------------------------------------------------------------------------- folders & tags
@app.post("/api/folders")
def create_folder():
    conn = db()
    name = clean((request.get_json(silent=True) or {}).get("name"), 64)
    if not name:
        fail("Enter a folder name")
    if conn.execute("SELECT 1 FROM folders WHERE name=?", (name,)).fetchone():
        fail("A folder with that name already exists")
    with _db_lock:
        fid = conn.execute("INSERT INTO folders(name, created) VALUES(?,?)", (name, now())).lastrowid
        conn.commit()
    return jsonify(id=fid, name=name)


@app.patch("/api/folders/<int:fid>")
def rename_folder(fid):
    conn = db()
    folder_or_none(fid)
    name = clean((request.get_json(silent=True) or {}).get("name"), 64)
    if not name:
        fail("Enter a folder name")
    if conn.execute("SELECT 1 FROM folders WHERE name=? AND id<>?", (name, fid)).fetchone():
        fail("A folder with that name already exists")
    with _db_lock:
        conn.execute("UPDATE folders SET name=? WHERE id=?", (name, fid))
        conn.commit()
    return jsonify(id=fid, name=name)


@app.delete("/api/folders/<int:fid>")
def delete_folder(fid):
    conn = db()
    folder_or_none(fid)
    with _db_lock:
        if request.args.get("mode") == "trash":
            conn.execute("UPDATE documents SET deleted=? WHERE folder_id=? AND deleted IS NULL", (now(), fid))
        conn.execute("UPDATE documents SET folder_id=NULL WHERE folder_id=?", (fid,))
        conn.execute("DELETE FROM folders WHERE id=?", (fid,))
        conn.commit()
    return jsonify(ok=True)


@app.patch("/api/tags/<int:tid>")
def rename_tag(tid):
    conn = db()
    name = clean((request.get_json(silent=True) or {}).get("name"), 40)
    if not name:
        fail("Enter a tag name")
    with _db_lock:
        other = conn.execute("SELECT id FROM tags WHERE name=? AND id<>?", (name, tid)).fetchone()
        if other:  # merge into the existing tag
            conn.execute("INSERT OR IGNORE INTO doc_tags SELECT doc_id, ? FROM doc_tags WHERE tag_id=?", (other["id"], tid))
            conn.execute("DELETE FROM tags WHERE id=?", (tid,))
            tid = other["id"]
        else:
            conn.execute("UPDATE tags SET name=? WHERE id=?", (name, tid))
        for r in conn.execute("SELECT doc_id FROM doc_tags WHERE tag_id=?", (tid,)).fetchall():
            reindex(conn, r["doc_id"])
        conn.commit()
    return jsonify(id=tid, name=name)


@app.delete("/api/tags/<int:tid>")
def delete_tag(tid):
    conn = db()
    with _db_lock:
        docs = [r["doc_id"] for r in conn.execute("SELECT doc_id FROM doc_tags WHERE tag_id=?", (tid,))]
        conn.execute("DELETE FROM tags WHERE id=?", (tid,))
        for d in docs:
            reindex(conn, d)
        conn.commit()
    return jsonify(ok=True)


# --------------------------------------------------------------------------- files & export
@app.get("/file/<int:doc_id>")
def serve_file(doc_id):
    row = get_doc(doc_id)
    p = row_path(row)
    if not os.path.isfile(p):
        fail("File missing on disk", 404)
    if row["kind"] == "md":
        resp = send_file(p, mimetype="text/plain; charset=utf-8", as_attachment=request.args.get("download") == "1",
                         download_name=download_name(row), max_age=0)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        return resp
    return send_file(p, mimetype="application/pdf", as_attachment=request.args.get("download") == "1",
                     download_name=download_name(row), max_age=0)


MD_PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title><base target="_blank"><style>
:root{{color-scheme:dark}}
html{{background:#1e2130}}
body{{margin:0 auto;max-width:860px;padding:34px 40px 60px;color:#dfe4f2;font:15.5px/1.68 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;word-wrap:break-word}}
h1,h2,h3,h4,h5,h6{{color:#fff;line-height:1.3;margin:1.6em 0 .6em;font-weight:650}}
h1{{font-size:1.9em;margin-top:.2em;padding-bottom:.3em;border-bottom:1px solid rgba(255,255,255,.12)}}
h2{{font-size:1.45em;padding-bottom:.25em;border-bottom:1px solid rgba(255,255,255,.08)}}
h3{{font-size:1.2em}} h4{{font-size:1.05em}}
a{{color:#8fb0ff}} a:hover{{color:#b5cbff}}
p,ul,ol,blockquote,pre,table{{margin:0 0 1em}}
li{{margin:.25em 0}} li>ul,li>ol{{margin:.25em 0 0}}
code{{font:13.5px/1.5 ui-monospace,SFMono-Regular,Consolas,"Liberation Mono",monospace;background:rgba(255,255,255,.08);padding:.15em .4em;border-radius:5px}}
pre{{background:#141724;border:1px solid rgba(255,255,255,.08);border-radius:10px;padding:14px 16px;overflow:auto}}
pre code{{background:none;padding:0;font-size:13px}}
blockquote{{margin-left:0;padding:.4em 1em;border-left:3px solid #7c9cff;background:rgba(124,156,255,.07);border-radius:0 8px 8px 0;color:#c3cae0}}
table{{border-collapse:collapse;display:block;overflow:auto;max-width:100%}}
th,td{{border:1px solid rgba(255,255,255,.12);padding:7px 12px;text-align:left;vertical-align:top}}
th{{background:rgba(255,255,255,.06);color:#fff;font-weight:600}}
tr:nth-child(even) td{{background:rgba(255,255,255,.025)}}
hr{{border:0;border-top:1px solid rgba(255,255,255,.12);margin:2em 0}}
img{{max-width:100%}}
input[type=checkbox]{{margin-right:.4em}}
li:has(>input[type=checkbox]){{list-style:none;margin-left:-1.2em}}
</style></head><body>{body}</body></html>"""


def render_markdown(src):
    import markdown
    html = markdown.markdown(src, extensions=["extra", "sane_lists", "toc"], output_format="html")
    # GitHub-style task lists: "- [ ] item" / "- [x] item"
    html = re.sub(r"<li>\s*\[ \]\s*", '<li><input type="checkbox" disabled> ', html)
    html = re.sub(r"<li>\s*\[[xX]\]\s*", '<li><input type="checkbox" checked disabled> ', html)
    return html


@app.get("/view/<int:doc_id>")
def view_document(doc_id):
    """Readable version of a document: PDFs go to the browser's viewer, Markdown is rendered to HTML."""
    row = get_doc(doc_id)
    if row["kind"] != "md":
        return redirect(f"/file/{doc_id}")
    p = row_path(row)
    if not os.path.isfile(p):
        fail("File missing on disk", 404)
    from markupsafe import escape
    page = MD_PAGE.format(title=escape(row["title"]), body=render_markdown(read_markdown(p)))
    resp = app.response_class(page, mimetype="text/html")
    # Markdown may contain raw HTML: show it, but never let it run scripts or reach this app.
    resp.headers["Content-Security-Policy"] = (
        "sandbox allow-popups allow-popups-to-escape-sandbox; default-src 'none'; "
        "style-src 'unsafe-inline'; img-src data: https: http:")
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/thumb/<int:doc_id>")
def serve_thumb(doc_id):
    row = get_doc(doc_id)
    p = thumb_path(row["uid"])
    if not os.path.isfile(p):
        return "", 404
    return send_file(p, mimetype="image/png", max_age=86400)


def _zip_response(rows, label, keep_folders=True):
    conn = db()
    fnames = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM folders")}
    buf = io.BytesIO()
    used = set()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for r in rows:
            p = row_path(r)
            if not os.path.isfile(p):
                continue
            folder = fnames.get(r["folder_id"]) if keep_folders else None
            base = download_name(r)
            arc = f"{folder}/{base}" if folder else base
            stem, ext = os.path.splitext(arc)
            n = 1
            while arc.lower() in used:
                arc = f"{stem} ({n}){ext}"
                n += 1
            used.add(arc.lower())
            zf.write(p, arcname=arc)
    buf.seek(0)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    return send_file(buf, mimetype="application/zip", as_attachment=True,
                     download_name=f"{clean(label, 60) or 'documents'}_{stamp}.zip")


@app.route("/export", methods=["GET", "POST"])
def export():
    conn = db()
    if request.method == "POST":
        try:
            ids = [int(i) for i in json.loads(request.form.get("ids", "[]"))]
        except (ValueError, TypeError):
            fail("Bad selection")
        if not ids:
            fail("Nothing selected")
        q = ",".join("?" * len(ids))
        rows = conn.execute(f"SELECT * FROM documents WHERE id IN ({q})", ids).fetchall()
        return _zip_response(rows, "Documents - selected")
    view = request.args.get("view", "all")
    if view == "folder":
        fid = int(request.args.get("id", 0))
        f = conn.execute("SELECT name FROM folders WHERE id=?", (fid,)).fetchone()
        if not f:
            fail("Folder not found", 404)
        rows = conn.execute("SELECT * FROM documents WHERE folder_id=? AND deleted IS NULL", (fid,)).fetchall()
        return _zip_response(rows, f["name"], keep_folders=False)
    if view == "unfiled":
        rows = conn.execute("SELECT * FROM documents WHERE folder_id IS NULL AND deleted IS NULL").fetchall()
        return _zip_response(rows, "Unfiled", keep_folders=False)
    if view == "tag":
        tid = int(request.args.get("id", 0))
        t = conn.execute("SELECT name FROM tags WHERE id=?", (tid,)).fetchone()
        rows = conn.execute("""SELECT d.* FROM documents d JOIN doc_tags dt ON dt.doc_id=d.id
                               WHERE dt.tag_id=? AND d.deleted IS NULL""", (tid,)).fetchall()
        return _zip_response(rows, f"Tag - {t['name'] if t else tid}")
    rows = conn.execute("SELECT * FROM documents WHERE deleted IS NULL").fetchall()
    return _zip_response(rows, "Documents - all")


@app.errorhandler(ValueError)
@app.errorhandler(TypeError)
def bad_input(_):
    return jsonify(error="Invalid request"), 400


@app.errorhandler(413)
def too_large(_):
    return jsonify(error=f"Upload is larger than the {MAX_MB} MB limit"), 413


startup()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080, debug=False)
