import asyncio
import json
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from .config import ROOT, Settings
from .engine import Investigation
from .models import RunRequest
from .store import Store
from .workspace import safe_file, skill_catalog, snapshot, source_folder


class JobManager:
    def __init__(self, settings, store):
        self.settings, self.store = settings, store
        self.jobs = {}

    def active(self, run_id=None):
        if run_id is not None:
            task = self.jobs.get(run_id)
            return task is not None and not task.done()
        return any(not task.done() for task in self.jobs.values())

    def start(self, run_id):
        if self.active(run_id):
            raise RuntimeError("This investigation is already active")
        self.jobs[run_id] = asyncio.create_task(self.work(run_id))

    async def work(self, run_id):
        try:
            await Investigation(self.settings, self.store, run_id).execute()
        except asyncio.CancelledError:
            self.store.set_run(run_id, "cancelled", "Stopped — resume to continue unfinished tasks")
            self.store.event(run_id, "main", "status", "Investigation stopped; completed checkpoints preserved")
        except Exception as exc:
            message = str(exc) if isinstance(exc, RuntimeError) else f"{type(exc).__name__}: investigation could not finish"
            self.store.set_run(run_id, "failed", "Needs attention — resume to retry unfinished tasks", message)
            self.store.event(run_id, "main", "error", message)

    async def stop(self, run_id):
        task = self.jobs.get(run_id)
        if task and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            if self.store.run(run_id)["status"] in {"queued", "running"}:
                self.store.set_run(run_id, "cancelled", "Stopped — resume to continue unfinished tasks")

    async def close(self):
        for run_id in list(self.jobs):
            await self.stop(run_id)


def create_app(settings=None):
    settings = settings or Settings()
    store = Store(settings.runtime_dir / "office.sqlite3")
    manager = JobManager(settings, store)

    @asynccontextmanager
    async def lifespan(app):
        store.recover()
        yield
        await manager.close()

    app = FastAPI(title="Hypothesis Office", version="0.1.0", lifespan=lifespan)
    app.state.store, app.state.manager, app.state.settings = store, manager, settings
    app.add_middleware(CORSMiddleware, allow_origins=[settings.frontend_origin], allow_methods=["GET", "POST"], allow_headers=["Content-Type"])

    @app.middleware("http")
    async def local_origin(request: Request, call_next):
        # Local filesystem API: reject cross-site writes and DNS-rebinding hostnames.
        origin = request.headers.get("origin")
        host = request.url.hostname
        if host not in {"localhost", "127.0.0.1", "::1", "testserver"}:
            return JSONResponse({"detail": "Local access only"}, status_code=403)
        if request.method not in {"GET", "HEAD", "OPTIONS"} and origin and origin not in {settings.frontend_origin, "http://localhost:8000", "http://127.0.0.1:8000", "http://localhost:5173", "http://127.0.0.1:5173"}:
            return JSONResponse({"detail": "Origin not allowed"}, status_code=403)
        return await call_next(request)

    def get_run(run_id):
        run = store.run(run_id)
        if not run:
            raise HTTPException(404, "Investigation not found")
        return run

    @app.get("/api/config")
    def config():
        return {"api_key_configured": bool(settings.openai_api_key.strip()), "main_model": settings.openai_main_model, "analyst_model": settings.openai_analyst_model, "skills": skill_catalog(), "data_root": str(settings.data_root), "max_analysts": 6, "sandbox": "UnixLocalSandboxClient"}

    @app.get("/api/runs")
    def runs():
        return store.runs()

    @app.get("/api/folders")
    def folders(path: str = "."):
        try:
            current = source_folder(settings, path)
            children = []
            for child in sorted(current.iterdir(), key=lambda item: item.name.casefold()):
                if child.name.startswith(".") or child.is_symlink() or not child.is_dir():
                    continue
                try:
                    source_folder(settings, str(child))
                except ValueError:
                    continue
                children.append({"name": child.name, "path": str(child.relative_to(settings.data_root))})
            return {"path": str(current.relative_to(settings.data_root)),
                    "parent": str(current.parent.relative_to(settings.data_root)) if current != settings.data_root else None,
                    "folders": children}
        except (ValueError, OSError) as exc:
            raise HTTPException(400, str(exc) if isinstance(exc, ValueError) else "Unable to browse this folder; check read permissions") from None

    @app.post("/api/runs", status_code=201)
    async def create_run(body: RunRequest):
        if body.mode == "live" and not settings.openai_api_key.strip():
            raise HTTPException(400, "Add OPENAI_API_KEY to .env and restart the backend, or select demo mode.")
        try:
            source_folder(settings, body.data_folder)
            available = {item["id"] for item in skill_catalog()}
            if not set(body.skills) <= available:
                raise ValueError("Unknown skill selected")
            run_id = store.create_run(body.model_dump())
            # File copies must not block events or other investigations.
            await asyncio.to_thread(snapshot, settings, run_id, body.model_dump())
        except (ValueError, OSError) as exc:
            message = str(exc) if isinstance(exc, ValueError) else "Unable to prepare input files; check read permissions and available disk space"
            if "run_id" in locals():
                store.set_run(run_id, "failed", "Input preparation failed", message)
            raise HTTPException(400, message) from None
        manager.start(run_id)
        return {"id": run_id}

    @app.get("/api/runs/{run_id}")
    def detail(run_id: str):
        run = get_run(run_id)
        tasks = store.tasks(run_id)
        ready = run["status"] == "completed" and (settings.runtime_dir / "runs" / run_id / "reports" / "report.html").is_file()
        return {**run, "tasks": tasks, "usage": store.usage_summary(run_id), "report_ready": ready, "events": store.events(run_id), "inventory": json.loads((settings.runtime_dir / "runs" / run_id / "inventory.json").read_text()) if (settings.runtime_dir / "runs" / run_id / "inventory.json").exists() else []}

    @app.get("/api/runs/{run_id}/usage")
    def usage(run_id: str, download: bool = False):
        get_run(run_id)
        headers = {"Content-Disposition": 'attachment; filename="usage.json"'} if download else {}
        return JSONResponse(store.usage_summary(run_id, include_calls=True), headers=headers)

    @app.post("/api/runs/{run_id}/resume")
    async def resume(run_id: str):
        run = get_run(run_id)
        if run["status"] == "completed":
            raise HTTPException(409, "This investigation is already completed")
        if manager.active(run_id) or run["status"] in {"queued", "running"}:
            raise HTTPException(409, "This investigation is already active")
        if run["request"]["mode"] == "live" and not settings.openai_api_key.strip():
            raise HTTPException(400, "Configure OPENAI_API_KEY and restart the backend")
        if not (settings.runtime_dir / "runs" / run_id / "inventory.json").exists():
            raise HTTPException(409, "Input snapshot was not completed. Start a new investigation.")
        store.reset_unfinished(run_id)
        store.set_run(run_id, "queued", "Resuming unfinished tasks")
        manager.start(run_id)
        return {"id": run_id}

    @app.post("/api/runs/{run_id}/stop")
    async def stop(run_id: str):
        get_run(run_id)
        await manager.stop(run_id)
        return {"id": run_id}

    @app.get("/api/runs/{run_id}/events")
    async def events(run_id: str, request: Request, after: int = 0):
        get_run(run_id)
        try:
            last_id = max(after, int(request.headers.get("last-event-id", "0")))
        except ValueError:
            last_id = after

        async def stream():
            cursor = last_id
            while not await request.is_disconnected():
                rows = store.events(run_id, cursor)
                for event in rows:
                    cursor = event["id"]
                    yield f"id: {cursor}\ndata: {json.dumps(event)}\n\n"
                yield ": keepalive\n\n"
                await asyncio.sleep(1)
        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/api/runs/{run_id}/reports/{name}")
    def report(run_id: str, name: str, download: bool = False):
        run = get_run(run_id)
        if run["status"] != "completed" or name not in {"report.html", "report.md", "evidence.json"}:
            raise HTTPException(404, "Report is not ready")
        path = settings.runtime_dir / "runs" / run_id / "reports" / name
        if not path.is_file():
            raise HTTPException(404, "Report not found")
        return FileResponse(path, filename=name if download else None, media_type={"report.html": "text/html", "report.md": "text/markdown", "evidence.json": "application/json"}[name], headers={"Content-Security-Policy": "default-src 'none'; img-src data:; style-src 'unsafe-inline'; sandbox", "X-Content-Type-Options": "nosniff"})

    @app.get("/api/runs/{run_id}/artifacts")
    def artifacts(run_id: str):
        get_run(run_id)
        root = settings.runtime_dir / "runs" / run_id / "workspaces"
        result = []
        if root.exists():
            for path in sorted(root.glob("*/output/**/*")):
                try:
                    relative = str(path.relative_to(root))
                    safe_file(root, relative)
                    result.append({"path": relative, "bytes": path.stat().st_size})
                except ValueError:
                    continue
        return result[:1000]

    @app.get("/api/runs/{run_id}/artifacts/{path:path}")
    def artifact(run_id: str, path: str):
        run = get_run(run_id)
        parts = Path(path).parts
        agents = {"main", *[f"analyst-{i + 1}" for i in range(run["request"]["analyst_count"])]}
        if len(parts) < 3 or parts[0] not in agents or parts[1] != "output":
            raise HTTPException(404, "Artifact not found")
        try:
            root = settings.runtime_dir / "runs" / run_id / "workspaces" / parts[0] / "output"
            target = safe_file(root, str(Path(*parts[2:])))
        except ValueError:
            raise HTTPException(404, "Artifact not found") from None
        return FileResponse(target, filename=target.name, media_type="application/octet-stream", headers={"X-Content-Type-Options": "nosniff"})

    dist = ROOT / "frontend" / "dist"
    if dist.exists():
        app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
    return app


app = create_app()
