from sqlalchemy import Column, Integer, String, Float, DateTime, ForeignKey, Text
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import relationship
from datetime import datetime

Base = declarative_base()

class TestSession(Base):
    __tablename__ = "test_sessions"
    
    id = Column(Integer, primary_key=True, index=True)
    upload_date = Column(DateTime, default=datetime.utcnow)
    file_name = Column(String)
    results = relationship("TestResult", back_populates="session")

class TestResult(Base):
    __tablename__ = "test_results"
    
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("test_sessions.id"))
    test_name = Column(String, index=True)
    value = Column(Float)
    unit = Column(String)
    reference_range_min = Column(Float)
    reference_range_max = Column(Float)
    status = Column(String)  # Normal/High/Low
    session = relationship("TestSession", back_populates="results")


class SleepSession(Base):
    __tablename__ = "sleep_sessions"

    id = Column(Integer, primary_key=True, index=True)
    # Store as UTC datetimes; serialize to ISO8601 in API
    start_time = Column(DateTime, nullable=False)
    end_time = Column(DateTime, nullable=False)
    duration_minutes = Column(Integer, nullable=False)
    quality = Column(Integer, nullable=True)  # 1-5
    notes = Column(Text, nullable=True)
    tz_offset_minutes = Column(Integer, nullable=True)  # client offset minutes
