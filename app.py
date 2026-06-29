"""
app.py — Flask backend + static frontend server for the Econ Quiz app.

Run:  python app.py
Then open the printed URLs (works on the LAN from an iPad too).
"""

import os
import random
import socket
import sqlite3
from datetime import datetime

from flask import Flask, jsonify, request, send_from_directory

HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(HERE, "quiz.db")
STATIC_DIR = os.path.join(HERE, "static")

app = Flask(__name__, static_folder=None)

SCHEMA = """
CREATE TABLE IF NOT EXISTS topics (
  id INTEGER PRIMARY KEY,
  name TEXT UNIQUE NOT NULL
);
CREATE TABLE IF NOT EXISTS questions (
  id INTEGER PRIMARY KEY,
  topic_id INTEGER REFERENCES topics(id),
  question_text TEXT NOT NULL UNIQUE,
  option_a TEXT, option_b TEXT, option_c TEXT, option_d TEXT,
  correct_answer TEXT NOT NULL,
  question_type TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS quiz_sessions (
  id INTEGER PRIMARY KEY,
  topic_id INTEGER,
  mode TEXT NOT NULL,
  started_at TEXT NOT NULL,
  completed_at TEXT,
  total_questions INTEGER,
  correct_count INTEGER
);
CREATE TABLE IF NOT EXISTS quiz_answers (
  id INTEGER PRIMARY KEY,
  session_id INTEGER REFERENCES quiz_sessions(id),
  question_id INTEGER REFERENCES questions(id),
  user_answer TEXT,
  is_correct INTEGER,
  answered_at TEXT
);
"""


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = db()
    conn.executescript(SCHEMA)
    conn.commit()
    conn.close()


def now():
    return datetime.utcnow().isoformat()


def q_to_dict(row, include_answer=False):
    d = {
        "id": row["id"],
        "topic_id": row["topic_id"],
        "question": row["question_text"],
        "type": row["question_type"],
    }
    if row["question_type"] == "truefalse":
        d["options"] = {"True": "Vero", "False": "Falso"}
    else:
        opts = {}
        for key, col in (("A", "option_a"), ("B", "option_b"),
                         ("C", "option_c"), ("D", "option_d")):
            if row[col] is not None:
                opts[key] = row[col]
        d["options"] = opts
    if include_answer:
        d["correct_answer"] = row["correct_answer"]
    return d


# ---------------------------------------------------------------- static

@app.route("/")
def index():
    return send_from_directory(STATIC_DIR, "index.html")


@app.route("/<path:path>")
def static_files(path):
    return send_from_directory(STATIC_DIR, path)


# ---------------------------------------------------------------- API

@app.route("/api/topics")
def api_topics():
    conn = db()
    rows = conn.execute(
        """SELECT t.id, t.name, COUNT(q.id) AS question_count
           FROM topics t LEFT JOIN questions q ON q.topic_id = t.id
           GROUP BY t.id, t.name ORDER BY t.id"""
    ).fetchall()
    out = []
    for r in rows:
        # accuracy across all answered questions in this topic
        acc = conn.execute(
            """SELECT AVG(a.is_correct) AS acc, COUNT(*) AS n
               FROM quiz_answers a JOIN questions q ON q.id = a.question_id
               WHERE q.topic_id = ?""", (r["id"],)
        ).fetchone()
        out.append({
            "id": r["id"], "name": r["name"],
            "question_count": r["question_count"],
            "accuracy": round(acc["acc"] * 100) if acc["acc"] is not None else None,
            "answered": acc["n"],
        })
    conn.close()
    return jsonify(out)


@app.route("/api/questions")
def api_questions():
    mode = request.args.get("mode", "all")
    topic_id = request.args.get("topic_id")
    limit = int(request.args.get("limit", 20))
    conn = db()

    if mode == "wrong":
        rows = _wrong_weighted(conn, limit)
    elif mode == "topic" and topic_id:
        rows = conn.execute(
            "SELECT * FROM questions WHERE topic_id = ?", (topic_id,)
        ).fetchall()
        rows = list(rows)
        random.shuffle(rows)
        rows = rows[:limit]
    else:  # all
        rows = conn.execute("SELECT * FROM questions").fetchall()
        rows = list(rows)
        random.shuffle(rows)
        rows = rows[:limit]

    conn.close()
    return jsonify([q_to_dict(r) for r in rows])


def _wrong_weighted(conn, limit):
    """Questions with >=1 wrong answer, weighted by error count + recency."""
    rows = conn.execute(
        """SELECT q.*,
                  SUM(CASE WHEN a.is_correct = 0 THEN 1 ELSE 0 END) AS wrong_count,
                  MAX(a.answered_at) AS last_seen
           FROM questions q JOIN quiz_answers a ON a.question_id = q.id
           GROUP BY q.id
           HAVING wrong_count > 0"""
    ).fetchall()
    weighted = []
    for r in rows:
        days = 999
        if r["last_seen"]:
            try:
                delta = datetime.utcnow() - datetime.fromisoformat(r["last_seen"])
                days = delta.days
            except ValueError:
                pass
        score = (r["wrong_count"] * 2) + (1 if days < 7 else 0)
        weighted.append((max(score, 1), r))
    # weighted shuffle: expand by weight then sample unique
    pool = []
    for w, r in weighted:
        pool.extend([r] * w)
    random.shuffle(pool)
    seen, out = set(), []
    for r in pool:
        if r["id"] in seen:
            continue
        seen.add(r["id"])
        out.append(r)
        if len(out) >= limit:
            break
    return out


@app.route("/api/sessions", methods=["POST"])
def api_create_session():
    data = request.get_json(force=True)
    mode = data.get("mode", "all")
    topic_id = data.get("topic_id")
    total = data.get("total_questions", 0)
    conn = db()
    cur = conn.execute(
        """INSERT INTO quiz_sessions(topic_id, mode, started_at, total_questions)
           VALUES (?,?,?,?)""",
        (topic_id, mode, now(), total),
    )
    conn.commit()
    sid = cur.lastrowid
    conn.close()
    return jsonify({"session_id": sid})


@app.route("/api/sessions/<int:sid>/answer", methods=["POST"])
def api_answer(sid):
    data = request.get_json(force=True)
    qid = data.get("question_id")
    user_answer = data.get("user_answer")
    conn = db()
    q = conn.execute("SELECT * FROM questions WHERE id = ?", (qid,)).fetchone()
    if not q:
        conn.close()
        return jsonify({"error": "question not found"}), 404
    correct = q["correct_answer"]
    is_correct = 1 if str(user_answer) == str(correct) else 0
    conn.execute(
        """INSERT INTO quiz_answers(session_id, question_id, user_answer,
           is_correct, answered_at) VALUES (?,?,?,?,?)""",
        (sid, qid, user_answer, is_correct, now()),
    )
    conn.commit()
    conn.close()
    return jsonify({"is_correct": bool(is_correct), "correct_answer": correct})


@app.route("/api/sessions/<int:sid>/complete", methods=["POST"])
def api_complete(sid):
    conn = db()
    agg = conn.execute(
        """SELECT COUNT(*) AS total, SUM(is_correct) AS correct
           FROM quiz_answers WHERE session_id = ?""", (sid,)
    ).fetchone()
    total = agg["total"] or 0
    correct = agg["correct"] or 0
    conn.execute(
        """UPDATE quiz_sessions SET completed_at=?, total_questions=?,
           correct_count=? WHERE id=?""",
        (now(), total, correct, sid),
    )
    conn.commit()
    conn.close()
    return jsonify({"score": correct, "total": total})


@app.route("/api/sessions/<int:sid>/results")
def api_results(sid):
    conn = db()
    agg = conn.execute(
        """SELECT COUNT(*) AS total, SUM(is_correct) AS correct
           FROM quiz_answers WHERE session_id = ?""", (sid,)
    ).fetchone()
    wrongs = conn.execute(
        """SELECT q.question_text, q.option_a, q.option_b, q.option_c,
                  q.option_d, q.question_type, q.correct_answer, a.user_answer
           FROM quiz_answers a JOIN questions q ON q.id = a.question_id
           WHERE a.session_id = ? AND a.is_correct = 0""", (sid,)
    ).fetchall()
    out_wrong = []
    for w in wrongs:
        out_wrong.append({
            "question": w["question_text"],
            "options": _opts(w),
            "type": w["question_type"],
            "user_answer": w["user_answer"],
            "correct_answer": w["correct_answer"],
        })
    conn.close()
    return jsonify({
        "score": agg["correct"] or 0,
        "total": agg["total"] or 0,
        "wrong_questions": out_wrong,
    })


def _opts(row):
    if row["question_type"] == "truefalse":
        return {"True": "Vero", "False": "Falso"}
    opts = {}
    for key, col in (("A", "option_a"), ("B", "option_b"),
                     ("C", "option_c"), ("D", "option_d")):
        if row[col] is not None:
            opts[key] = row[col]
    return opts


@app.route("/api/progress")
def api_progress():
    conn = db()
    rows = conn.execute(
        """SELECT s.id, s.started_at, s.mode, s.total_questions, s.correct_count,
                  t.name AS topic_name
           FROM quiz_sessions s LEFT JOIN topics t ON t.id = s.topic_id
           WHERE s.completed_at IS NOT NULL AND s.total_questions > 0
           ORDER BY s.started_at DESC LIMIT 50"""
    ).fetchall()
    out = []
    for r in rows:
        total = r["total_questions"] or 0
        score = r["correct_count"] or 0
        pct = round(score / total * 100) if total else 0
        out.append({
            "session_id": r["id"],
            "date": r["started_at"],
            "mode": r["mode"],
            "topic_name": r["topic_name"] or ("Tutti gli argomenti" if r["mode"] == "all"
                          else "Domande sbagliate" if r["mode"] == "wrong" else "—"),
            "score": score, "total": total, "pct": pct,
        })
    conn.close()
    return jsonify(out)


@app.route("/api/wrong-questions")
def api_wrong_questions():
    conn = db()
    rows = conn.execute(
        """SELECT q.id, q.question_text, q.option_a, q.option_b, q.option_c,
                  q.option_d, q.question_type, q.correct_answer, t.name AS topic_name,
                  SUM(CASE WHEN a.is_correct = 0 THEN 1 ELSE 0 END) AS wrong_count,
                  MAX(a.answered_at) AS last_seen
           FROM questions q
           JOIN quiz_answers a ON a.question_id = q.id
           LEFT JOIN topics t ON t.id = q.topic_id
           GROUP BY q.id HAVING wrong_count > 0
           ORDER BY wrong_count DESC, last_seen DESC"""
    ).fetchall()
    out = []
    for r in rows:
        out.append({
            "id": r["id"],
            "question": r["question_text"],
            "options": _opts(r),
            "type": r["question_type"],
            "correct_answer": r["correct_answer"],
            "topic_name": r["topic_name"],
            "wrong_count": r["wrong_count"],
            "last_seen": r["last_seen"],
        })
    conn.close()
    return jsonify(out)


@app.route("/api/topics/<int:tid>/stats")
def api_topic_stats(tid):
    conn = db()
    rows = conn.execute(
        """SELECT s.started_at, s.total_questions, s.correct_count
           FROM quiz_sessions s
           WHERE s.topic_id = ? AND s.completed_at IS NOT NULL
           ORDER BY s.started_at""", (tid,)
    ).fetchall()
    series = [{
        "date": r["started_at"],
        "pct": round((r["correct_count"] or 0) / r["total_questions"] * 100)
               if r["total_questions"] else 0,
    } for r in rows]
    conn.close()
    return jsonify({"topic_id": tid, "series": series})


# ---------------------------------------------------------------- startup

def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return "127.0.0.1"


if __name__ == "__main__":
    import logging
    import flask.cli
    # Silenzia il banner e i warning del server di sviluppo Flask/Werkzeug.
    flask.cli.show_server_banner = lambda *a, **k: None
    logging.getLogger("werkzeug").setLevel(logging.ERROR)

    init_db()
    conn = db()
    n = conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
    conn.close()

    ip = lan_ip()
    print(flush=True)
    if n == 0:
        print("  Nessuna domanda nel database.", flush=True)
        print("  Esegui prima:  python import_questions.py\n", flush=True)
    else:
        print(f"  Quiz di Economia  -  {n} domande caricate", flush=True)
    print(f"  Apri su questo dispositivo:  http://localhost:5000", flush=True)
    print(f"  Apri su iPad/altri device:   http://{ip}:5000\n", flush=True)
    print("  Quest'app puo' essere usata solo sulla rete locale quando la avvii.\n", flush=True)
    app.run(host="0.0.0.0", port=5000, debug=False)
