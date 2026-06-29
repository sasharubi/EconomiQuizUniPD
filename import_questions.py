"""
import_questions.py — one-time (idempotent) question importer.

The exam questions were parsed by hand from the source PDF and stored in
`questions.json` (a flat JSON array). This script loads that file into
quiz.db. Re-running is safe: questions are upserted (matched on exact
question text), so no duplicates are created.

Usage:
    python import_questions.py
"""

import glob
import json
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(HERE, "quiz.db")
JSON_PATH = os.path.join(HERE, "questions.json")
SEED_DIR = os.path.join(HERE, "seed")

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


def get_or_create_topic(conn, name):
    cur = conn.execute("SELECT id FROM topics WHERE name = ?", (name,))
    row = cur.fetchone()
    if row:
        return row[0]
    cur = conn.execute("INSERT INTO topics(name) VALUES (?)", (name,))
    return cur.lastrowid


def main():
    files = []
    if os.path.exists(JSON_PATH):
        files.append(JSON_PATH)
    files.extend(sorted(glob.glob(os.path.join(SEED_DIR, "*.json"))))
    if not files:
        print(f"ERROR: no question files found ({JSON_PATH} or {SEED_DIR}/*.json).")
        sys.exit(1)

    data = []
    for fp in files:
        with open(fp, "r", encoding="utf-8") as f:
            chunk = json.load(f)
        data.extend(chunk)
        print(f"  loaded {len(chunk):4d} from {os.path.relpath(fp, HERE)}")

    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA)

    seen = set()
    inserted = updated = skipped = 0
    per_topic = {}

    for q in data:
        text = (q.get("question") or "").strip()
        if not text or text in seen:
            skipped += 1
            continue
        seen.add(text)

        topic = (q.get("topic") or "Uncategorized").strip()
        topic_id = get_or_create_topic(conn, topic)
        opts = q.get("options") or {}
        qtype = q.get("type") or ("truefalse" if opts in (None, {}) else "mcq")
        row = (
            topic_id, text,
            opts.get("A"), opts.get("B"), opts.get("C"), opts.get("D"),
            str(q.get("correct")), qtype,
        )

        existing = conn.execute(
            "SELECT id FROM questions WHERE question_text = ?", (text,)
        ).fetchone()
        if existing:
            conn.execute(
                """UPDATE questions SET topic_id=?, option_a=?, option_b=?,
                   option_c=?, option_d=?, correct_answer=?, question_type=?
                   WHERE question_text=?""",
                (topic_id, *row[2:], text),
            )
            updated += 1
        else:
            conn.execute(
                """INSERT INTO questions(topic_id, question_text, option_a,
                   option_b, option_c, option_d, correct_answer, question_type)
                   VALUES (?,?,?,?,?,?,?,?)""",
                row,
            )
            inserted += 1
        per_topic[topic] = per_topic.get(topic, 0) + 1

    conn.commit()
    total = conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
    ntopics = conn.execute("SELECT COUNT(*) FROM topics").fetchone()[0]
    conn.close()

    print(f"Imported {total} questions across {ntopics} topics")
    print(f"  (new: {inserted}, updated: {updated}, skipped dupes: {skipped})")
    print("Per-topic breakdown:")
    for t in sorted(per_topic):
        print(f"  {t}: {per_topic[t]}")


if __name__ == "__main__":
    main()
