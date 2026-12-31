"""Modal fallback deployment for Arrakis Sentinel (always warm, max 1 container per service)."""
import os
import modal

app = modal.App("arrakis-sentinel")

CORS = os.getenv("CORS_ORIGINS", "https://arrakis-sentinel.onrender.com")

world_image = (
    modal.Image.debian_slim(python_version="3.12")
    .add_local_dir("world-service", remote_path="/app", copy=True)
    .run_commands("pip install --no-cache-dir /app")
)

integrity_image = (
    modal.Image.debian_slim(python_version="3.12")
    .add_local_dir("integrity-service", remote_path="/app", copy=True)
    .run_commands("pip install --no-cache-dir /app")
)


@app.function(
    image=world_image,
    min_containers=1,
    max_containers=1,
    env={"CORS_ORIGINS": CORS},
)
@modal.asgi_app()
def world_service():
    from sentinel_world.api.main import app as fastapi_app

    return fastapi_app


@app.function(
    image=integrity_image,
    min_containers=1,
    max_containers=1,
    env={"CORS_ORIGINS": CORS},
)
@modal.asgi_app()
def integrity_service():
    from sentinel_integrity.api import app as fastapi_app

    return fastapi_app
