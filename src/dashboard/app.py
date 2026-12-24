"""FastAPI Web Dashboard for Dating Copilot."""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import datetime, date
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from ..storage import Storage
from ..config_loader import load_config, get_app_selectors
from ..device import DeviceManager


# Global state
class DashboardState:
    def __init__(self):
        self.storage: Storage | None = None
        self.config = None
        self.active_connections: list[WebSocket] = []


state = DashboardState()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    PROJECT_ROOT = Path(__file__).parent.parent.parent
    DATA_DIR = PROJECT_ROOT / "data"
    CONFIG_PATH = PROJECT_ROOT / "config.yaml"
    SELECTORS_PATH = PROJECT_ROOT / "selectors.yaml"
    
    state.storage = Storage(DATA_DIR)
    state.config, _ = load_config(CONFIG_PATH, SELECTORS_PATH)
    
    yield
    
    # Shutdown
    pass


app = FastAPI(title="Dating Copilot Dashboard", lifespan=lifespan)

# Templates
TEMPLATES_DIR = Path(__file__).parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


# Pydantic models
class StatsResponse(BaseModel):
    total_profiles: int
    likes: int
    passes: int
    skips: int
    avg_score: float
    today_likes: int
    today_passes: int
    match_rate: float


class ProfileLogResponse(BaseModel):
    id: int
    timestamp: str
    app: str
    mode: str
    fit_score: int
    ai_decision: str
    user_action: str
    hook_used: str
    chosen_opener: str
    latency_ms: int


# WebSocket connection manager
class ConnectionManager:
    def __init__(self):
        self.active_connections: list[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: dict):
        for connection in self.active_connections:
            try:
                await connection.send_json(message)
            except Exception:
                pass


manager = ConnectionManager()


# Routes
@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    """Main dashboard page."""
    return templates.TemplateResponse("dashboard.html", {"request": request})


@app.get("/api/stats")
async def get_stats():
    """Get overall statistics."""
    if not state.storage:
        return JSONResponse({"error": "Storage not initialized"}, status_code=500)
    
    with state.storage._conn() as conn:
        # Overall stats
        cursor = conn.execute("""
            SELECT
                COUNT(*) as total,
                SUM(CASE WHEN user_action = 'like' THEN 1 ELSE 0 END) as likes,
                SUM(CASE WHEN user_action = 'pass' THEN 1 ELSE 0 END) as passes,
                SUM(CASE WHEN user_action = 'skip' THEN 1 ELSE 0 END) as skips,
                AVG(fit_score) as avg_score
            FROM profile_logs
        """)
        overall = cursor.fetchone()
        
        # Today stats
        today = date.today().isoformat()
        cursor = conn.execute("""
            SELECT
                SUM(CASE WHEN user_action = 'like' THEN 1 ELSE 0 END) as likes,
                SUM(CASE WHEN user_action = 'pass' THEN 1 ELSE 0 END) as passes
            FROM profile_logs
            WHERE date(timestamp) = ?
        """, (today,))
        today_stats = cursor.fetchone()
        
        # Match rate (likes that led to matches - simplified)
        total_actions = (overall["likes"] or 0) + (overall["passes"] or 0)
        match_rate = 0.0  # Would need match tracking
        
        return {
            "total_profiles": overall["total"] or 0,
            "likes": overall["likes"] or 0,
            "passes": overall["passes"] or 0,
            "skips": overall["skips"] or 0,
            "avg_score": round(overall["avg_score"] or 0, 1),
            "today_likes": today_stats["likes"] or 0,
            "today_passes": today_stats["passes"] or 0,
            "match_rate": match_rate,
        }


@app.get("/api/profiles")
async def get_profiles(limit: int = 50, offset: int = 0):
    """Get recent profile logs."""
    if not state.storage:
        return JSONResponse({"error": "Storage not initialized"}, status_code=500)
    
    with state.storage._conn() as conn:
        cursor = conn.execute("""
            SELECT id, timestamp, app, mode, fit_score, ai_decision, user_action,
                   hook_used, chosen_opener, latency_ms
            FROM profile_logs
            ORDER BY timestamp DESC
            LIMIT ? OFFSET ?
        """, (limit, offset))
        
        profiles = []
        for row in cursor.fetchall():
            profiles.append({
                "id": row["id"],
                "timestamp": row["timestamp"],
                "app": row["app"],
                "mode": row["mode"],
                "fit_score": row["fit_score"],
                "ai_decision": row["ai_decision"],
                "user_action": row["user_action"],
                "hook_used": row["hook_used"],
                "chosen_opener": row["chosen_opener"],
                "latency_ms": row["latency_ms"],
            })
        
        return {"profiles": profiles, "total": len(profiles)}


@app.get("/api/profile/{profile_id}")
async def get_profile(profile_id: int):
    """Get detailed profile log."""
    if not state.storage:
        return JSONResponse({"error": "Storage not initialized"}, status_code=500)
    
    with state.storage._conn() as conn:
        cursor = conn.execute("""
            SELECT * FROM profile_logs WHERE id = ?
        """, (profile_id,))
        row = cursor.fetchone()
        
        if not row:
            return JSONResponse({"error": "Profile not found"}, status_code=404)
        
        return dict(row)


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """WebSocket for real-time updates."""
    await manager.connect(websocket)
    try:
        while True:
            data = await websocket.receive_text()
            # Echo back for now
            await websocket.send_json({"type": "echo", "data": data})
    except WebSocketDisconnect:
        manager.disconnect(websocket)


@app.post("/api/scan")
async def trigger_scan():
    """Trigger a profile scan (for manual trigger from dashboard)."""
    if not state.storage:
        return JSONResponse({"error": "Storage not initialized"}, status_code=500)
    
    try:
        # Get latest scanned profile
        with state.storage._conn() as conn:
            cursor = conn.execute("""
                SELECT * FROM profile_logs 
                ORDER BY timestamp DESC 
                LIMIT 1
            """)
            row = cursor.fetchone()
            
        if not row:
            return {"status": "pending", "message": "No profiles available for scan", "profile": None}
        
        return {
            "status": "ready",
            "message": "Profile ready for analysis",
            "profile": dict(row) if row else None
        }
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


# Health check
@app.get("/health")
async def health():
    return {"status": "ok", "timestamp": datetime.now().isoformat()}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8080)