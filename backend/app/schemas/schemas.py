"""Pydantic schemas for API I/O and structured Ollama LLM outputs."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


# --- Auth ---
class LoginRequest(BaseModel):
    email: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict[str, Any]


# --- Resume & Profile ---
class ExperienceItem(BaseModel):
    title: str = ""
    company: str = ""
    duration: str = ""
    start_year: Optional[int] = None
    end_year: Optional[int] = None
    highlights: list[str] = Field(default_factory=list)


class EducationItem(BaseModel):
    degree: str = ""
    institution: str = ""
    year: Optional[int] = None
    field: str = ""


class ProjectItem(BaseModel):
    name: str = ""
    description: str = ""
    technologies: list[str] = Field(default_factory=list)
    url: str = ""


class ResumeProfileUpdate(BaseModel):
    full_name: Optional[str] = None
    headline: Optional[str] = None
    summary: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    location: Optional[str] = None
    linkedin_url: Optional[str] = None
    github_url: Optional[str] = None
    portfolio_url: Optional[str] = None
    skills: Optional[list[str]] = None
    experience: Optional[list[dict[str, Any]]] = None
    education: Optional[list[dict[str, Any]]] = None
    projects: Optional[list[dict[str, Any]]] = None
    certifications: Optional[list[str]] = None
    achievements: Optional[list[str]] = None
    languages: Optional[list[str]] = None
    total_experience_years: Optional[float] = None
    seniority_level: Optional[str] = None
    career_track: Optional[str] = None


class ResumeMetaUpdate(BaseModel):
    label: Optional[str] = None
    career_track: Optional[str] = None
    is_default: Optional[bool] = None


class MasterProfileUpdate(BaseModel):
    full_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    current_country: Optional[str] = None
    current_city: Optional[str] = None
    timezone: Optional[str] = None
    work_authorization: Optional[str] = None
    willing_to_relocate: Optional[bool] = None
    remote_only: Optional[bool] = None
    expected_salary_min_usd: Optional[float] = None
    expected_salary_max_usd: Optional[float] = None
    expected_hourly_rate_usd: Optional[float] = None
    notice_period_days: Optional[int] = None
    linkedin_url: Optional[str] = None
    github_url: Optional[str] = None
    portfolio_url: Optional[str] = None
    languages: Optional[list[str]] = None
    verified_skills: Optional[list[str]] = None
    verified_education: Optional[list[dict[str, Any]]] = None
    verified_experience: Optional[list[dict[str, Any]]] = None
    verified_certifications: Optional[list[str]] = None
    approved_qa_bank: Optional[dict[str, Any]] = None
    bio: Optional[str] = None


# --- Jobs & Manual Import ---
class ManualJobImport(BaseModel):
    platform: str = "manual_import"
    source_url: str = ""
    company: str
    title: str
    description: str
    location_raw: str = "Remote - Worldwide"
    employment_type: str = "full_time"
    is_freelance: bool = False
    salary_raw: str = ""
    budget_raw: str = ""
    skills_required: list[str] = Field(default_factory=list)
    education_required: str = ""
    seniority: str = "unknown"
    language_required: str = "English"
    is_sample: bool = False


# --- Applications ---
class ApplicationCreate(BaseModel):
    job_id: int
    resume_id: Optional[int] = None
    notes: str = ""


class ApplicationUpdate(BaseModel):
    status: Optional[str] = None
    resume_id: Optional[int] = None
    cover_letter: Optional[str] = None
    proposal_intro: Optional[str] = None
    proposal_text: Optional[str] = None
    rate_recommendation: Optional[str] = None
    recruiter_contact: Optional[str] = None
    notes: Optional[str] = None
    follow_up_date: Optional[datetime] = None


class GenerateDocRequest(BaseModel):
    job_id: int
    resume_id: Optional[int] = None
    doc_type: str = "cover_letter"  # cover_letter, proposal, qa_answer
    custom_instructions: str = ""
    questions: list[str] = Field(default_factory=list)


# --- Ollama & Automation ---
class OllamaConfigUpdate(BaseModel):
    ollama_base_url: str
    ollama_model: str = ""
    ollama_api_key: Optional[str] = None
    clear_api_key: bool = False
    ollama_temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    ollama_num_ctx: int = Field(default=8192, ge=512, le=131072)
    ollama_timeout_seconds: int = Field(default=120, ge=10, le=600)


class AutomationSettingsUpdate(BaseModel):
    global_mode: Optional[str] = None
    emergency_stop: Optional[bool] = None
    scheduler_enabled: Optional[bool] = None
    schedule_interval_hours: Optional[int] = None
    threshold_excellent: Optional[float] = None
    threshold_strong: Optional[float] = None
    threshold_review: Optional[float] = None
    manual_alert_min_score: Optional[float] = None
    min_auto_apply_score: Optional[float] = None
    max_daily_applications: Optional[int] = None
    weight_skills: Optional[float] = None
    weight_experience: Optional[float] = None
    weight_location: Optional[float] = None
    weight_education: Optional[float] = None
    weight_salary: Optional[float] = None
    weight_employment_type: Optional[float] = None
    allow_paid_credits: Optional[bool] = None
    require_approval_for_legal: Optional[bool] = None
    require_approval_for_freelance: Optional[bool] = None
    auto_generate_cover_letter: Optional[bool] = None
    smtp_enabled: Optional[bool] = None
    smtp_host: Optional[str] = None
    smtp_port: Optional[int] = None
    smtp_username: Optional[str] = None
    smtp_password: Optional[str] = None
    smtp_from_email: Optional[str] = None
    smtp_to_email: Optional[str] = None


class PlatformUpdate(BaseModel):
    enabled: Optional[bool] = None
    mode_override: Optional[str] = None
    rate_limit_per_hour: Optional[int] = None
    notes: Optional[str] = None
    credentials: Optional[dict[str, Any]] = None


# --- Structured LLM Outputs (Pydantic validated) ---
class ResumeExtractionLLM(BaseModel):
    model_config = ConfigDict(extra="ignore")
    full_name: str = ""
    headline: str = ""
    summary: str = ""
    email: str = ""
    phone: str = ""
    location: str = ""
    career_track: str = "General"
    seniority_level: str = "entry"
    total_experience_years: float = 0.0
    skills: list[str] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    achievements: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)
    remote_categories: list[str] = Field(default_factory=list)
    freelance_services: list[str] = Field(default_factory=list)
    skill_recommendations: list[str] = Field(default_factory=list)


class JobAnalysisLLM(BaseModel):
    model_config = ConfigDict(extra="ignore")
    category: str = "General"
    seniority: str = "unknown"
    employment_type: str = "full_time"
    skills_required: list[str] = Field(default_factory=list)
    education_required: str = ""
    summary: str = ""


class CoverLetterLLM(BaseModel):
    model_config = ConfigDict(extra="ignore")
    subject: str = ""
    cover_letter: str = ""
    key_highlights_used: list[str] = Field(default_factory=list)


class FreelanceProposalLLM(BaseModel):
    model_config = ConfigDict(extra="ignore")
    introduction: str = ""
    proposal: str = ""
    deliverables: list[str] = Field(default_factory=list)
    estimated_timeline: str = ""
    rate_recommendation: str = ""


class QuestionAnswersLLM(BaseModel):
    model_config = ConfigDict(extra="ignore")
    answers: dict[str, str] = Field(default_factory=dict)
    needs_manual_review: list[str] = Field(default_factory=list)
