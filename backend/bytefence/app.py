"""畸形字节流对抗编解码台入口。"""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from backend.bytefence.db import connect, init_schema
from backend.bytefence.routes_cuts import router as cut_router
from backend.bytefence.routes_read import router as read_router
from backend.bytefence.seed import seed_all

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"


def bootstrap() -> None:
    conn = connect()
    try:
        init_schema(conn)
        count = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
        if int(count) == 0:
            seed_all(conn)
        # 老库升级：把已存在的拒收原因一次性回填到轻量计数表
        from backend.bytefence.reject_counter import bump_reject_counter, read_reject_counter

        rows = conn.execute(
            "SELECT reason, COUNT(*) AS c FROM ingest_rejects GROUP BY reason"
        ).fetchall()
        for row in rows:
            if read_reject_counter(conn, row["reason"]) == 0 and int(row["c"]) > 0:
                bump_reject_counter(conn, row["reason"], int(row["c"]))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    bootstrap()
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="畸形字节流对抗编解码台", lifespan=lifespan)
    app.include_router(read_router)
    app.include_router(cut_router)
    app.mount("/", StaticFiles(directory=str(FRONTEND), html=True), name="ui")
    return app


app = create_app()