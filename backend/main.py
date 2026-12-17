
import time
import logging
import uuid
import json
import os
import sqlite3
from pathlib import Path
from datetime import datetime, timezone
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from agents.planner import create_research_plan
from agents.researcher import run_researcher
from agents.verifier import run_verifier
from agents.writer import run_writer
from agents.critic import run_critic


# --------------------------------------------------
# 1. LOGGING CONFIGURATION
# --------------------------------------------------

logging.basicConfig(level=logging.INFO)

logger = logging.getLogger("researchforge")


# --------------------------------------------------
# SQLITE DATABASE
# --------------------------------------------------

# For deployment, set DATABASE_PATH to a file on the host's
# persistent disk/volume. The default is backend/data/researchforge.db.
DATABASE_PATH = Path(
    os.getenv(
        "DATABASE_PATH",
        str(Path(__file__).resolve().parent / "data" / "researchforge.db"),
    )
)


def initialize_database() -> None:
    """Create the research history table if it does not already exist."""
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(DATABASE_PATH, timeout=30) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS research_history (
                run_id TEXT PRIMARY KEY,
                topic TEXT NOT NULL,
                status TEXT NOT NULL,
                started_at TEXT NOT NULL,
                finished_at TEXT NOT NULL,
                data_json TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_research_history_started_at
            ON research_history(started_at DESC)
            """
        )


def save_research_history(record: dict) -> None:
    """Persist a complete research run, including all agent outputs."""
    initialize_database()

    run_id = record.get("run_id")
    if not run_id:
        raise ValueError("Cannot save research history without a run_id.")

    with sqlite3.connect(DATABASE_PATH, timeout=30) as connection:
        connection.execute(
            """
            INSERT OR REPLACE INTO research_history
            (run_id, topic, status, started_at, finished_at, data_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                record.get("topic", "Untitled research"),
                record.get("status", "unknown"),
                record.get("started_at", datetime.now(timezone.utc).isoformat()),
                record.get("finished_at", datetime.now(timezone.utc).isoformat()),
                json.dumps(record, ensure_ascii=False, default=str),
            ),
        )


# Ensure the database exists when the backend starts.
initialize_database()


# --------------------------------------------------
# 2. FASTAPI APPLICATION
# --------------------------------------------------

app = FastAPI(
    title="ResearchForge AI",
    description="Autonomous Multi-Agent Research Intelligence Platform",
    version="2.0.0",
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "https://researchforge-ai-five.vercel.app",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --------------------------------------------------
# 3. REQUEST MODEL
# --------------------------------------------------

class ResearchRequest(BaseModel):

    topic: str = Field(
        min_length=3,
        max_length=500,
    )

    depth: Literal[
        "quick",
        "standard",
        "deep",
    ] = "standard"

    domains: list[str] = Field(
        default_factory=list,
    )

    source_count: Literal[5, 10, 15, 30] = 10

    include_references: bool = True

    include_analysis: bool = True

    report_length: Literal[
        "short",
        "standard",
        "detailed",
    ] = "standard"


# --------------------------------------------------
# 4. HELPER FUNCTIONS
# --------------------------------------------------

def get_researcher_findings(
    researcher_result: dict,
) -> str:
    """
    Extract the research findings returned by the Researcher.
    """

    possible_keys = [
        "findings",
        "research_findings",
        "synthesis",
    ]

    for key in possible_keys:

        value = researcher_result.get(key)

        if isinstance(value, str) and value.strip():
            return value

    available_keys = list(researcher_result.keys())

    raise ValueError(
        "Researcher Agent did not return usable findings. "
        f"Available result keys: {available_keys}"
    )


def get_researcher_sources(
    researcher_result: dict,
) -> list[dict]:
    """
    Extract retrieved sources from the Researcher result.
    """

    sources = researcher_result.get("sources")

    if not isinstance(sources, list):
        raise ValueError(
            "Researcher Agent did not return a valid sources list."
        )

    return sources


def check_agent_result(
    result: dict,
    agent_name: str,
) -> None:
    """Validate the returned status from an agent."""

    if not isinstance(result, dict):
        raise RuntimeError(
            f"{agent_name} returned an invalid response."
        )

    if result.get("status") not in ("success", "partial"):
        raise RuntimeError(
            f"{agent_name} failed: "
            f"{result.get('error', result)}"
        )


# --------------------------------------------------
# 5. HOME ENDPOINT
# --------------------------------------------------

@app.get("/")
def home():

    return {
        "message": "ResearchForge AI Backend is running!",
        "status": "success",
        "version": "2.0.0",
    }


# --------------------------------------------------
# 6. HEALTH CHECK
# --------------------------------------------------

@app.get("/api/health")
def health_check():

    return {
        "status": "healthy",
        "service": "ResearchForge AI",
        "version": "2.0.0",
        "agents": [
            "Planner Agent",
            "Researcher Agent",
            "Verifier Agent",
            "Writer Agent",
            "Critic Agent",
        ],
    }


# --------------------------------------------------
# 7. RESEARCH HISTORY ENDPOINTS
# --------------------------------------------------

@app.get("/api/research/history")
def get_research_history(limit: int = 20, offset: int = 0):
    """Return recent research runs without loading their full agent payloads."""
    limit = max(1, min(limit, 100))
    offset = max(0, offset)

    with sqlite3.connect(DATABASE_PATH, timeout=30) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT
                run_id,
                topic,
                status,
                started_at,
                finished_at,
                COALESCE(json_array_length(data_json, '$.sources'), 0) AS sources_count
            FROM research_history
            ORDER BY started_at DESC
            LIMIT ? OFFSET ?
            """,
            (limit, offset),
        ).fetchall()

        total = connection.execute(
            "SELECT COUNT(*) FROM research_history"
        ).fetchone()[0]

    return {
        "status": "success",
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [dict(row) for row in rows],
    }


@app.get("/api/research/history/{run_id}")
def get_research_history_detail(run_id: str):
    """Return the complete saved response, including all five agent outputs."""
    with sqlite3.connect(DATABASE_PATH, timeout=30) as connection:
        row = connection.execute(
            "SELECT data_json FROM research_history WHERE run_id = ?",
            (run_id,),
        ).fetchone()

    if row is None:
        raise HTTPException(status_code=404, detail="Research run not found.")

    return json.loads(row[0])


@app.delete("/api/research/history/{run_id}")
def delete_research_history(run_id: str):
    """Delete one saved research run from SQLite."""
    with sqlite3.connect(DATABASE_PATH, timeout=30) as connection:
        cursor = connection.execute(
            "DELETE FROM research_history WHERE run_id = ?",
            (run_id,),
        )
        deleted = cursor.rowcount

    if deleted == 0:
        raise HTTPException(status_code=404, detail="Research run not found.")

    return {"status": "success", "message": "Research run deleted.", "run_id": run_id}


# --------------------------------------------------
# 8. PLANNER-ONLY ENDPOINT
# --------------------------------------------------

@app.post("/api/research/plan")
def generate_research_plan(
    request: ResearchRequest,
):

    start_time = time.perf_counter()
    run_id = str(uuid.uuid4())
    run_started_at = datetime.now(timezone.utc).isoformat()

    try:

        logger.info(
            "Starting %s research for topic: %s",
            request.depth,
            request.topic,
        )

        plan = create_research_plan(
            topic=request.topic,
            depth=request.depth,
            domains=request.domains,
            source_count=request.source_count,
            include_references=request.include_references,
            include_analysis=request.include_analysis,
        )

        elapsed_time = round(
            time.perf_counter() - start_time,
            2,
        )

        logger.info(
            "Planner Agent completed in %.2f seconds",
            elapsed_time,
        )

        run_finished_at = datetime.now(timezone.utc).isoformat()

        response = {
            "status": "success",
            "run_id": run_id,
            "started_at": run_started_at,
            "finished_at": run_finished_at,
            "topic": request.topic,
            "depth": request.depth,
            "domains": request.domains,
            "target_sources": request.source_count,
            "agent": "Planner Agent",
            "execution_time_seconds": elapsed_time,
            "plan": plan,
        }
        save_research_history(response)
        return response

    except Exception as error:

        elapsed_time = round(
            time.perf_counter() - start_time,
            2,
        )

        logger.exception("Planner Agent failed")

        raise HTTPException(
            status_code=500,
            detail={
                "message": "Planner Agent failed",
                "run_id": run_id,
                "started_at": run_started_at,
                "finished_at": datetime.now(timezone.utc).isoformat(),
                "error": str(error),
                "execution_time_seconds": elapsed_time,
            },
        )


# --------------------------------------------------
# 8. COMPLETE FIVE-AGENT RESEARCH WORKFLOW
# --------------------------------------------------

@app.post("/api/research/run")
def run_complete_research(
    request: ResearchRequest,
):
    """
    Execute the complete ResearchForge AI workflow.

    Planner -> Researcher -> Verifier -> Writer -> Critic
    """

    workflow_start = time.perf_counter()
    run_id = str(uuid.uuid4())
    run_started_at = datetime.now(timezone.utc).isoformat()

    completed_agents = []
    agent_metrics = {}
    agent_execution = []

    try:

        logger.info(
            "Starting complete research workflow: %s",
            request.topic,
        )

        # ------------------------------------------
        # AGENT 1: PLANNER
        # ------------------------------------------

        logger.info("Planner Agent started.")

        stage_start = time.perf_counter()

        plan = create_research_plan(
            topic=request.topic,
            depth=request.depth,
            domains=request.domains,
            source_count=request.source_count,
            include_references=request.include_references,
            include_analysis=request.include_analysis,
        )

        planner_time = round(
            time.perf_counter() - stage_start,
            2,
        )

        if not isinstance(plan, str) or not plan.strip():
            raise RuntimeError(
                "Planner Agent returned an empty research plan."
            )

        completed_agents.append("Planner Agent")

        agent_metrics["planner"] = {
            "status": "success",
            "execution_time_seconds": planner_time,
        }

        agent_execution.append({
            "agent": "Planner Agent",
            "key": "planner",
            "status": "success",
            "duration_seconds": planner_time,
            "input_summary": {"topic": request.topic, "depth": request.depth, "domains": request.domains},
            "output_summary": {"plan_characters": len(plan)},
        })

        logger.info(
            "Planner Agent completed in %.2f seconds.",
            planner_time,
        )

        # ------------------------------------------
        # AGENT 2: RESEARCHER
        # ------------------------------------------

        logger.info("Researcher Agent started.")

        stage_start = time.perf_counter()

        researcher_result = run_researcher(
            topic=request.topic,
            plan=plan,
            domains=request.domains,
            source_count=request.source_count,
            include_references=request.include_references,
            include_analysis=request.include_analysis,
            depth=request.depth,
        )

        researcher_time = round(
            time.perf_counter() - stage_start,
            2,
        )

        check_agent_result(
            researcher_result,
            "Researcher Agent",
        )

        findings = get_researcher_findings(
            researcher_result,
        )

        sources = get_researcher_sources(
            researcher_result,
        )

        completed_agents.append("Researcher Agent")

        agent_metrics["researcher"] = {
            "status": researcher_result.get("status"),
            "execution_time_seconds": researcher_time,
            "sources_found": len(sources),
            "sources_retrieved": sum(
                1 for source in sources
                if source.get("retrieved") is True
            ),
        }

        agent_execution.append({
            "agent": "Researcher Agent",
            "key": "researcher",
            "status": researcher_result.get("status"),
            "duration_seconds": researcher_time,
            "input_summary": {"topic": request.topic, "domains": request.domains},
            "output_summary": {
                "sources_found": len(sources),
                "sources_retrieved": agent_metrics["researcher"]["sources_retrieved"],
            },
        })

        logger.info(
            "Researcher Agent completed in %.2f seconds.",
            researcher_time,
        )

        # ------------------------------------------
        # AGENT 3: VERIFIER
        # ------------------------------------------

        logger.info("Verifier Agent started.")

        stage_start = time.perf_counter()

        verification_result = run_verifier(
            topic=request.topic,
            findings=findings,
            sources=sources,
        )

        verifier_time = round(
            time.perf_counter() - stage_start,
            2,
        )

        check_agent_result(
            verification_result,
            "Verifier Agent",
        )

        completed_agents.append("Verifier Agent")

        agent_metrics["verifier"] = {
            "status": verification_result.get("status"),
            "execution_time_seconds": verifier_time,
            "verification_score": verification_result.get(
                "overall_score"
            ),
            "verdict": verification_result.get("verdict"),
        }

        agent_execution.append({
            "agent": "Verifier Agent",
            "key": "verifier",
            "status": verification_result.get("status"),
            "duration_seconds": verifier_time,
            "input_summary": {"findings_available": bool(findings), "source_count": len(sources)},
            "output_summary": {
                "verification_score": verification_result.get("overall_score"),
                "verdict": verification_result.get("verdict"),
            },
        })

        logger.info(
            "Verifier Agent completed in %.2f seconds.",
            verifier_time,
        )

        # ------------------------------------------
        # AGENT 4: WRITER
        # ------------------------------------------

        logger.info("Writer Agent started.")

        stage_start = time.perf_counter()

        writer_result = run_writer(
            topic=request.topic,
            findings=findings,
            verification=verification_result,
            sources=sources,
            report_length=request.report_length,
            include_references=request.include_references,
            include_analysis=request.include_analysis,
        )

        writer_time = round(
            time.perf_counter() - stage_start,
            2,
        )

        check_agent_result(
            writer_result,
            "Writer Agent",
        )

        completed_agents.append("Writer Agent")

        agent_metrics["writer"] = {
            "status": writer_result.get("status"),
            "execution_time_seconds": writer_time,
            "references_count": writer_result.get(
                "references_count"
            ),
        }

        agent_execution.append({
            "agent": "Writer Agent",
            "key": "writer",
            "status": writer_result.get("status"),
            "duration_seconds": writer_time,
            "input_summary": {"findings_available": bool(findings), "source_count": len(sources)},
            "output_summary": {
                "references_count": writer_result.get("references_count"),
                "report_available": bool(writer_result),
            },
        })

        logger.info(
            "Writer Agent completed in %.2f seconds.",
            writer_time,
        )

        # ------------------------------------------
        # AGENT 5: CRITIC
        # ------------------------------------------

        logger.info("Critic Agent started.")

        stage_start = time.perf_counter()

        critic_result = run_critic(
            topic=request.topic,
            writer_result=writer_result,
            verification=verification_result,
            sources=sources,
        )

        critic_time = round(
            time.perf_counter() - stage_start,
            2,
        )

        check_agent_result(
            critic_result,
            "Critic Agent",
        )

        completed_agents.append("Critic Agent")

        agent_metrics["critic"] = {
            "status": critic_result.get("status"),
            "execution_time_seconds": critic_time,
            "quality_score": critic_result.get(
                "quality_score"
            ),
            "verdict": critic_result.get("verdict"),
        }

        agent_execution.append({
            "agent": "Critic Agent",
            "key": "critic",
            "status": critic_result.get("status"),
            "duration_seconds": critic_time,
            "input_summary": {"report_available": bool(writer_result), "source_count": len(sources)},
            "output_summary": {
                "quality_score": critic_result.get("quality_score"),
                "verdict": critic_result.get("verdict"),
            },
        })

        logger.info(
            "Critic Agent completed in %.2f seconds.",
            critic_time,
        )

        # ------------------------------------------
        # FINAL WORKFLOW RESPONSE
        # ------------------------------------------

        total_time = round(
            time.perf_counter() - workflow_start,
            2,
        )

        logger.info(
            "Complete ResearchForge workflow completed "
            "in %.2f seconds.",
            total_time,
        )

        response = {
            "status": "success",
            "run_id": run_id,
            "started_at": run_started_at,
            "finished_at": datetime.now(timezone.utc).isoformat(),
            "topic": request.topic,
            "depth": request.depth,
            "domains": request.domains,
            "request_config": {
                "source_count": request.source_count,
                "include_references": request.include_references,
                "include_analysis": request.include_analysis,
            },

            "workflow": {
                "name": "ResearchForge AI Multi-Agent Workflow",
                "total_agents": 5,
                "completed_agents": len(completed_agents),
                "agents": completed_agents,
                "execution_time_seconds": total_time,
            },

            "agent_metrics": agent_metrics,
            "agent_execution": agent_execution,

            "research_plan": plan,

            "researcher": researcher_result,

            "findings": findings,

            "verification": verification_result,

            "report": writer_result,

            "critic": critic_result,

            "sources": sources,

            "final_quality": {
                "verification_score": verification_result.get(
                    "overall_score"
                ),
                "critic_score": critic_result.get(
                    "quality_score"
                ),
                "final_verdict": critic_result.get(
                    "verdict"
                ),
            },
        }
        save_research_history(response)
        return response

    except Exception as error:

        total_time = round(
            time.perf_counter() - workflow_start,
            2,
        )

        logger.exception(
            "ResearchForge workflow failed."
        )

        failure_response = {
            "status": "failed",
            "run_id": run_id,
            "started_at": run_started_at,
            "finished_at": datetime.now(timezone.utc).isoformat(),
            "topic": request.topic,
            "depth": request.depth,
            "domains": request.domains,
            "message": "ResearchForge AI workflow failed.",
            "error": str(error),
            "completed_agents": completed_agents,
            "agent_metrics": agent_metrics,
            "agent_execution": agent_execution,
            "execution_time_seconds": total_time,
        }
        try:
            save_research_history(failure_response)
        except Exception:
            logger.exception("Could not save failed research run to SQLite.")

        raise HTTPException(status_code=500, detail=failure_response)
