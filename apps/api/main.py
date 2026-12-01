from fastapi import FastAPI

app = FastAPI(
    title="PN Sentinel",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


@app.get("/health/live")
def liveness() -> dict[str, str]:
    return {"status": "ok"}
