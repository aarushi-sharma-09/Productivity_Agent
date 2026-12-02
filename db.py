"""
Database Module for ExecBrief Application.
Provides persistent storage, CRUD operations, User authentication,
and connectivity with SQLite / PostgreSQL.
"""

import os
import sqlite3
import hashlib
import uuid
from datetime import datetime
from typing import Optional, List, Dict, Any

DB_FILE = os.environ.get("DATABASE_PATH", "execbrief.db")


def get_db_connection():
    """Create a database connection with row dictionary access."""
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Initialize database tables for Users and Tasks."""
    conn = get_db_connection()
    cursor = conn.cursor()

    # Users table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY,
        username TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        full_name TEXT NOT NULL,
        role TEXT DEFAULT 'user',
        created_at TEXT NOT NULL
    )
    """)

    # Tasks / Commitments table (Full CRUD)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS tasks (
        id TEXT PRIMARY KEY,
        user_id TEXT,
        title TEXT NOT NULL,
        description TEXT,
        topic_key TEXT,
        direction TEXT DEFAULT 'arjun_owes',
        responsible_party TEXT,
        counterparty TEXT,
        deadline TEXT,
        status TEXT DEFAULT 'open',
        priority TEXT DEFAULT 'medium',
        confidence TEXT DEFAULT 'high',
        evidence_source TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (user_id) REFERENCES users (id)
    )
    """)

    # Seed default user if not exists
    cursor.execute("SELECT * FROM users WHERE username = 'arjun'")
    if not cursor.fetchone():
        pwd_hash = hashlib.sha256("password123".encode()).hexdigest()
        cursor.execute(
            "INSERT INTO users (id, username, password_hash, full_name, role, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), "arjun", pwd_hash, "Arjun Malhotra", "executive", datetime.utcnow().isoformat())
        )

    conn.commit()
    conn.close()


def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()


# ---------------------------------------------------------------------------
# User Authentication & Management
# ---------------------------------------------------------------------------

def authenticate_user(username: str, password: str) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    cursor = conn.cursor()
    pwd_hash = hash_password(password)
    cursor.execute(
        "SELECT id, username, full_name, role, created_at FROM users WHERE username = ? AND password_hash = ?",
        (username, pwd_hash)
    )
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


def create_user(username: str, password: str, full_name: str, role: str = "user") -> Dict[str, Any]:
    conn = get_db_connection()
    cursor = conn.cursor()
    user_id = str(uuid.uuid4())
    pwd_hash = hash_password(password)
    now = datetime.utcnow().isoformat()
    cursor.execute(
        "INSERT INTO users (id, username, password_hash, full_name, role, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, username, pwd_hash, full_name, role, now)
    )
    conn.commit()
    conn.close()
    return {"id": user_id, "username": username, "full_name": full_name, "role": role, "created_at": now}


# ---------------------------------------------------------------------------
# CRUD Operations on Tasks
# ---------------------------------------------------------------------------

def create_task(task_data: Dict[str, Any], user_id: Optional[str] = None) -> Dict[str, Any]:
    conn = get_db_connection()
    cursor = conn.cursor()
    task_id = str(uuid.uuid4())
    now = datetime.utcnow().isoformat()
    cursor.execute(
        """
        INSERT INTO tasks (
            id, user_id, title, description, topic_key, direction,
            responsible_party, counterparty, deadline, status,
            priority, confidence, evidence_source, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            task_id,
            user_id,
            task_data.get("title") or task_data.get("description", "Untitled Task"),
            task_data.get("description", ""),
            task_data.get("topic_key", "general"),
            task_data.get("direction", "arjun_owes"),
            task_data.get("responsible_party", "Arjun Malhotra"),
            task_data.get("counterparty", ""),
            task_data.get("deadline", ""),
            task_data.get("status", "open"),
            task_data.get("priority", "medium"),
            task_data.get("confidence", "high"),
            task_data.get("evidence_source", "manual"),
            now,
            now
        )
    )
    conn.commit()
    conn.close()
    return get_task_by_id(task_id)


def get_task_by_id(task_id: str) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM tasks WHERE id = ?", (task_id,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


def list_tasks(status: Optional[str] = None, user_id: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    cursor = conn.cursor()
    query = "SELECT * FROM tasks WHERE 1=1"
    params = []
    if status:
        query += " AND status = ?"
        params.append(status)
    if user_id:
        query += " AND user_id = ?"
        params.append(user_id)
    query += " ORDER BY deadline ASC, created_at DESC"
    cursor.execute(query, params)
    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]


def update_task(task_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    cursor = conn.cursor()
    now = datetime.utcnow().isoformat()
    
    fields = []
    values = []
    allowed_fields = [
        "title", "description", "topic_key", "direction",
        "responsible_party", "counterparty", "deadline",
        "status", "priority", "confidence", "evidence_source"
    ]
    for k, v in updates.items():
        if k in allowed_fields:
            fields.append(f"{k} = ?")
            values.append(v)
            
    if not fields:
        conn.close()
        return get_task_by_id(task_id)

    fields.append("updated_at = ?")
    values.append(now)
    values.append(task_id)

    query = f"UPDATE tasks SET {', '.join(fields)} WHERE id = ?"
    cursor.execute(query, values)
    conn.commit()
    conn.close()
    return get_task_by_id(task_id)


def delete_task(task_id: str) -> bool:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
    deleted = cursor.rowcount > 0
    conn.commit()
    conn.close()
    return deleted


# Initialize on import
init_db()
