from datetime import datetime
from typing import List, Optional, Dict, Any
from pydantic import BaseModel


class Range(BaseModel):
    min: float
    max: float
    unit: Optional[str] = None


class TestResultCreate(BaseModel):
    test_name: str
    value: float
    unit: Optional[str]


class TestResultRead(BaseModel):
    id: int
    test_name: str
    value: float
    unit: Optional[str]
    reference_range_min: Optional[float]
    reference_range_max: Optional[float]
    status: str

    class Config:
        from_attributes = True


class TestSessionRead(BaseModel):
    id: int
    upload_date: datetime
    file_name: Optional[str]
    results: Optional[List[TestResultRead]]

    class Config:
        from_attributes = True


class AnalyzeResponse(BaseModel):
    session: TestSessionRead


class TrendPoint(BaseModel):
    timestamp: datetime
    value: float
    status: str


class TrendsResponse(BaseModel):
    test_name: str
    unit: Optional[str]
    points: List[TrendPoint]


class ComparisonItem(BaseModel):
    test_name: str
    unit: Optional[str]
    latest_value: float
    previous_value: Optional[float]
    delta: Optional[float]
    direction: Optional[str]
    status: str


class ComparisonResponse(BaseModel):
    latest_session_id: int
    previous_session_id: Optional[int]
    items: List[ComparisonItem]


class StatsResponse(BaseModel):
    sessions_count: int
    results_count: int
    normal_count: int
    high_count: int
    low_count: int
    distinct_tests: int
    last_session_at: Optional[datetime]


# Sleep tracking schemas
class SleepSessionBase(BaseModel):
    start_time: datetime
    end_time: datetime
    quality: Optional[int] = None
    notes: Optional[str] = None
    tz_offset_minutes: Optional[int] = None


class SleepSessionCreate(SleepSessionBase):
    pass


class SleepSessionUpdate(BaseModel):
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    quality: Optional[int] = None
    notes: Optional[str] = None
    tz_offset_minutes: Optional[int] = None


class SleepSessionRead(BaseModel):
    id: int
    start_time: datetime
    end_time: datetime
    duration_minutes: int
    quality: Optional[int]
    notes: Optional[str]
    tz_offset_minutes: Optional[int]

    class Config:
        from_attributes = True


class SleepStatsResponse(BaseModel):
    avg_duration_minutes: float
    median_duration_minutes: float
    nights: int
    streak_current: int
    streak_best: int


# Sleep chat
class ChatMessage(BaseModel):
    role: str  # 'user' or 'assistant'
    content: str


class SleepChatRequest(BaseModel):
    message: str
    days: int = 14
    history: Optional[List[ChatMessage]] = None


class SleepChatResponse(BaseModel):
    provider: str
    reply: str
