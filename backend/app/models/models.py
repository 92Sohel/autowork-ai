"""SQLAlchemy ORM models for AutoWork AI."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), default="Candidate")
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class Resume(Base):
    __tablename__ = "resumes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    stored_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    file_ext: Mapped[str] = mapped_column(String(20), nullable=False)
    file_hash: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    raw_text: Mapped[str] = mapped_column(Text, default="")
    career_track: Mapped[str] = mapped_column(String(120), default="General")
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    is_sample: Mapped[bool] = mapped_column(Boolean, default=False)
    extraction_status: Mapped[str] = mapped_column(String(50), default="pending")  # pending, extracted, partial, failed
    extraction_method: Mapped[str] = mapped_column(String(60), default="deterministic")  # deterministic, ollama_enriched
    extraction_warnings: Mapped[list[Any]] = mapped_column(JSON, default=list)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    profile: Mapped[Optional["ResumeProfile"]] = relationship(
        "ResumeProfile", back_populates="resume", uselist=False, cascade="all, delete-orphan"
    )
    matches: Mapped[list["JobMatch"]] = relationship(
        "JobMatch", back_populates="best_resume", foreign_keys="JobMatch.best_resume_id"
    )


class ResumeProfile(Base):
    __tablename__ = "resume_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    resume_id: Mapped[int] = mapped_column(ForeignKey("resumes.id", ondelete="CASCADE"), unique=True, nullable=False)

    full_name: Mapped[str] = mapped_column(String(255), default="")
    headline: Mapped[str] = mapped_column(String(300), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    email: Mapped[str] = mapped_column(String(255), default="")
    phone: Mapped[str] = mapped_column(String(80), default="")
    location: Mapped[str] = mapped_column(String(255), default="")
    linkedin_url: Mapped[str] = mapped_column(String(512), default="")
    github_url: Mapped[str] = mapped_column(String(512), default="")
    portfolio_url: Mapped[str] = mapped_column(String(512), default="")

    skills: Mapped[list[Any]] = mapped_column(JSON, default=list)
    experience: Mapped[list[Any]] = mapped_column(JSON, default=list)
    education: Mapped[list[Any]] = mapped_column(JSON, default=list)
    projects: Mapped[list[Any]] = mapped_column(JSON, default=list)
    certifications: Mapped[list[Any]] = mapped_column(JSON, default=list)
    achievements: Mapped[list[Any]] = mapped_column(JSON, default=list)
    languages: Mapped[list[Any]] = mapped_column(JSON, default=list)

    total_experience_years: Mapped[float] = mapped_column(Float, default=0.0)
    seniority_level: Mapped[str] = mapped_column(String(50), default="entry")  # intern, entry, mid, senior, lead
    career_track: Mapped[str] = mapped_column(String(120), default="General")
    remote_categories: Mapped[list[Any]] = mapped_column(JSON, default=list)
    freelance_services: Mapped[list[Any]] = mapped_column(JSON, default=list)
    skill_recommendations: Mapped[list[Any]] = mapped_column(JSON, default=list)
    verified_fields: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    manually_edited: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    resume: Mapped["Resume"] = relationship("Resume", back_populates="profile")


class ProfileConflict(Base):
    __tablename__ = "profile_conflicts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    field_name: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    severity: Mapped[str] = mapped_column(String(20), default="warning")  # info, warning, critical
    resume_a_id: Mapped[int] = mapped_column(ForeignKey("resumes.id", ondelete="CASCADE"), nullable=False)
    resume_a_label: Mapped[str] = mapped_column(String(200), default="")
    value_a: Mapped[str] = mapped_column(Text, default="")
    resume_b_id: Mapped[int] = mapped_column(ForeignKey("resumes.id", ondelete="CASCADE"), nullable=False)
    resume_b_label: Mapped[str] = mapped_column(String(200), default="")
    value_b: Mapped[str] = mapped_column(Text, default="")
    description: Mapped[str] = mapped_column(Text, default="")
    resolved: Mapped[bool] = mapped_column(Boolean, default=False)
    resolution_note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class MasterProfile(Base):
    __tablename__ = "master_profile"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    full_name: Mapped[str] = mapped_column(String(255), default="")
    email: Mapped[str] = mapped_column(String(255), default="")
    phone: Mapped[str] = mapped_column(String(80), default="")
    current_country: Mapped[str] = mapped_column(String(100), default="India")
    current_city: Mapped[str] = mapped_column(String(120), default="")
    timezone: Mapped[str] = mapped_column(String(80), default="Asia/Kolkata")
    work_authorization: Mapped[str] = mapped_column(String(255), default="Authorized to work remotely from India")
    willing_to_relocate: Mapped[bool] = mapped_column(Boolean, default=False)
    remote_only: Mapped[bool] = mapped_column(Boolean, default=True)
    expected_salary_min_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    expected_salary_max_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    expected_hourly_rate_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    notice_period_days: Mapped[int] = mapped_column(Integer, default=30)
    linkedin_url: Mapped[str] = mapped_column(String(512), default="")
    github_url: Mapped[str] = mapped_column(String(512), default="")
    portfolio_url: Mapped[str] = mapped_column(String(512), default="")
    languages: Mapped[list[Any]] = mapped_column(JSON, default=lambda: ["English"])
    verified_skills: Mapped[list[Any]] = mapped_column(JSON, default=list)
    verified_education: Mapped[list[Any]] = mapped_column(JSON, default=list)
    verified_experience: Mapped[list[Any]] = mapped_column(JSON, default=list)
    verified_certifications: Mapped[list[Any]] = mapped_column(JSON, default=list)
    approved_qa_bank: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    bio: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class PlatformIntegration(Base):
    __tablename__ = "platform_integrations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    slug: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    category: Mapped[str] = mapped_column(String(60), index=True, nullable=False)  # general, remote, freelance, ai_task
    base_url: Mapped[str] = mapped_column(String(512), default="")
    integration_status: Mapped[str] = mapped_column(String(40), default="manual_only")
    # working_api, working_rss, partial_browser, manual_only, disabled
    discovery_method: Mapped[str] = mapped_column(String(40), default="manual")
    supports_auto_apply: Mapped[bool] = mapped_column(Boolean, default=False)
    requires_auth: Mapped[bool] = mapped_column(Boolean, default=True)
    has_paid_credits: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    mode_override: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)  # null=inherit, discovery, preparation, autonomous
    rate_limit_per_hour: Mapped[int] = mapped_column(Integer, default=20)
    last_sync_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_sync_status: Mapped[str] = mapped_column(String(40), default="never")
    last_sync_count: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str] = mapped_column(Text, default="")
    encrypted_credentials: Mapped[str] = mapped_column(Text, default="")
    notes: Mapped[str] = mapped_column(Text, default="")


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (UniqueConstraint("platform", "external_id", name="uq_job_platform_external"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    platform: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    duplicate_of_id: Mapped[Optional[int]] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True)

    source_url: Mapped[str] = mapped_column(String(1024), default="")
    direct_application_url: Mapped[str] = mapped_column(String(1024), default="")
    company: Mapped[str] = mapped_column(String(255), index=True, default="Unknown")
    title: Mapped[str] = mapped_column(String(300), index=True, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    employment_type: Mapped[str] = mapped_column(String(60), default="full_time")
    # full_time, part_time, freelance, contract, internship, ai_task, annotation, testing, research
    is_freelance: Mapped[bool] = mapped_column(Boolean, default=False)
    category: Mapped[str] = mapped_column(String(120), default="General")

    # 18-status Opportunity Preservation Lifecycle (NEVER discard a discovered job!)
    opportunity_status: Mapped[str] = mapped_column(String(50), index=True, default="DISCOVERED")

    remote_status: Mapped[str] = mapped_column(String(40), index=True, default="unknown")
    # remote, hybrid, onsite, unknown
    location_raw: Mapped[str] = mapped_column(String(500), default="")
    india_eligible: Mapped[bool] = mapped_column(Boolean, index=True, default=False)
    eligibility_tier: Mapped[str] = mapped_column(String(40), default="unknown")
    # worldwide, india, apac, restricted_other, unknown
    eligibility_reason: Mapped[str] = mapped_column(Text, default="")
    eligibility_flagged_for_review: Mapped[bool] = mapped_column(Boolean, default=False)
    countries_eligible: Mapped[list[Any]] = mapped_column(JSON, default=list)
    geographic_restrictions: Mapped[list[Any]] = mapped_column(JSON, default=list)
    timezone_requirements: Mapped[str] = mapped_column(String(255), default="")
    work_auth_requirements: Mapped[str] = mapped_column(String(255), default="")
    manual_action_required: Mapped[str] = mapped_column(Text, default="")
    failure_reason: Mapped[str] = mapped_column(Text, default="")
    manual_alert_sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    salary_min: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    salary_max: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    salary_currency: Mapped[str] = mapped_column(String(16), default="USD")
    salary_raw: Mapped[str] = mapped_column(String(255), default="")
    budget_raw: Mapped[str] = mapped_column(String(255), default="")

    skills_required: Mapped[list[Any]] = mapped_column(JSON, default=list)
    education_required: Mapped[str] = mapped_column(String(255), default="")
    seniority: Mapped[str] = mapped_column(String(60), default="unknown")
    language_required: Mapped[str] = mapped_column(String(120), default="English")

    posted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    deadline_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    is_expired: Mapped[bool] = mapped_column(Boolean, default=False)
    is_sample: Mapped[bool] = mapped_column(Boolean, index=True, default=False)
    injection_warning: Mapped[bool] = mapped_column(Boolean, default=False)
    raw_payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    match: Mapped[Optional["JobMatch"]] = relationship(
        "JobMatch", back_populates="job", uselist=False, cascade="all, delete-orphan"
    )
    applications: Mapped[list["Application"]] = relationship(
        "Application", back_populates="job", cascade="all, delete-orphan"
    )


class JobMatch(Base):
    __tablename__ = "job_matches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), unique=True, nullable=False)
    best_resume_id: Mapped[Optional[int]] = mapped_column(ForeignKey("resumes.id", ondelete="SET NULL"), nullable=True)

    overall_score: Mapped[float] = mapped_column(Float, index=True, default=0.0)
    category: Mapped[str] = mapped_column(String(30), index=True, default="reject")
    # excellent, strong, manual_review, reject
    # Independent Authenticity Score (NEVER conflated with Match Score)
    authenticity_score: Mapped[float] = mapped_column(Float, index=True, default=50.0)
    authenticity_status: Mapped[str] = mapped_column(String(50), default="AUTHENTICITY_CHECK_PENDING")
    # VERIFIED, ADDITIONAL_VERIFICATION_REQUIRED, SUSPICIOUS
    authenticity_breakdown: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    authenticity_reasons: Mapped[list[Any]] = mapped_column(JSON, default=list)
    hard_rejected: Mapped[bool] = mapped_column(Boolean, index=True, default=False)
    rejection_reasons: Mapped[list[Any]] = mapped_column(JSON, default=list)
    score_breakdown: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    resume_scores: Mapped[list[Any]] = mapped_column(JSON, default=list)
    matched_skills: Mapped[list[Any]] = mapped_column(JSON, default=list)
    missing_skills: Mapped[list[Any]] = mapped_column(JSON, default=list)
    relevant_experience: Mapped[list[Any]] = mapped_column(JSON, default=list)
    reasons: Mapped[list[Any]] = mapped_column(JSON, default=list)
    recommended_strategy: Mapped[str] = mapped_column(Text, default="")
    evaluation_mode: Mapped[str] = mapped_column(String(40), default="deterministic")
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    job: Mapped["Job"] = relationship("Job", back_populates="match")
    best_resume: Mapped[Optional["Resume"]] = relationship(
        "Resume", back_populates="matches", foreign_keys=[best_resume_id]
    )


class Application(Base):
    __tablename__ = "applications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True, nullable=False)
    resume_id: Mapped[Optional[int]] = mapped_column(ForeignKey("resumes.id", ondelete="SET NULL"), nullable=True)

    status: Mapped[str] = mapped_column(String(40), index=True, default="discovered")
    # discovered, analysed, eligible, rejected, prepared, awaiting_approval,
    # submitted, application_failed, interview, assessment, offer,
    # rejected_by_employer, withdrawn
    mode_used: Mapped[str] = mapped_column(String(30), default="preparation")
    cover_letter: Mapped[str] = mapped_column(Text, default="")
    proposal_intro: Mapped[str] = mapped_column(Text, default="")
    proposal_text: Mapped[str] = mapped_column(Text, default="")
    rate_recommendation: Mapped[str] = mapped_column(String(255), default="")
    tailored_summary: Mapped[str] = mapped_column(Text, default="")
    answered_questions: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    form_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    screenshot_path: Mapped[str] = mapped_column(String(1024), default="")
    blocked_reason: Mapped[str] = mapped_column(Text, default="")
    verified_submission: Mapped[bool] = mapped_column(Boolean, default=False)
    verification_evidence: Mapped[str] = mapped_column(Text, default="")
    external_reference: Mapped[str] = mapped_column(String(255), default="")
    recruiter_contact: Mapped[str] = mapped_column(String(255), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    follow_up_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    applied_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    job: Mapped["Job"] = relationship("Job", back_populates="applications")
    resume: Mapped[Optional["Resume"]] = relationship("Resume")


class AutomationSettings(Base):
    __tablename__ = "automation_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    global_mode: Mapped[str] = mapped_column(String(30), default="autonomous")  # discovery, preparation, autonomous
    emergency_stop: Mapped[bool] = mapped_column(Boolean, default=False)
    scheduler_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    schedule_interval_hours: Mapped[int] = mapped_column(Integer, default=4)

    threshold_excellent: Mapped[float] = mapped_column(Float, default=85.0)
    threshold_strong: Mapped[float] = mapped_column(Float, default=70.0)
    threshold_review: Mapped[float] = mapped_column(Float, default=55.0)
    manual_alert_min_score: Mapped[float] = mapped_column(Float, default=50.0)
    min_auto_apply_score: Mapped[float] = mapped_column(Float, default=85.0)
    max_daily_applications: Mapped[int] = mapped_column(Integer, default=15)

    weight_skills: Mapped[float] = mapped_column(Float, default=30.0)
    weight_experience: Mapped[float] = mapped_column(Float, default=25.0)
    weight_location: Mapped[float] = mapped_column(Float, default=20.0)
    weight_education: Mapped[float] = mapped_column(Float, default=10.0)
    weight_salary: Mapped[float] = mapped_column(Float, default=10.0)
    weight_employment_type: Mapped[float] = mapped_column(Float, default=5.0)

    allow_paid_credits: Mapped[bool] = mapped_column(Boolean, default=False)
    require_approval_for_legal: Mapped[bool] = mapped_column(Boolean, default=True)
    require_approval_for_freelance: Mapped[bool] = mapped_column(Boolean, default=True)
    auto_generate_cover_letter: Mapped[bool] = mapped_column(Boolean, default=True)

    ollama_base_url: Mapped[str] = mapped_column(String(512), default="http://localhost:11434")
    ollama_model: Mapped[str] = mapped_column(String(200), default="")
    ollama_api_key_encrypted: Mapped[str] = mapped_column(Text, default="")
    ollama_temperature: Mapped[float] = mapped_column(Float, default=0.2)
    ollama_num_ctx: Mapped[int] = mapped_column(Integer, default=8192)
    ollama_timeout_seconds: Mapped[int] = mapped_column(Integer, default=120)

    # Multi-Provider Free-Tier AI Router (Gemini, Groq, OpenRouter, Mistral, Cerebras, GitHub, SambaNova, NVIDIA, Custom, Ollama)
    ai_primary_provider: Mapped[str] = mapped_column(String(60), default="gemini")
    ai_auto_fallback: Mapped[bool] = mapped_column(Boolean, default=True)
    ai_provider_configs: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    ai_provider_keys_encrypted: Mapped[str] = mapped_column(Text, default="")

    smtp_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    smtp_host: Mapped[str] = mapped_column(String(255), default="")
    smtp_port: Mapped[int] = mapped_column(Integer, default=587)
    smtp_username: Mapped[str] = mapped_column(String(255), default="")
    smtp_password_encrypted: Mapped[str] = mapped_column(Text, default="")
    smtp_from_email: Mapped[str] = mapped_column(String(255), default="")
    smtp_to_email: Mapped[str] = mapped_column(String(255), default="")

    last_successful_run_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AutomationTask(Base):
    __tablename__ = "automation_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    task_type: Mapped[str] = mapped_column(String(80), index=True, nullable=False)
    # discover_jobs, match_jobs, analyze_resume, generate_document, fill_application, retry_ai_task
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(30), index=True, default="queued")
    # queued, running, completed, failed, cancelled, paused
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    next_retry_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str] = mapped_column(Text, default="")
    result: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ActivityLog(Base):
    __tablename__ = "activity_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    level: Mapped[str] = mapped_column(String(20), index=True, default="INFO")
    module: Mapped[str] = mapped_column(String(80), index=True, default="system")
    action: Mapped[str] = mapped_column(String(120), default="")
    message: Mapped[str] = mapped_column(Text, default="")
    extra_data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, default=utcnow)


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    category: Mapped[str] = mapped_column(String(60), index=True, default="system")
    severity: Mapped[str] = mapped_column(String(20), default="info")  # info, success, warning, error
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    message: Mapped[str] = mapped_column(Text, default="")
    link: Mapped[str] = mapped_column(String(255), default="")
    is_read: Mapped[bool] = mapped_column(Boolean, index=True, default=False)
    email_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    role: Mapped[str] = mapped_column(String(20), nullable=False)  # user, assistant
    content: Mapped[str] = mapped_column(Text, nullable=False)
    provider_used: Mapped[str] = mapped_column(String(120), default="")
    action_taken: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, default=utcnow)
