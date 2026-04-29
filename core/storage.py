"""Хранилище сверок в SQLite."""
import os
import json
import sqlite3
from datetime import datetime


class Storage:
    def __init__(self, db_path):
        self.db_path = db_path
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._init()

    def _conn(self):
        c = sqlite3.connect(self.db_path)
        c.row_factory = sqlite3.Row
        return c

    def _init(self):
        with self._conn() as c:
            c.execute('''CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created TEXT NOT NULL,
                updated TEXT NOT NULL,
                title TEXT,
                spec_filename TEXT,
                psc_sources TEXT,
                history_filename TEXT,
                data TEXT NOT NULL
            )''')
            c.execute('''CREATE TABLE IF NOT EXISTS psc_catalog (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                created TEXT NOT NULL,
                rows TEXT NOT NULL
            )''')
            c.commit()

    def create(self, title, spec_filename, psc_sources, history_filename, data):
        now = datetime.now().isoformat(timespec='seconds')
        with self._conn() as c:
            cur = c.execute(
                '''INSERT INTO sessions
                   (created, updated, title, spec_filename, psc_sources, history_filename, data)
                   VALUES (?, ?, ?, ?, ?, ?, ?)''',
                (now, now, title, spec_filename,
                 json.dumps(psc_sources, ensure_ascii=False),
                 history_filename,
                 json.dumps(data, ensure_ascii=False))
            )
            return cur.lastrowid

    def update(self, session_id, data, title=None):
        now = datetime.now().isoformat(timespec='seconds')
        with self._conn() as c:
            if title is not None:
                c.execute(
                    'UPDATE sessions SET updated=?, title=?, data=? WHERE id=?',
                    (now, title, json.dumps(data, ensure_ascii=False), session_id)
                )
            else:
                c.execute(
                    'UPDATE sessions SET updated=?, data=? WHERE id=?',
                    (now, json.dumps(data, ensure_ascii=False), session_id)
                )

    def get(self, session_id):
        with self._conn() as c:
            row = c.execute(
                'SELECT * FROM sessions WHERE id=?', (session_id,)
            ).fetchone()
            if not row:
                return None
            return {
                'id': row['id'],
                'created': row['created'],
                'updated': row['updated'],
                'title': row['title'],
                'spec_filename': row['spec_filename'],
                'psc_sources': json.loads(row['psc_sources'] or '[]'),
                'history_filename': row['history_filename'],
                'data': json.loads(row['data']),
            }

    def list(self, limit=100):
        with self._conn() as c:
            rows = c.execute(
                '''SELECT id, created, updated, title, spec_filename, psc_sources
                   FROM sessions ORDER BY updated DESC LIMIT ?''',
                (limit,)
            ).fetchall()
            return [{
                'id': r['id'],
                'created': r['created'],
                'updated': r['updated'],
                'title': r['title'],
                'spec_filename': r['spec_filename'],
                'psc_sources': json.loads(r['psc_sources'] or '[]'),
            } for r in rows]

    def delete(self, session_id):
        with self._conn() as c:
            c.execute('DELETE FROM sessions WHERE id=?', (session_id,))

    # --- PSC Catalog ---
    def psc_catalog_add(self, name, rows):
        """Добавляет ПСЦ в каталог. Возвращает (id, error)."""
        now = datetime.now().isoformat(timespec='seconds')
        with self._conn() as c:
            try:
                cur = c.execute(
                    'INSERT INTO psc_catalog (name, created, rows) VALUES (?, ?, ?)',
                    (name, now, json.dumps(rows, ensure_ascii=False))
                )
                return cur.lastrowid, None
            except sqlite3.IntegrityError:
                return None, f'ПСЦ с именем "{name}" уже существует в каталоге'

    def psc_catalog_list(self):
        """Возвращает список ПСЦ в каталоге (без данных строк)."""
        with self._conn() as c:
            rows = c.execute(
                'SELECT id, name, created, json_array_length(rows) as row_count FROM psc_catalog ORDER BY name'
            ).fetchall()
            return [{
                'id': r['id'],
                'name': r['name'],
                'created': r['created'],
                'row_count': r['row_count'],
            } for r in rows]

    def psc_catalog_get(self, psc_id=None, name=None):
        """Возвращает ПСЦ по id или имени."""
        with self._conn() as c:
            if psc_id:
                row = c.execute(
                    'SELECT * FROM psc_catalog WHERE id=?', (psc_id,)
                ).fetchone()
            elif name:
                row = c.execute(
                    'SELECT * FROM psc_catalog WHERE name=?', (name,)
                ).fetchone()
            else:
                return None
            if not row:
                return None
            return {
                'id': row['id'],
                'name': row['name'],
                'created': row['created'],
                'rows': json.loads(row['rows']),
            }

    def psc_catalog_delete(self, psc_id):
        """Удаляет ПСЦ из каталога."""
        with self._conn() as c:
            c.execute('DELETE FROM psc_catalog WHERE id=?', (psc_id,))
