import os
from dotenv import load_dotenv

load_dotenv()

from sqlalchemy import create_engine, Column, Integer, String, Text, DateTime, ForeignKey, Boolean
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, relationship
from sqlalchemy.sql import func

# ---------------------------
# Database connection
# ---------------------------
DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    raise ValueError("DATABASE_URL environment variable not set. Please check your .env file.")

engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

# ---------------------------
# Models
# ---------------------------

class Job(Base):
    __tablename__ = "jobs"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String, index=True)
    location = Column(String, nullable=True)
    summary = Column(Text, nullable=True)
    responsibilities = Column(Text, nullable=True)
    requirements = Column(Text, nullable=True)
    preferred_qualifications = Column(Text, nullable=True)
    benefits = Column(Text, nullable=True)

    # Screening configuration
    is_active = Column(Boolean, default=True)
    resume_weight = Column(Integer, default=60)     # percentage
    interview_weight = Column(Integer, default=40)  # percentage
    per_question_time_limit_sec = Column(Integer, default=60)
    total_questions_limit = Column(Integer, default=6)

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    applicants = relationship("Applicant", back_populates="job")


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, index=True)
    hashed_password = Column(String)
    is_admin = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Applicant(Base):
    __tablename__ = "applicants"

    id = Column(Integer, primary_key=True, index=True)
    full_name = Column(String, nullable=False)
    email = Column(String, index=True, nullable=False)
    phone_number = Column(String, nullable=True)

    # Resume storage
    uploaded_resume_path = Column(String, nullable=True)
    resume_text = Column(Text, nullable=True)      # extracted text (optional)
    ats_evaluation = Column(Text, nullable=True)   # JSON string (optional)

    job_id = Column(Integer, ForeignKey("jobs.id"), nullable=False)
    applied_at = Column(DateTime(timezone=True), server_default=func.now())

    job = relationship("Job", back_populates="applicants")
    interviews = relationship("InterviewRecord", back_populates="applicant")


class InterviewRecord(Base):
    __tablename__ = "interview_records"

    id = Column(Integer, primary_key=True, index=True)
    applicant_id = Column(Integer, ForeignKey("applicants.id"), nullable=False)
    job_id = Column(Integer, ForeignKey("jobs.id"), nullable=False)

    interview_start_time = Column(DateTime(timezone=True), server_default=func.now())
    interview_end_time = Column(DateTime(timezone=True), nullable=True)

    raw_transcript = Column(Text, nullable=True)      # Q/A transcript
    overall_summary = Column(Text, nullable=True)     # human-friendly summary
    feedback_details = Column(Text, nullable=True)    # JSON string (resume score, interview score, verification, final score)
    is_completed = Column(Boolean, default=False)

    # Final screening score (0-100)
    score = Column(Integer, nullable=True)

    applicant = relationship("Applicant", back_populates="interviews")
    job = relationship("Job")
