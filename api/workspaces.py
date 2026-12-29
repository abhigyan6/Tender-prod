import os
from datetime import datetime, timezone
from typing import Any, Optional

import requests
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

TABLE = "tenderdelta_workspaces"


def _supabase_config() -> tuple[str, str]:
    url = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
    key = (
        os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
        or os.environ.get("SUPABASE_ANON_KEY", "").strip()
    )
    return url, key


def _headers(key: str, prefer: Optional[str] = None) -> dict[str, str]:
    h = {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }
    if prefer:
        h["Prefer"] = prefer
    return h


class UpsertWorkspaceRequest(BaseModel):
    tenderId: str
    tenderName: str
    createdAt: Optional[str] = None
    payload: dict[str, Any] = Field(default_factory=dict)


@app.get("/api/workspaces")
def list_or_get_workspaces(id: Optional[str] = Query(default=None)):
    url, key = _supabase_config()
    if not url or not key:
        return JSONResponse(
            {"shared_db": False, "workspaces": [], "workspace": None},
            headers={"Cache-Control": "no-store"},
        )

    endpoint = f"{url}/rest/v1/{TABLE}"
    try:
        if id:
            resp = requests.get(
                endpoint,
                headers=_headers(key),
                params={"tender_id": f"eq.{id}", "select": "payload", "limit": "1"},
                timeout=15,
            )
            if resp.status_code != 200:
                raise HTTPException(502, f"Supabase read failed ({resp.status_code}).")
            rows = resp.json()
            return JSONResponse(
                {
                    "shared_db": True,
                    "workspace": rows[0]["payload"] if rows else None,
                },
                headers={"Cache-Control": "no-store"},
            )

        resp = requests.get(
            endpoint,
            headers=_headers(key),
            params={"select": "payload", "order": "created_at.desc", "limit": "100"},
            timeout=15,
        )
        if resp.status_code != 200:
            raise HTTPException(502, f"Supabase list failed ({resp.status_code}).")
        return JSONResponse(
            {
                "shared_db": True,
                "workspaces": [row["payload"] for row in resp.json() if "payload" in row],
            },
            headers={"Cache-Control": "no-store"},
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, f"Supabase connection error: {exc}") from exc


@app.post("/api/workspaces")
def upsert_workspace(body: UpsertWorkspaceRequest):
    url, key = _supabase_config()
    if not url or not key:
        return JSONResponse(
            {"shared_db": False, "saved": False},
            headers={"Cache-Control": "no-store"},
        )

    now_iso = datetime.now(timezone.utc).isoformat()
    row = {
        "tender_id": body.tenderId,
        "filename": body.tenderName,
        "created_at": body.createdAt or now_iso,
        "updated_at": now_iso,
        "payload": body.payload,
    }
    try:
        resp = requests.post(
            f"{url}/rest/v1/{TABLE}",
            headers=_headers(key, prefer="resolution=merge-duplicates,return=minimal"),
            params={"on_conflict": "tender_id"},
            json=row,
            timeout=15,
        )
        if resp.status_code not in (200, 201, 204):
            raise HTTPException(502, f"Supabase save failed ({resp.status_code}).")
        return JSONResponse(
            {"shared_db": True, "saved": True, "tender_id": body.tenderId},
            headers={"Cache-Control": "no-store"},
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, f"Supabase connection error: {exc}") from exc


@app.delete("/api/workspaces")
def delete_workspace(id: str = Query(...)):
    url, key = _supabase_config()
    if not url or not key:
        return JSONResponse(
            {"shared_db": False, "deleted": False, "tender_id": id},
            headers={"Cache-Control": "no-store"},
        )

    try:
        resp = requests.delete(
            f"{url}/rest/v1/{TABLE}",
            headers=_headers(key),
            params={"tender_id": f"eq.{id}"},
            timeout=15,
        )
        if resp.status_code not in (200, 204):
            raise HTTPException(502, f"Supabase delete failed ({resp.status_code}).")
        return JSONResponse(
            {"shared_db": True, "deleted": True, "tender_id": id},
            headers={"Cache-Control": "no-store"},
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, f"Supabase connection error: {exc}") from exc
