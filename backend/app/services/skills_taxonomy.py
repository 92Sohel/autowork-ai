"""Multi-domain skills taxonomy, career tracks, remote job categories, and freelance service mappings."""
from __future__ import annotations

import re

# Domain -> canonical skills (lowercase matching with word boundaries)
TRACK_SKILLS: dict[str, list[str]] = {
    "AI & Machine Learning Engineering": [
        "python", "pytorch", "tensorflow", "scikit-learn", "machine learning", "deep learning",
        "nlp", "natural language processing", "llm", "llms", "large language models", "rag",
        "langchain", "langgraph", "llamaindex", "ollama", "huggingface", "transformers",
        "openai", "anthropic", "prompt engineering", "fine-tuning", "lora", "vector database",
        "chromadb", "pinecone", "faiss", "qdrant", "embeddings", "computer vision", "opencv",
        "mlops", "mlflow", "wandb", "cuda", "ai agents", "agentic ai", "crewai", "autogen",
        "fastapi", "numpy", "pandas", "matplotlib", "jupyter", "gradio", "streamlit",
    ],
    "Software & Full-Stack Engineering": [
        "javascript", "typescript", "react", "next.js", "vue", "angular", "node.js", "express",
        "html", "css", "tailwind", "tailwindcss", "python", "django", "flask", "fastapi",
        "java", "spring boot", "go", "golang", "rust", "c++", "c#", ".net", "php", "laravel",
        "ruby", "rails", "sql", "postgresql", "mysql", "mongodb", "redis", "graphql", "rest api",
        "docker", "kubernetes", "aws", "gcp", "azure", "terraform", "ci/cd", "github actions",
        "git", "linux", "microservices", "websockets", "playwright", "selenium", "pytest",
        "jest", "cypress", "vite", "webpack",
    ],
    "Data Science & Analytics": [
        "sql", "python", "r", "excel", "power bi", "tableau", "looker", "pandas", "numpy",
        "statistics", "a/b testing", "data visualization", "etl", "dbt", "airflow", "spark",
        "snowflake", "bigquery", "data warehouse", "data modeling", "google analytics",
        "forecasting", "regression", "time series", "data cleaning", "dashboard",
    ],
    "KYC, AML & Financial Compliance": [
        "kyc", "aml", "anti-money laundering", "cdd", "edd", "enhanced due diligence",
        "customer due diligence", "sanctions screening", "ofac", "pep", "adverse media",
        "transaction monitoring", "sar", "suspicious activity report", "str", "fincen",
        "fatf", "bsa", "gdpr", "compliance", "risk assessment", "fraud investigation",
        "financial crime", "fincrime", "regulatory compliance", "audit", "due diligence",
        "onboarding", "beneficial ownership", "ubo", "lexisnexis", "refinitiv", "world-check",
        "dow jones", "complyadvantage", "actimize", "mantas", "chainalysis", "elliptic",
        "case management", "escalation", "qa review", "quality assurance", "policy",
    ],
    "Operations & Business Support": [
        "operations", "business operations", "project management", "process improvement",
        "sop", "standard operating procedures", "vendor management", "stakeholder management",
        "excel", "google sheets", "notion", "airtable", "jira", "asana", "trello", "slack",
        "zendesk", "freshdesk", "intercom", "salesforce", "hubspot", "crm", "customer support",
        "customer success", "client onboarding", "data entry", "back office", "scheduling",
        "reporting", "kpi", "sla", "documentation", "workflow automation", "zapier", "make",
        "n8n", "email management", "virtual assistant", "administration", "coordination",
    ],
    "QA, Testing & AI Evaluation": [
        "qa", "quality assurance", "manual testing", "automated testing", "software testing",
        "regression testing", "smoke testing", "api testing", "postman", "playwright",
        "selenium", "cypress", "bug tracking", "jira", "test cases", "test plans",
        "data annotation", "data labeling", "data labelling", "rlhf", "ai training",
        "ai evaluation", "red teaming", "prompt evaluation", "rubric", "content moderation",
        "transcription", "linguistics", "fact checking", "search evaluation", "ad rating",
    ],
    "Product, Design & Content": [
        "product management", "roadmap", "user research", "wireframing", "figma", "ui/ux",
        "prototyping", "agile", "scrum", "kanban", "copywriting", "technical writing",
        "content writing", "seo", "editing", "proofreading", "blogging", "social media",
        "marketing", "email marketing", "canva", "photoshop", "video editing",
    ],
}

# Build flat lookup preserving nice display capitalization
ALL_SKILLS_CANONICAL: dict[str, str] = {}
DISPLAY_OVERRIDES = {
    "kyc": "KYC", "aml": "AML", "cdd": "CDD", "edd": "EDD", "ofac": "OFAC", "pep": "PEP",
    "sar": "SAR", "str": "STR", "fincen": "FinCEN", "fatf": "FATF", "bsa": "BSA",
    "gdpr": "GDPR", "ubo": "UBO", "sql": "SQL", "aws": "AWS", "gcp": "GCP", "nlp": "NLP",
    "llm": "LLM", "llms": "LLMs", "rag": "RAG", "lora": "LoRA", "mlops": "MLOps",
    "api": "API", "rest api": "REST API", "graphql": "GraphQL", "ci/cd": "CI/CD",
    "qa": "QA", "qa review": "QA Review", "sop": "SOP", "kpi": "KPI", "sla": "SLA",
    "crm": "CRM", "rlhf": "RLHF", "ui/ux": "UI/UX", "seo": "SEO", "etl": "ETL",
    "dbt": "dbt", "html": "HTML", "css": "CSS", "php": "PHP", "c++": "C++", "c#": "C#",
    ".net": ".NET", "node.js": "Node.js", "next.js": "Next.js", "fastapi": "FastAPI",
    "pytorch": "PyTorch", "tensorflow": "TensorFlow", "langchain": "LangChain",
    "langgraph": "LangGraph", "llamaindex": "LlamaIndex", "huggingface": "HuggingFace",
    "github actions": "GitHub Actions", "postgresql": "PostgreSQL", "mysql": "MySQL",
    "mongodb": "MongoDB", "power bi": "Power BI", "openai": "OpenAI", "n8n": "n8n",
    "lexisnexis": "LexisNexis", "world-check": "World-Check", "complyadvantage": "ComplyAdvantage",
    "a/b testing": "A/B Testing", "ai agents": "AI Agents", "agentic ai": "Agentic AI",
    "ai training": "AI Training", "ai evaluation": "AI Evaluation",
}

for _track, _skills in TRACK_SKILLS.items():
    for _sk in _skills:
        ALL_SKILLS_CANONICAL[_sk] = DISPLAY_OVERRIDES.get(_sk, _sk.title())

TRACK_REMOTE_CATEGORIES: dict[str, list[str]] = {
    "AI & Machine Learning Engineering": [
        "AI / ML Engineer", "LLM / Agentic AI Developer", "Python Backend / AI Engineer",
        "AI Evaluation & RLHF Specialist", "Applied NLP Engineer", "Prompt Engineer",
    ],
    "Software & Full-Stack Engineering": [
        "Full-Stack Software Engineer", "Backend Developer", "Frontend React/TypeScript Developer",
        "Automation / QA Engineer", "DevOps / Cloud Engineer", "API Integration Developer",
    ],
    "Data Science & Analytics": [
        "Data Analyst", "BI / Reporting Analyst", "Data Scientist", "Analytics Engineer",
        "SQL / ETL Developer", "Paid Research Analyst",
    ],
    "KYC, AML & Financial Compliance": [
        "KYC Analyst (Remote)", "AML / Transaction Monitoring Analyst",
        "EDD / Financial Crime Investigator", "Sanctions Screening Specialist",
        "Compliance QA Reviewer", "Customer Due Diligence Specialist",
    ],
    "Operations & Business Support": [
        "Business Operations Associate", "Remote Executive / Virtual Assistant",
        "Customer Onboarding Specialist", "Project Coordinator",
        "Workflow Automation Specialist", "Customer Support Specialist",
    ],
    "QA, Testing & AI Evaluation": [
        "QA / Software Tester", "AI Data Trainer / Evaluator", "Data Annotation Specialist",
        "Search Quality Rater", "Red Teaming Contributor", "Usability Tester",
    ],
    "Product, Design & Content": [
        "Technical Writer", "Product Analyst", "UI/UX Designer", "Content / SEO Writer",
    ],
}

TRACK_FREELANCE_SERVICES: dict[str, list[str]] = {
    "AI & Machine Learning Engineering": [
        "Custom RAG Chatbot & Document Q&A Build", "AI Agent Workflow Automation (Ollama / LangGraph)",
        "Python Data & LLM Evaluation Pipeline", "Prompt Optimization & Model Benchmarking",
    ],
    "Software & Full-Stack Engineering": [
        "Full-Stack MVP Web App (FastAPI + React)", "REST API & Webhook Integration",
        "Browser Automation & QA Test Suite (Playwright)", "Bug Fixing & Performance Audits",
    ],
    "Data Science & Analytics": [
        "Executive Power BI / Tableau Dashboard", "SQL Query Optimization & ETL Scripts",
        "Automated Excel / Python Reporting Pipelines", "Market & Survey Data Analysis",
    ],
    "KYC, AML & Financial Compliance": [
        "KYC/AML Policy & SOP Drafting", "CDD/EDD Case File Quality Review",
        "Compliance Risk Matrix & Screening Audit", "Fintech Onboarding Workflow Design",
    ],
    "Operations & Business Support": [
        "SOP Documentation & Notion Workspace Setup", "CRM Hygiene & Automation (Zapier/Make/n8n)",
        "Vendor & Back-Office Operations Support", "KPI Tracking Dashboards & Weekly Reporting",
    ],
    "QA, Testing & AI Evaluation": [
        "Exploratory Web/Mobile QA Testing", "AI Output Grading & Rubric Design",
        "Automated E2E Regression Suite Setup", "Structured Dataset Annotation & QA",
    ],
    "Product, Design & Content": [
        "Technical Documentation & API Guides", "SEO Research & Long-Form Articles",
        "Product Specs, PRDs & Wireframe Reviews",
    ],
}

TRACK_SKILL_RECOMMENDATIONS: dict[str, list[tuple[str, str]]] = {
    "AI & Machine Learning Engineering": [
        ("Docker", "Add containerized FastAPI + Ollama deployment project for remote cloud roles."),
        ("Playwright", "Combine browser automation with LLMs for high-demand agentic workflows."),
        ("RAG", "Build a verifiable citation-grounded RAG portfolio repo with eval metrics."),
        ("MLOps", "Learn evaluation harnesses (promptfoo/MLflow) to stand out for senior AI roles."),
    ],
    "Software & Full-Stack Engineering": [
        ("TypeScript", "Pairs directly with React for higher-paying worldwide remote engineering roles."),
        ("PostgreSQL", "Production schema design and indexing are heavily tested in remote interviews."),
        ("Docker", "Essential for async remote teams using CI/CD and containerized services."),
        ("Playwright", "High-demand automated testing skill across both FTE and freelance gigs."),
    ],
    "Data Science & Analytics": [
        ("dbt", "Modern remote analytics teams widely require dbt + SQL modeling experience."),
        ("Power BI", "Strong freelance demand for interactive executive dashboards."),
        ("Airflow", "Adds production pipeline credibility for higher-tier analytics roles."),
    ],
    "KYC, AML & Financial Compliance": [
        ("Chainalysis", "Crypto/Web3 AML familiarity unlocks significantly higher-paying global remote roles."),
        ("SQL", "Helps automate transaction monitoring analysis and ad-hoc compliance reporting."),
        ("Excel", "Advanced pivot tables, XLOOKUP, and macros speed up QA/alert backlogs."),
        ("FATF", "Highlight explicit familiarity with FATF/OFAC/EU AMLD frameworks in applications."),
    ],
    "Operations & Business Support": [
        ("n8n", "No-code/low-code automation turns ops roles into high-leverage remote consulting."),
        ("SQL", "Self-serve analytics separates top operations associates from general admins."),
        ("Airtable", "Popular across remote-first startups for lightweight internal operations apps."),
    ],
    "QA, Testing & AI Evaluation": [
        ("Playwright", "Upgrades manual QA into higher-paid test automation engineering."),
        ("Python", "Unlocks coding-based AI evaluation & rubric tasks with higher hourly rates."),
        ("Postman", "API testing is frequently requested on uTest, Upwork, and remote QA roles."),
    ],
    "Product, Design & Content": [
        ("Figma", "Interactive prototyping boosts remote product and UX contract competitiveness."),
        ("SQL", "Data-literate PMs and writers command stronger remote compensation."),
    ],
}


def extract_skills_from_text(text: str) -> list[str]:
    """Deterministically detect canonical skills appearing verbatim in text."""
    if not text:
        return []
    low = text.lower()
    found: dict[str, str] = {}
    for key, display in ALL_SKILLS_CANONICAL.items():
        pattern = r"(?<![A-Za-z0-9])" + re.escape(key) + r"(?![A-Za-z0-9])"
        if re.search(pattern, low):
            found[key] = display
    return sorted(found.values(), key=lambda s: s.lower())


def classify_career_track(skills: list[str], text: str = "") -> tuple[str, dict[str, int]]:
    """Score every career track against skills + text hints and pick the primary specialization."""
    skill_set = {s.lower() for s in skills}
    low_text = (text or "").lower()
    scores: dict[str, int] = {}
    for track, track_skills in TRACK_SKILLS.items():
        score = sum(3 for sk in track_skills if sk in skill_set)
        # Mild weight for explicit title keywords
        keywords = re.findall(r"[a-z]{3,}", track.lower())
        for kw in keywords:
            if kw in {"and", "the", "for", "support"}:
                continue
            if re.search(r"\b" + re.escape(kw) + r"\b", low_text[:600]):
                score += 2
        scores[track] = score
    best = max(scores, key=lambda t: scores[t]) if scores else "Operations & Business Support"
    if scores.get(best, 0) == 0:
        return "General Remote Professional", scores
    return best, scores


def build_recommendations(track: str, existing_skills: list[str]) -> list[str]:
    existing_low = {s.lower() for s in existing_skills}
    recs: list[str] = []
    for skill, reason in TRACK_SKILL_RECOMMENDATIONS.get(track, []):
        if skill.lower() not in existing_low:
            recs.append(f"Consider adding {skill}: {reason}")
    if not recs:
        recs.append(
            f"Build one verifiable remote portfolio artifact highlighting measurable outcomes in {track}."
        )
    return recs[:5]
