from fastapi import FastAPI, File, UploadFile, HTTPException, Depends, Path, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi import Request
from sqlalchemy.orm import Session
from typing import Optional, List
from datetime import datetime
import os
import tempfile

from .database import get_db, engine
from .models import Base, TestSession, TestResult, SleepSession
from .services.pdf_processor import PDFProcessor
from .services.llm_client import coach_note_for_sessions, coach_chat_reply
import urllib.request as _urlreq
import json as _json
import ssl as _ssl
try:
    import certifi as _certifi  # type: ignore
except Exception:  # pragma: no cover
    _certifi = None
from . import schemas
from .utils.time_utils import parse_iso_utc, compute_duration_minutes, UTC
from app.utils.tls import make_ssl_context, tls_diagnostics
from app.utils.ratelimit import SlidingWindowRateLimiter

app = FastAPI(title="MedMind", description="AI-powered blood test analyzer")

# Init DB
Base.metadata.create_all(bind=engine)

# Mount static files and templates
os.makedirs("static", exist_ok=True)
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")


MAX_FILE_SIZE = 10 * 1024 * 1024  # 10MB


# --- Friendly error handling ---
def _friendly_message(detail: any) -> str:
    if isinstance(detail, str):
        msg = detail
    else:
        msg = "Something went wrong. Please check your input and try again."
    # Light normalization
    msg = (
        msg.replace("Only PDF files are allowed", "Please upload a PDF file (.pdf)")
        .replace("File size exceeds 10MB limit", "Your file is larger than 10MB. Please upload a smaller PDF.")
        .replace("Invalid PDF file", "This file doesn't look like a PDF. Please upload a real PDF report.")
    )
    return msg


@app.exception_handler(HTTPException)
async def http_exc_handler(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "ok": False,
            "message": _friendly_message(exc.detail),
            "detail": exc.detail,
        },
    )


@app.exception_handler(RequestValidationError)
async def validation_exc_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=422,
        content={
            "ok": False,
            "message": "Some inputs look off. Please check the values and try again.",
            "errors": exc.errors(),
        },
    )


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})


@app.post("/analyze", response_model=schemas.AnalyzeResponse)
async def analyze_report(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Please upload a PDF file (.pdf)")

    # Stream to temp file and enforce size limit
    with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
        temp_path = tmp.name
        size = 0
        while True:
            chunk = await file.read(1024 * 1024)  # 1MB chunks
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_FILE_SIZE:
                try:
                    os.unlink(temp_path)
                except Exception:
                    pass
                raise HTTPException(status_code=400, detail="Your file is larger than 10MB. Please upload a smaller PDF.")
            tmp.write(chunk)

    # Basic header check to ensure it's a PDF
    try:
        with open(temp_path, "rb") as fh:
            header = fh.read(4)
            if header != b"%PDF":
                os.unlink(temp_path)
                raise HTTPException(status_code=400, detail="This file doesn't look like a PDF. Please upload a real PDF report.")
    except HTTPException:
        raise
    except Exception:
        try:
            os.unlink(temp_path)
        except Exception:
            pass
        raise HTTPException(status_code=400, detail="We couldn't read that file. Please try again with a valid PDF.")

    processor = PDFProcessor()
    try:
        extracted = processor.extract_results(temp_path)
        analyzed = processor.analyze_results(extracted)
    finally:
        try:
            os.unlink(temp_path)
        except Exception:
            pass

    # Create DB session record
    session = TestSession(upload_date=datetime.utcnow(), file_name=file.filename)
    db.add(session)
    db.flush()  # get session.id

    result_objs: List[TestResult] = []
    for name, payload in analyzed.items():
        rng = payload.get("range", {})
        unit = payload.get("unit")
        value = payload.get("value")
        status = payload.get("status")
        result_objs.append(
            TestResult(
                session_id=session.id,
                test_name=name,
                value=value,
                unit=unit,
                reference_range_min=rng.get("min"),
                reference_range_max=rng.get("max"),
                status=status,
            )
        )
    db.add_all(result_objs)
    db.commit()
    db.refresh(session)

    session_read = schemas.TestSessionRead(
        id=session.id,
        upload_date=session.upload_date,
        file_name=session.file_name,
        results=[
            schemas.TestResultRead(
                id=r.id,
                test_name=r.test_name,
                value=r.value,
                unit=r.unit,
                reference_range_min=r.reference_range_min,
                reference_range_max=r.reference_range_max,
                status=r.status,
            )
            for r in result_objs
        ],
    )
    return schemas.AnalyzeResponse(session=session_read)


@app.get("/history", response_model=List[schemas.TestSessionRead])
async def get_history(
    limit: int = 20,
    offset: int = 0,
    include_results: bool = True,
    db: Session = Depends(get_db),
):
    q = db.query(TestSession).order_by(TestSession.upload_date.desc()).offset(offset).limit(limit)
    sessions: List[TestSession] = q.all()
    if include_results:
        # Access relationship to load results
        _ = [s.results for s in sessions]
    out: List[schemas.TestSessionRead] = []
    for s in sessions:
        out.append(
            schemas.TestSessionRead(
                id=s.id,
                upload_date=s.upload_date,
                file_name=s.file_name,
                results=[
                    schemas.TestResultRead(
                        id=r.id,
                        test_name=r.test_name,
                        value=r.value,
                        unit=r.unit,
                        reference_range_min=r.reference_range_min,
                        reference_range_max=r.reference_range_max,
                        status=r.status,
                    )
                    for r in (s.results if include_results else [])
                ]
            )
        )
    return out


@app.get("/trends/{test_name}", response_model=schemas.TrendsResponse)
async def get_trends(test_name: str, db: Session = Depends(get_db)):
    # Join results with sessions and order by time
    rows = (
        db.query(TestResult, TestSession)
        .join(TestSession, TestResult.session_id == TestSession.id)
        .filter(TestResult.test_name == test_name)
        .order_by(TestSession.upload_date.asc())
        .all()
    )
    points = [
        schemas.TrendPoint(
            timestamp=s.upload_date,
            value=r.value,
            status=r.status,
        )
        for r, s in rows
        if r.value is not None
    ]
    unit = None
    if rows:
        unit = rows[-1][0].unit
    return schemas.TrendsResponse(test_name=test_name, unit=unit, points=points)


@app.get("/comparison", response_model=schemas.ComparisonResponse)
async def get_comparison(db: Session = Depends(get_db)):
    sessions = (
        db.query(TestSession)
        .order_by(TestSession.upload_date.desc())
        .limit(2)
        .all()
    )
    if not sessions:
        return schemas.ComparisonResponse(latest_session_id=0, previous_session_id=None, items=[])
    latest = sessions[0]
    previous = sessions[1] if len(sessions) > 1 else None
    latest_map = {r.test_name: r for r in latest.results}
    prev_map = {r.test_name: r for r in (previous.results if previous else [])}
    items: List[schemas.ComparisonItem] = []
    for name, lr in latest_map.items():
        pr = prev_map.get(name)
        delta = None
        direction = None
        if pr and pr.value is not None and lr.value is not None:
            delta = lr.value - pr.value
            if delta > 0:
                direction = "up"
            elif delta < 0:
                direction = "down"
            else:
                direction = "same"
        items.append(
            schemas.ComparisonItem(
                test_name=name,
                unit=lr.unit,
                latest_value=lr.value,
                previous_value=pr.value if pr else None,
                delta=delta,
                direction=direction,
                status=lr.status,
            )
        )
    return schemas.ComparisonResponse(
        latest_session_id=latest.id,
        previous_session_id=previous.id if previous else None,
        items=items,
    )


@app.get("/stats", response_model=schemas.StatsResponse)
async def get_stats(db: Session = Depends(get_db)):
    sessions_count = db.query(TestSession).count()
    results_count = db.query(TestResult).count()
    normal_count = db.query(TestResult).filter(TestResult.status == "Normal").count()
    high_count = db.query(TestResult).filter(TestResult.status == "High").count()
    low_count = db.query(TestResult).filter(TestResult.status == "Low").count()
    last_session = (
        db.query(TestSession)
        .order_by(TestSession.upload_date.desc())
        .first()
    )
    distinct_tests = db.query(TestResult.test_name).distinct().count()
    return schemas.StatsResponse(
        sessions_count=sessions_count,
        results_count=results_count,
        normal_count=normal_count,
        high_count=high_count,
        low_count=low_count,
        distinct_tests=distinct_tests,
        last_session_at=last_session.upload_date if last_session else None,
    )


@app.get("/api/diag/llm")
async def diag_llm():
    import os
    key = os.environ.get("GROQ_API_KEY")
    has_key = bool(key)
    reachable = False
    error = None
    tls_info = tls_diagnostics()
    insecure = tls_info.get("insecure_tls", False)
    model = os.environ.get("MEDMIND_COACH_MODEL", "llama-3.1-8b-instruct")
    if has_key:
        try:
            req = _urlreq.Request(
                "https://api.groq.com/openai/v1/models",
                headers={"Authorization": f"Bearer {key}"},
                method="GET",
            )
            ctx = make_ssl_context()
            with _urlreq.urlopen(req, timeout=15, context=ctx) as resp:
                # 200 OK expected; we don't return body
                reachable = resp.status == 200
        except Exception as e:
            error = str(e)
    else:
        error = "GROQ_API_KEY is not set in this server process"
    return {
        "has_key": has_key,
        "groq_reachable": reachable,
        "insecure_tls": insecure,
        "model": model,
        "error": error,
        "ca_source": tls_info.get("ca_source"),
        "ca_file": tls_info.get("ca_file"),
    }


# Sleep tracking API

def _overlaps_any(db: Session, start_utc, end_utc) -> bool:
    # Overlap if there exists s with s.start < end and s.end > start
    q = (
        db.query(SleepSession)
        .filter(SleepSession.start_time < end_utc)
        .filter(SleepSession.end_time > start_utc)
    )
    return db.query(q.exists()).scalar() or False


@app.post("/api/sleep", response_model=schemas.SleepSessionRead)
async def create_sleep(session_in: schemas.SleepSessionCreate, db: Session = Depends(get_db)):
    start = parse_iso_utc(session_in.start_time)
    end = parse_iso_utc(session_in.end_time)
    try:
        duration = compute_duration_minutes(start, end)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Soft overlap detection
    overlap = _overlaps_any(db, start, end)

    obj = SleepSession(
        start_time=start,
        end_time=end,
        duration_minutes=duration,
        quality=session_in.quality,
        notes=session_in.notes,
        tz_offset_minutes=session_in.tz_offset_minutes,
    )
    db.add(obj)
    db.commit()
    db.refresh(obj)

    res = schemas.SleepSessionRead.model_validate(obj)
    # Optionally attach warning header for overlap (soft)
    # In v1, we do not block; clients may surface a notice.
    if overlap:
        # FastAPI response headers could be set via Response, but keeping payload minimal per MVP.
        pass
    return res


@app.get("/api/sleep", response_model=List[schemas.SleepSessionRead])
async def list_sleep(
    from_date: Optional[str] = Query(None, alias="from"),
    to_date: Optional[str] = Query(None, alias="to"),
    db: Session = Depends(get_db),
):
    from datetime import datetime, timedelta

    now = datetime.now(tz=UTC)
    if to_date:
        to_dt = parse_iso_utc(to_date + "T23:59:59Z")
    else:
        to_dt = now
    if from_date:
        from_dt = parse_iso_utc(from_date + "T00:00:00Z")
    else:
        from_dt = to_dt - timedelta(days=14)

    rows = (
        db.query(SleepSession)
        .filter(SleepSession.start_time <= to_dt)
        .filter(SleepSession.end_time >= from_dt)
        .order_by(SleepSession.start_time.desc())
        .all()
    )
    return [schemas.SleepSessionRead.model_validate(r) for r in rows]


@app.get("/api/sleep/stats", response_model=schemas.SleepStatsResponse)
async def sleep_stats(days: int = 30, db: Session = Depends(get_db)):
    from statistics import mean, median
    from datetime import datetime, timedelta

    now = datetime.now(tz=UTC)
    since = now - timedelta(days=days)
    rows = (
        db.query(SleepSession)
        .filter(SleepSession.start_time >= since)
        .order_by(SleepSession.start_time.asc())
        .all()
    )
    durations = [r.duration_minutes for r in rows]
    nights = sum(1 for r in rows if r.duration_minutes >= int(3.5 * 60))
    avg = float(mean(durations)) if durations else 0.0
    med = float(median(durations)) if durations else 0.0

    # Streaks: count per-day qualification, current and best
    # Use UTC calendar days for v1 simplicity
    by_day = {}
    for r in rows:
        day = r.start_time.date()
        by_day.setdefault(day, 0)
        by_day[day] = max(by_day[day], r.duration_minutes)
    qualifying_days = {d for d, mins in by_day.items() if mins >= int(3.5 * 60)}

    # Compute current and best streaks over the last `days` days
    best = 0
    current = 0
    d = now.date()
    for i in range(days):
        if d in qualifying_days:
            current += 1
            best = max(best, current)
        else:
            current = 0
        d = d - timedelta(days=1)

    return schemas.SleepStatsResponse(
        avg_duration_minutes=avg,
        median_duration_minutes=med,
        nights=nights,
        streak_current=current,
        streak_best=best,
    )


@app.put("/api/sleep/{sleep_id}", response_model=schemas.SleepSessionRead)
async def update_sleep(
    sleep_id: int = Path(..., ge=1),
    patch: schemas.SleepSessionUpdate = None,
    db: Session = Depends(get_db),
):
    obj = db.query(SleepSession).get(sleep_id)
    if not obj:
        raise HTTPException(status_code=404, detail="Sleep session not found")
    # Apply updates
    if patch.start_time is not None:
        obj.start_time = parse_iso_utc(patch.start_time)
    if patch.end_time is not None:
        obj.end_time = parse_iso_utc(patch.end_time)
    if patch.quality is not None:
        if patch.quality < 1 or patch.quality > 5:
            raise HTTPException(status_code=400, detail="Quality must be between 1 and 5")
        obj.quality = patch.quality
    if patch.notes is not None:
        obj.notes = patch.notes
    if patch.tz_offset_minutes is not None:
        obj.tz_offset_minutes = patch.tz_offset_minutes

    # Recompute duration
    try:
        obj.duration_minutes = compute_duration_minutes(obj.start_time, obj.end_time)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    db.add(obj)
    db.commit()
    db.refresh(obj)
    return schemas.SleepSessionRead.model_validate(obj)


@app.delete("/api/sleep/{sleep_id}")
async def delete_sleep(sleep_id: int, db: Session = Depends(get_db)):
    obj = db.query(SleepSession).get(sleep_id)
    if not obj:
        raise HTTPException(status_code=404, detail="Sleep session not found")
    db.delete(obj)
    db.commit()
    return {"status": "deleted", "id": sleep_id}


_COACH_LIMIT = int(os.environ.get("MEDMIND_COACH_RATE_LIMIT", "20") or "20")
_COACH_WINDOW = int(os.environ.get("MEDMIND_COACH_RATE_WINDOW", "60") or "60")
_CHAT_LIMIT = int(os.environ.get("MEDMIND_CHAT_RATE_LIMIT", "30") or "30")
_CHAT_WINDOW = int(os.environ.get("MEDMIND_CHAT_RATE_WINDOW", "60") or "60")
_coach_limiter = SlidingWindowRateLimiter(_COACH_LIMIT, _COACH_WINDOW)
_chat_limiter = SlidingWindowRateLimiter(_CHAT_LIMIT, _CHAT_WINDOW)


@app.get("/api/sleep/coach")
async def sleep_coach(days: int = 14, request: Request = None, db: Session = Depends(get_db)):
    from datetime import datetime, timedelta
    # Simple per-IP rate limit
    if request is not None:
        ip = (request.client.host if request.client else "unknown") + ":coach"
        if not _coach_limiter.allow(ip):
            raise HTTPException(status_code=429, detail="Too many requests; please slow down.")
    now = datetime.now(tz=UTC)
    since = now - timedelta(days=days)
    rows = (
        db.query(SleepSession)
        .filter(SleepSession.start_time >= since)
        .order_by(SleepSession.start_time.asc())
        .all()
    )
    sessions = [
        {
            "date": r.start_time.date().isoformat(),
            "start_time": r.start_time.isoformat(),
            "end_time": r.end_time.isoformat(),
            "duration_minutes": r.duration_minutes,
            "quality": r.quality,
        }
        for r in rows
    ]
    provider, note = coach_note_for_sessions(sessions)
    return {"provider": provider, "note": note, "nights": len(sessions)}


@app.post("/api/sleep/chat", response_model=schemas.SleepChatResponse)
async def sleep_chat(payload: schemas.SleepChatRequest, request: Request = None, db: Session = Depends(get_db)):
    from datetime import datetime, timedelta
    # Simple per-IP rate limit
    if request is not None:
        ip = (request.client.host if request.client else "unknown") + ":chat"
        if not _chat_limiter.allow(ip):
            raise HTTPException(status_code=429, detail="Too many requests; please slow down.")
    now = datetime.now(tz=UTC)
    since = now - timedelta(days=payload.days or 14)
    rows = (
        db.query(SleepSession)
        .filter(SleepSession.start_time >= since)
        .order_by(SleepSession.start_time.asc())
        .all()
    )
    sessions = [
        {
            "date": r.start_time.date().isoformat(),
            "start_time": r.start_time.isoformat(),
            "end_time": r.end_time.isoformat(),
            "duration_minutes": r.duration_minutes,
            "quality": r.quality,
        }
        for r in rows
    ]
    history = []
    if payload.history:
        # Only keep known roles and non-empty content; cap to last 8
        for m in payload.history[-8:]:
            if m.role in ("user", "assistant") and (m.content or "").strip():
                history.append({"role": m.role, "content": m.content})
    provider, reply = coach_chat_reply(sessions, history, payload.message)
    return schemas.SleepChatResponse(provider=provider, reply=reply)
