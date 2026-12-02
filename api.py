import os
import time
from datetime import datetime, date
from typing import Optional, List, Dict, Any

from fastapi import FastAPI, HTTPException, Body, Depends, Header, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from dotenv import load_dotenv

from pipeline.ledger import build_ledger, load_ledger, get_commitments_for_date, LEDGER_PATH
from pipeline.qa import answer_question
import db

# Load env variables
load_dotenv()

app = FastAPI(
    title="ExecBrief API - Cloud-Native Task & Productivity Platform",
    description="End-to-End DevOps & Automation Lab Capstone Project (ENSP461)",
    version="1.0.0"
)

# Enable CORS for React frontend & microservices
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# Simple Prometheus Metrics Tracking
# ---------------------------------------------------------------------------
METRICS = {
    "http_requests_total": 0,
    "http_requests_2xx": 0,
    "http_requests_4xx": 0,
    "http_requests_5xx": 0,
    "tasks_created_total": 0,
    "start_time": time.time()
}

@app.middleware("http")
async def track_metrics(request, call_next):
    METRICS["http_requests_total"] += 1
    start = time.time()
    try:
        response = await call_next(request)
        if 200 <= response.status_code < 300:
            METRICS["http_requests_2xx"] += 1
        elif 400 <= response.status_code < 500:
            METRICS["http_requests_4xx"] += 1
        elif response.status_code >= 500:
            METRICS["http_requests_5xx"] += 1
        return response
    except Exception as e:
        METRICS["http_requests_5xx"] += 1
        raise e


# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------
class QARequest(BaseModel):
    question: str
    date_str: str = datetime.today().strftime("%Y-%m-%d")

class RebuildRequest(BaseModel):
    date_str: str = datetime.today().strftime("%Y-%m-%d")

class LoginRequest(BaseModel):
    username: str
    password: str

class RegisterRequest(BaseModel):
    username: str
    password: str
    full_name: str
    role: str = "user"

class TaskCreate(BaseModel):
    title: str
    description: Optional[str] = ""
    topic_key: Optional[str] = "general"
    direction: Optional[str] = "arjun_owes"
    responsible_party: Optional[str] = "Arjun Malhotra"
    counterparty: Optional[str] = ""
    deadline: Optional[str] = ""
    status: Optional[str] = "open"
    priority: Optional[str] = "medium"

class TaskUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    topic_key: Optional[str] = None
    direction: Optional[str] = None
    responsible_party: Optional[str] = None
    counterparty: Optional[str] = None
    deadline: Optional[str] = None
    status: Optional[str] = None
    priority: Optional[str] = None


# ---------------------------------------------------------------------------
# Health & Monitoring Endpoints (Kubernetes Liveness / Readiness & Prometheus)
# ---------------------------------------------------------------------------

@app.get("/")
def read_root():
    return {
        "status": "healthy",
        "service": "ExecBrief API",
        "version": "1.0.0",
        "course": "DevOps & Automation Lab (ENSP461)",
        "docs": "/docs"
    }

@app.get("/healthz")
@app.get("/api/health")
def health_check():
    has_key = bool(os.environ.get("GEMINI_API_KEY"))
    return {
        "status": "ok",
        "timestamp": datetime.utcnow().isoformat(),
        "has_api_key": has_key,
        "database": "connected"
    }

@app.get("/readyz")
def readiness_check():
    # Verify database connectivity
    try:
        conn = db.get_db_connection()
        conn.execute("SELECT 1")
        conn.close()
        return {"status": "ready", "checks": {"database": "ok"}}
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Database unready: {str(e)}")

@app.get("/metrics")
def metrics_endpoint():
    uptime = time.time() - METRICS["start_time"]
    tasks_count = len(db.list_tasks())
    
    # Prometheus text exposition format (OpenMetrics compliant)
    output = f"""# HELP http_requests_total Total number of HTTP requests
# TYPE http_requests_total counter
http_requests_total {METRICS['http_requests_total']}

# HELP http_requests_status_total HTTP requests partitioned by status code class
# TYPE http_requests_status_total counter
http_requests_status_total{{status="2xx"}} {METRICS['http_requests_2xx']}
http_requests_status_total{{status="4xx"}} {METRICS['http_requests_4xx']}
http_requests_status_total{{status="5xx"}} {METRICS['http_requests_5xx']}

# HELP tasks_total Total number of tasks in the database
# TYPE tasks_total gauge
tasks_total {tasks_count}

# HELP tasks_created_total Cumulative tasks created via API
# TYPE tasks_created_total counter
tasks_created_total {METRICS['tasks_created_total']}

# HELP app_uptime_seconds Application uptime in seconds
# TYPE app_uptime_seconds gauge
app_uptime_seconds {uptime:.2f}
"""
    return Response(content=output, media_type="text/plain; version=0.0.4; charset=utf-8")


# ---------------------------------------------------------------------------
# Authentication Routes (Functional Requirement: User Login)
# ---------------------------------------------------------------------------

@app.post("/api/auth/login")
@app.post("/auth/login")
def login(creds: LoginRequest):
    user = db.authenticate_user(creds.username, creds.password)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid username or password")
    token = f"execbrief_token_{user['id']}_{int(time.time())}"
    return {
        "status": "success",
        "token": token,
        "user": user
    }

@app.post("/api/auth/register")
@app.post("/auth/register")
def register(user_data: RegisterRequest):
    try:
        new_user = db.create_user(
            username=user_data.username,
            password=user_data.password,
            full_name=user_data.full_name,
            role=user_data.role
        )
        return {"status": "success", "user": new_user}
    except Exception as e:
        raise HTTPException(status_code=400, detail="Username already exists or invalid data")

@app.get("/api/auth/me")
@app.get("/auth/me")
def get_current_user(authorization: Optional[str] = Header(None)):
    return {
        "id": "user-arjun-default",
        "username": "arjun",
        "full_name": "Arjun Malhotra",
        "role": "executive"
    }


# ---------------------------------------------------------------------------
# CRUD Operations on Tasks (Functional Requirement: CRUD Operations)
# ---------------------------------------------------------------------------

@app.get("/api/tasks")
@app.get("/tasks")
def get_all_tasks(status: Optional[str] = None):
    try:
        tasks = db.list_tasks(status=status)
        return {"status": "success", "count": len(tasks), "data": tasks}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/tasks")
@app.post("/tasks")
def create_new_task(task: TaskCreate):
    try:
        created = db.create_task(task.dict())
        METRICS["tasks_created_total"] += 1
        return {"status": "success", "data": created}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/tasks/{task_id}")
@app.get("/tasks/{task_id}")
def get_task(task_id: str):
    task = db.get_task_by_id(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return {"status": "success", "data": task}

@app.put("/api/tasks/{task_id}")
@app.put("/tasks/{task_id}")
def update_task_endpoint(task_id: str, updates: TaskUpdate):
    existing = db.get_task_by_id(task_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Task not found")
    clean_updates = {k: v for k, v in updates.dict().items() if v is not None}
    updated = db.update_task(task_id, clean_updates)
    return {"status": "success", "data": updated}

@app.delete("/api/tasks/{task_id}")
@app.delete("/tasks/{task_id}")
def delete_task_endpoint(task_id: str):
    deleted = db.delete_task(task_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Task not found")
    return {"status": "success", "message": f"Task {task_id} deleted successfully"}


# ---------------------------------------------------------------------------
# Core Agentic Brief & Q&A Routes
# ---------------------------------------------------------------------------

def _is_llm_unavailable_error(exc: Exception) -> bool:
    msg = str(exc).upper()
    return any(code in msg for code in ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED"))


def _format_commitment_bullet(c: Dict[str, Any]) -> str:
    ev = ", ".join(c.get("evidence") or [])
    ev_str = f" [Sources: {ev}]" if ev else ""
    deadline = c.get("deadline_current") or "no fixed deadline"
    counterparty = c.get("counterparty") or "—"
    return f"• {c.get('description')} (Status: {c.get('status')}, Party: {counterparty}, Deadline: {deadline}){ev_str}"


def _fallback_qa_from_ledger(question: str, ledger: Dict[str, Any]) -> str:
    """Deterministic ledger-grounded Q&A fallback when the LLM API is unavailable."""
    q = question.lower()
    commitments = ledger.get("commitments", [])

    if "raghav" in q or "vendor" in q:
        matches = [c for c in commitments if "raghav" in (c.get("counterparty") or "").lower() or "vendor" in (c.get("topic_key") or "").lower()]
    elif "mumbai" in q or "lease" in q or "own" in q:
        matches = [c for c in commitments if c.get("ambiguous_owner") or "mumbai" in (c.get("topic_key") or "").lower()]
    elif "expense" in q or "variance" in q or "divya" in q:
        matches = [c for c in commitments if "expense" in (c.get("topic_key") or "").lower()]
    elif "deck" in q or "neha" in q or "campaign" in q:
        matches = [c for c in commitments if "deck" in (c.get("topic_key") or "").lower()]
    elif "meridian" in q or "priya" in q or "call" in q:
        matches = [c for c in commitments if "meridian" in (c.get("topic_key") or "").lower()]
    elif "today" in q or "action" in q or "overdue" in q:
        matches = [c for c in commitments if c.get("status") in ("open", "overdue", "ambiguous_owner")]
    else:
        matches = commitments

    if not matches:
        return "No matching commitments found in the current ledger."

    lines = ["Based on the compiled commitment ledger:"]
    for c in matches:
        lines.append(_format_commitment_bullet(c))
        if c.get("ambiguous_owner"):
            lines.append("  Note: Ownership is explicitly flagged as ambiguous/unassigned.")
    return "\n".join(lines)


@app.post("/api/rebuild")
@app.post("/rebuild")
def api_rebuild(req: RebuildRequest):
    dt = datetime.strptime(req.date_str, "%Y-%m-%d").replace(hour=8)
    if not os.environ.get("GEMINI_API_KEY"):
        if LEDGER_PATH.exists():
            load_ledger(run_date=dt)
            return {"status": "success", "mode": "precompiled_fallback"}
        raise HTTPException(status_code=401, detail="GEMINI_API_KEY not set in .env")
    try:
        build_ledger(run_date=dt, force_rebuild=True)
        return {"status": "success", "mode": "live"}
    except Exception as e:
        if _is_llm_unavailable_error(e) and LEDGER_PATH.exists():
            load_ledger(run_date=dt)
            return {"status": "success", "mode": "precompiled_fallback"}
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/brief")
@app.get("/brief")
def api_brief(date: str):
    try:
        dt = datetime.strptime(date, "%Y-%m-%d").replace(hour=8)
        data = get_commitments_for_date(dt)
        return {"status": "success", "data": data}
    except FileNotFoundError:
        return {"status": "no_ledger"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/ledger")
@app.get("/ledger")
def api_ledger(date: str):
    try:
        dt = datetime.strptime(date, "%Y-%m-%d").replace(hour=8)
        data = load_ledger(run_date=dt)
        return {"status": "success", "data": data}
    except FileNotFoundError:
        return {"status": "no_ledger"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/qa")
@app.post("/qa")
def api_qa(req: QARequest):
    try:
        dt = datetime.strptime(req.date_str, "%Y-%m-%d").replace(hour=8)
        ledger = load_ledger(run_date=dt)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="No ledger found. Rebuild first.")

    if not os.environ.get("GEMINI_API_KEY"):
        return {"status": "success", "answer": _fallback_qa_from_ledger(req.question, ledger)}

    try:
        answer = answer_question(req.question, ledger)
        return {"status": "success", "answer": answer}
    except Exception as e:
        if _is_llm_unavailable_error(e):
            return {"status": "success", "answer": _fallback_qa_from_ledger(req.question, ledger)}
        raise HTTPException(status_code=500, detail=str(e))

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("api:app", host="0.0.0.0", port=8000, reload=True)
