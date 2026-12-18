
import json
import logging
import re
import time

from llm_client import ollama


logger = logging.getLogger("researchforge.critic")

MODEL_NAME = "qwen2.5:3b"

# The Writer produces a concise report. Only its core sections are mandatory;
# analysis and references are optional according to the user's report settings.
REQUIRED_SECTIONS = [
    "Executive Summary",
    "Key Findings",
    "Conclusion",
]

OPTIONAL_SECTIONS = [
    "Critical Analysis",
    "Research Gaps",
    "Recommendations",
    "References",
]


# --------------------------------------------------
# 1. VALIDATE INPUTS
# --------------------------------------------------

def validate_inputs(
    topic: str,
    writer_result: dict,
    verification: dict,
    sources: list[dict],
) -> None:
    """Validate inputs required by the Critic Agent."""

    if not topic or len(topic.strip()) < 3:
        raise ValueError("A valid research topic is required.")

    if not isinstance(writer_result, dict):
        raise ValueError("A Writer Agent result is required.")

    report = writer_result.get("report", "")

    if not isinstance(report, str) or not report.strip():
        raise ValueError("The Writer Agent report is empty.")

    if not isinstance(verification, dict):
        raise ValueError("A verification report is required.")

    if not isinstance(sources, list):
        raise ValueError("Sources must be provided as a list.")


# --------------------------------------------------
# 2. CHECK REPORT STRUCTURE
# --------------------------------------------------

def check_report_structure(report: str) -> dict:
    """Validate the concise Writer format and ensure core sections have content."""

    missing_sections = []
    empty_sections = []
    present_optional = []

    for section in REQUIRED_SECTIONS:
        content = get_section_content(report, section)
        if not content:
            missing_sections.append(section)
        elif len(content.strip()) < 20:
            empty_sections.append(section)

    for section in OPTIONAL_SECTIONS:
        if get_section_content(report, section):
            present_optional.append(section)

    completed_sections = len(REQUIRED_SECTIONS) - len(missing_sections) - len(empty_sections)
    structure_passed = not missing_sections and not empty_sections

    return {
        "required_sections": REQUIRED_SECTIONS,
        "optional_sections": OPTIONAL_SECTIONS,
        "present_optional_sections": present_optional,
        "missing_sections": missing_sections,
        "empty_sections": empty_sections,
        "completed_sections": completed_sections,
        "total_sections": len(REQUIRED_SECTIONS),
        "structure_passed": structure_passed,
    }


# --------------------------------------------------
# 3. EXTRACT REPORT SECTION CONTENT
# --------------------------------------------------

def get_section_content(
    report: str,
    section_name: str,
) -> str:
    """Extract the content of a Markdown level-two section."""

    pattern = (
        rf"(?ims)^##\s+\d*\.?\s*"
        rf"{re.escape(section_name)}\s*$"
        rf"(.*?)(?=^##\s+|\Z)"
    )

    match = re.search(pattern, report)

    if not match:
        return ""

    return match.group(1).strip()


def reconcile_structure_feedback(
    ai_review: dict,
    structure_check: dict,
    report: str,
) -> dict:
    """
    Remove AI complaints about missing sections when Python
    confirms that those sections contain actual content.
    """

    section_feedback = {
        "summary": "Executive Summary",
        "executive summary": "Executive Summary",
        "conclusion": "Conclusion",
    }

    missing_sections = set(
        structure_check["missing_sections"]
    )

    def is_false_missing_section_warning(item) -> bool:
        text = str(item).lower()

        for keyword, section in section_feedback.items():

            if keyword not in text:
                continue

            if section in missing_sections:
                return False

            content = get_section_content(
                report,
                section,
            )

            # Only remove the warning if the section
            # actually contains meaningful content.
            if len(content.strip()) >= 20:
                return True

        return False

    ai_review["issues"] = [
        item for item in ai_review.get("issues", [])
        if not is_false_missing_section_warning(item)
    ]

    ai_review["missing_information"] = [
        item
        for item in ai_review.get("missing_information", [])
        if not is_false_missing_section_warning(item)
    ]

    return ai_review


# --------------------------------------------------
# 3B. RECONCILE AI FEEDBACK WITH VERIFIED RESULTS
# --------------------------------------------------

def reconcile_coverage_feedback(
    ai_review: dict,
    objective_coverage: dict,
) -> dict:
    """Remove AI false-negative coverage flags contradicted by deterministic coverage."""
    if not objective_coverage.get("present"):
        return ai_review

    covered_lines = [
        line for line in objective_coverage.get("lines", [])
        if re.search(r"evidence found|evidence located", line, re.IGNORECASE)
    ]
    if not covered_lines:
        return ai_review

    stop_words = {
        "about", "after", "among", "also", "because", "being", "could",
        "does", "evidence", "found", "from", "have", "into", "lack",
        "lacks", "located", "more", "most", "only", "report", "research",
        "same", "should", "some", "that", "their", "there", "these",
        "they", "this", "those", "through", "with", "within", "without",
        "would", "objective", "subtask", "task", "not", "no", "is",
        "are", "for", "the", "and",
    }

    def terms(value: str) -> set[str]:
        return {
            token for token in re.findall(r"[a-z]{4,}", value.lower())
            if token not in stop_words
        }

    def is_contradicted_missing_evidence(item) -> bool:
        text = str(item).lower()
        missing_language = re.search(
            r"\b(no evidence|lacks? evidence|insufficient evidence|"
            r"not covered|not addressed|missing evidence)\b",
            text,
        )
        if not missing_language:
            return False

        issue_terms = terms(text)
        for line in covered_lines:
            overlap = issue_terms & terms(line)
            # Require multiple meaningful topic terms to avoid deleting
            # unrelated concerns simply because both mention "evidence".
            if len(overlap) >= 2:
                return True
        return False

    for field in ("issues", "missing_information"):
        ai_review[field] = [
            item for item in ai_review.get(field, [])
            if not is_contradicted_missing_evidence(item)
        ]

    return ai_review


def reconcile_ai_feedback(
    ai_review: dict,
    verification_issues: dict,
    report: str,
    evidence_available: bool = False,
    structure_passed: bool = False,
    sources: list[dict] | None = None,
) -> dict:
    """
    Remove narrow, demonstrably false AI flags that contradict the
    Verifier output or merely criticize the report's declared scope.
    Substantive unsupported claims are retained.
    """
    report_lower = report.lower()

    def is_supported_by_retrieved_source(item) -> bool:
        """Treat an AI-flagged statement as supported when its normalized text
        appears in retrieved source content. This is a narrow exact-match check.
        """
        claim = re.sub(r"[^a-z0-9 ]+", " ", str(item).lower())
        claim = " ".join(claim.split())
        if len(claim) < 18:
            return False

        for source in sources or []:
            if not isinstance(source, dict) or source.get("retrieved") is not True:
                continue
            content = (
                source.get("full_text")
                or source.get("content")
                or source.get("abstract")
                or source.get("raw_content")
                or ""
            )
            source_text = re.sub(r"[^a-z0-9 ]+", " ", str(content).lower())
            source_text = " ".join(source_text.split())
            if claim in source_text:
                return True
        return False

    no_unsupported = not verification_issues.get("unsupported_claims")
    no_uncertain = not verification_issues.get("uncertain_claims")
    no_missing_citations = not verification_issues.get("missing_citations")
    no_contradictions = not verification_issues.get("contradictions")
    no_invalid_citations = not verification_issues.get("invalid_citations")
    clean_verifier = (
        no_unsupported
        and no_uncertain
        and no_missing_citations
        and no_contradictions
        and no_invalid_citations
    )

    def is_generic_unsubstantiated_flag(item) -> bool:
        """Drop vague AI accusations only when deterministic evidence checks are clean."""
        if not (clean_verifier and evidence_available):
            return False
        text = " ".join(
            re.sub(r"[^a-z0-9 ]+", " ", str(item).lower()).split()
        )
        generic_flags = (
            "the report contains unsupported claims",
            "the report does not match the evidence provided in the source content",
            "the report does not match the evidence provided",
            "the report does not match evidence provided",
            "the report is unsupported and lacks independent research",
            "unsupported statements were identified and require further review",
            "unsupported claims were identified",
        )
        return any(phrase in text for phrase in generic_flags)

    def is_redundant_summary_suggestion(item) -> bool:
        text = str(item).lower()
        return structure_passed and "executive summary" in report_lower and (
            "provide a summary" in text
            or "include a summary" in text
            or "short review summary" in text
        )

    def is_scope_comment(item) -> bool:
        text = str(item).lower()
        scope_phrases = (
            "does not add independent evidence",
            "does not add independent research",
            "should include independent evidence",
            "should include independent research",
        )
        return any(phrase in text for phrase in scope_phrases) and (
            "does not add independent evidence" in report_lower
            or "does not add independent research" in report_lower
            or "limited to the supplied research findings" in report_lower
        )

    def is_confirmed_absence_statement(item) -> bool:
        text = " ".join(
            re.sub(r"[^a-z0-9 ]+", " ", str(item).lower()).split()
        )

        if no_unsupported and (
            "no unsupported claims were reported" in text
            or text == "no unsupported claims"
            or "no unsupported claims were identified" in text
        ):
            return True

        if no_missing_citations and (
            "no missing citations were reported" in text
            or text == "no missing citations"
            or "no missing citations were identified" in text
        ):
            return True

        if no_contradictions and (
            "no contradictions were reported" in text
            or text == "no contradictions"
            or "no contradictory evidence was reported" in text
        ):
            return True

        return False

    for field in ("issues", "unsupported_statements", "missing_information"):
        ai_review[field] = [
            item for item in ai_review.get(field, [])
            if not is_scope_comment(item)
            and not is_confirmed_absence_statement(item)
            and not is_generic_unsubstantiated_flag(item)
            and not (
                field == "unsupported_statements"
                and evidence_available
                and is_supported_by_retrieved_source(item)
            )
        ]

    ai_review["improvement_suggestions"] = [
        item for item in ai_review.get("improvement_suggestions", [])
        if not is_scope_comment(item)
        and not is_redundant_summary_suggestion(item)
    ]

    if (
        no_unsupported
        and no_missing_citations
        and no_uncertain
        and no_contradictions
        and no_invalid_citations
        and evidence_available
        and not ai_review["unsupported_statements"]
        and ai_review.get("evidence_consistency") == "Partial"
        and not ai_review["issues"]
    ):
        ai_review["evidence_consistency"] = "Strong"

    if not ai_review["issues"] and not ai_review["unsupported_statements"]:
        ai_review["summary"] = (
            "The report passed the deterministic structure and citation checks. "
            "Retrieved source content is available, and the Verifier reported "
            "no unsupported claims, uncertain claims, missing citations, or contradictions. "
            "No specific unresolved AI evidence flags remain."
        )

    return ai_review


# --------------------------------------------------
# 4. CHECK REPORT CITATIONS
# --------------------------------------------------

def check_report_citations(
    report: str,
    sources: list[dict],
) -> dict:
    """Validate report citation IDs against retrieved sources."""

    retrieved_sources = [
        source for source in sources
        if source.get("retrieved") is True
    ]

    available_ids = {
        str(source.get("id"))
        for source in retrieved_sources
        if source.get("id")
    }

    cited_ids = set(
        re.findall(r"\[(S\d+)\]", report)
    )

    invalid_ids = sorted(cited_ids - available_ids)
    unused_ids = sorted(available_ids - cited_ids)

    return {
        "available_source_ids": sorted(available_ids),
        "cited_source_ids": sorted(cited_ids),
        "invalid_citations": invalid_ids,
        "unused_sources": unused_ids,
        "citation_check_passed": len(invalid_ids) == 0,
    }


# --------------------------------------------------
# 5. COLLECT VERIFIER ISSUES
# --------------------------------------------------

def check_verification_issues(
    verification: dict,
) -> dict:
    """Collect issues already identified by the Verifier."""

    ai_report = verification.get("ai_verification") or {}

    citation_report = (
        verification.get("citation_report") or {}
    )

    return {
        "unsupported_claims": (
            ai_report.get("unsupported_claims") or []
        ),
        "contradictions": (
            ai_report.get("contradictions") or []
        ),
        "uncertain_claims": (
            ai_report.get("uncertain_claims") or []
        ),
        "missing_citations": (
            ai_report.get("missing_citations") or []
        ),
        "invalid_citations": (
            citation_report.get("invalid_citations") or []
        ),
        "verification_status": verification.get("status"),
        "verification_verdict": verification.get("verdict"),
    }


# --------------------------------------------------
# 6. PREPARE SOURCE EVIDENCE
# --------------------------------------------------

def prepare_evidence(sources: list[dict]) -> str:
    """Prepare content from successfully retrieved sources."""

    evidence = []

    for source in sources:

        if source.get("retrieved") is not True:
            continue

        source_id = source.get("id", "Unknown")
        title = source.get("title", "Untitled")

        retrieval_method = source.get(
            "retrieval_method",
            "Not available",
        )

        content = (
            source.get("full_text")
            or source.get("content")
            or source.get("abstract")
            or ""
        )

        evidence.append(
            f"""
SOURCE ID: {source_id}
TITLE: {title}
RETRIEVAL METHOD: {retrieval_method}

SOURCE CONTENT:
{str(content)[:2500]}
"""
        )

    if not evidence:
        return "No successfully retrieved source content is available."

    return "\n".join(evidence)


# --------------------------------------------------
# 7. CHECK EVIDENCE AVAILABILITY
# --------------------------------------------------

def check_evidence_availability(
    sources: list[dict],
) -> dict:
    """Determine whether actual source content is available."""

    retrieved_sources = [
        source for source in sources
        if source.get("retrieved") is True
    ]

    sources_with_content = []

    for source in retrieved_sources:

        content = (
            source.get("full_text")
            or source.get("content")
            or source.get("abstract")
            or ""
        )

        if isinstance(content, str) and content.strip():
            sources_with_content.append(
                source.get("id", "Unknown")
            )

    return {
        "retrieved_sources_count": len(retrieved_sources),
        "sources_with_content": sources_with_content,
        "evidence_available": len(sources_with_content) > 0,
    }


# --------------------------------------------------
# 8. PREPARE VERIFICATION SUMMARY
# --------------------------------------------------

def prepare_verification_summary(
    verification: dict,
) -> str:
    """Create a compact verification summary."""

    ai_report = verification.get("ai_verification") or {}

    citation_report = (
        verification.get("citation_report") or {}
    )

    summary = {
        "status": verification.get("status"),
        "score": verification.get("overall_score"),
        "verdict": verification.get("verdict"),
        "supported_claims": (
            ai_report.get("supported_claims", [])
        ),
        "unsupported_claims": (
            ai_report.get("unsupported_claims", [])
        ),
        "contradictions": (
            ai_report.get("contradictions", [])
        ),
        "missing_citations": (
            ai_report.get("missing_citations", [])
        ),
        "invalid_citations": (
            citation_report.get("invalid_citations", [])
        ),
    }

    return json.dumps(
        summary,
        ensure_ascii=False,
        default=str,
    )


# --------------------------------------------------
# 9. AI CRITIC REVIEW
# --------------------------------------------------

def review_with_ai(
    topic: str,
    report: str,
    evidence: str,
    verification_summary: str,
    objective_coverage: dict | None = None,
) -> dict:
    """Review report quality and handle malformed AI output."""

    coverage_context = json.dumps(
        objective_coverage or {"present": False, "lines": []},
        ensure_ascii=False,
        default=str,
    )

    prompt = f"""
You are the Critic Agent of ResearchForge AI.

Evaluate this research report objectively.

TOPIC:
{topic}

REPORT:
{report[:3200]}

VERIFICATION:
{verification_summary[:1800]}

DETERMINISTIC OBJECTIVE COVERAGE (computed by Python from the Writer report):
{coverage_context[:2400]}

SOURCE EVIDENCE:
{evidence[:2600]}

CHECK:
1. Report structure and completeness.
2. Whether claims match supplied evidence.
3. Unsupported or misleading statements.
4. Missing information.
5. Contradictions with verification results.
6. Whether recommendations are evidence-based.
7. Whether the report introduces claims absent from the findings.

RULES:
- Never invent facts.
- A matching citation ID does not prove a claim.
- A source title is not evidence of a claim.
- If source content is unavailable, use "Unable to assess".
- If unsupported claims exist, identify them.
- Do not approve reports with unresolved evidence problems.
- Score report quality, not scientific truth.
- A report may intentionally summarize only supplied findings; do not call that a factual error.
- Do not treat the sentence "does not add independent evidence" as an unsupported scientific claim.
- Do not flag "No unsupported claims were reported" when the VERIFICATION section lists zero unsupported claims.
- Do not flag "No missing citations were reported" when verification lists zero missing citations.
- Suggesting additional independent research is optional scope feedback, not a reason to reject this report.
- Do not report a missing section if it exists and contains content.
- Treat the deterministic objective-coverage section as the authoritative record of which planner subtasks have traceable evidence in the report.
- If a subtask is marked "Evidence found" or "Evidence located", do not claim that the same subtask has no evidence or is not covered.
- Distinguish "evidence located" from "evidence is strong or conclusive": you may criticize relevance, source quality, or strength, but explain that distinction.
- Do not infer missing evidence merely because the first few source excerpts do not discuss a subtask.
- Review the entire supplied coverage summary before raising an objective-coverage concern.

Return one compact JSON object using exactly these keys:

{{
    "quality_score": 0,
    "strengths": [],
    "issues": [],
    "unsupported_statements": [],
    "missing_information": [],
    "improvement_suggestions": [],
    "evidence_consistency": "Strong",
    "summary": "Short review summary"
}}

Use integer quality_score from 0 to 100.
Keep every list concise (maximum 3 short items per list).
Keep the summary under 40 words.
Return valid JSON only, with every string properly closed.
"""

    fallback_review = {
        "quality_score": 50,
        "strengths": [],
        "issues": [
            "AI review could not be completed because the model "
            "returned malformed or incomplete JSON."
        ],
        "unsupported_statements": [],
        "missing_information": [
            "A valid AI quality assessment is still required."
        ],
        "improvement_suggestions": [
            "Retry the Critic Agent review."
        ],
        "evidence_consistency": "Unable to assess",
        "summary": (
            "The AI review was incomplete. "
            "The report requires another review."
        ),
        "review_status": "fallback",
    }

    try:
        response = ollama.chat(
            model=MODEL_NAME,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a strict academic report reviewer. "
                        "Return a compact, valid JSON object only."
                    ),
                },
                {
                    "role": "user",
                    "content": prompt,
                },
            ],
            format="json",
            options={
                "temperature": 0.1,
                "num_ctx": 4096,
                # 420 tokens was truncating the multi-field JSON response.
                "num_predict": 900,
            },
            keep_alive="10m",
        )

        content = response["message"]["content"].strip()

        if not content:
            raise ValueError("Ollama returned an empty response.")

        content = re.sub(
            r"^```(?:json)?\s*|\s*```$",
            "",
            content,
            flags=re.IGNORECASE,
        ).strip()

        result = json.loads(content)

        if not isinstance(result, dict):
            raise ValueError(
                "AI response is not a JSON object."
            )

        list_fields = [
            "strengths",
            "issues",
            "unsupported_statements",
            "missing_information",
            "improvement_suggestions",
        ]

        for field in list_fields:
            if not isinstance(result.get(field), list):
                result[field] = []

        # Normalize list contents and required scalar fields before downstream
        # reconciliation. This prevents malformed model types from breaking the run.
        for field in list_fields:
            result[field] = [
                str(item).strip()
                for item in result[field]
                if item is not None and str(item).strip()
            ]

        try:
            raw_score = float(result.get("quality_score", 0))
            if not (raw_score == raw_score):  # reject NaN
                raw_score = 0
            result["quality_score"] = max(0, min(100, int(raw_score)))
        except (TypeError, ValueError, OverflowError):
            result["quality_score"] = 0

        for field, default in (
            ("summary", "AI review completed."),
            ("evidence_consistency", "Unable to assess"),
        ):
            if not isinstance(result.get(field), str) or not result[field].strip():
                result[field] = default

        allowed_consistency = [
            "Strong",
            "Partial",
            "Weak",
            "Unable to assess",
        ]

        if result.get("evidence_consistency") not in allowed_consistency:
            result["evidence_consistency"] = "Unable to assess"

        result["review_status"] = "completed"

        return result

    except Exception as error:

        logger.exception(
            "Critic AI review failed: %s",
            error,
        )

        fallback_review["issues"].append(
            f"AI review error: {str(error)[:250]}"
        )

        return fallback_review



# --------------------------------------------------
# 10B. CHECK KEY-FINDING SUBSTANCE
# --------------------------------------------------

def check_key_findings_quality(report: str) -> dict:
    """Flag generic scene-setting bullets that do not communicate a result.

    This check does not require every finding to contain a number. It looks for
    concrete outcomes, comparisons, measured effects, or specific observations.
    """
    section = get_section_content(report, "Key Findings")
    bullets = re.findall(r"(?m)^\s*(?:[-*]|\d+[.)])\s+(.+?)\s*$", section)

    generic_patterns = (
        r"\b(rapidly|profoundly|significantly)\s+(reshap|transform|chang)",
        r"\b(attracted worldwide attention|worldwide attention)\b",
        r"\b(driving a profound transformation|transforming the world)\b",
        r"\b(has strong implications|particularly strong implications)\b",
        r"\b(revolutioniz|transform)\w*\s+(software development|software engineering)\b",
        r"\b(opportunities and pitfalls)\b",
        r"\b(rapid adoption|adoption of generative artificial intelligence)\b",
        r"\b(contribute to information systems theory|practical implications)\b",
        r"\b(disruptive paradigm change|ignited peoples?['’]? imaginations)\b",
        r"\b(requires a thorough understanding|effective integration requires)\b",
        r"\b(research remains fragmented)\b",
    )

    generic = []
    substantive = []
    for bullet in bullets:
        cleaned = re.sub(r"\[(?:S\d+|\d+)\]", "", bullet).strip()
        is_generic = any(re.search(pattern, cleaned, re.IGNORECASE) for pattern in generic_patterns)
        has_result_signal = bool(re.search(
            r"\b(increased|decreased|reduced|improved|worsened|reported|found|measured|compared|associated|caused|observed|outperformed|underperformed|hours?|minutes?|percent|\d+(?:\.\d+)?%|\d+\s*(?:x|times))\b",
            cleaned, re.IGNORECASE | re.VERBOSE
        ))
        # A specific qualitative observation can still be substantive without a number.
        is_specific = len(cleaned.split()) >= 12 and not is_generic
        if is_generic or (len(cleaned.split()) < 9 and not has_result_signal):
            generic.append(bullet)
        elif is_specific or has_result_signal:
            substantive.append(bullet)
        else:
            generic.append(bullet)

    total = len(bullets)
    generic_ratio = round(len(generic) / total, 2) if total else 1.0
    return {
        "present": bool(section),
        "total_findings": total,
        "substantive_findings": len(substantive),
        "generic_findings": len(generic),
        "generic_ratio": generic_ratio,
        "needs_revision": total < 3 or len(substantive) < 3 or generic_ratio > 0.5,
        "generic_examples": generic[:5],
        "note": "Qualitative findings are allowed; numbers are not mandatory when the cited study does not report them.",
    }

# --------------------------------------------------
# 10. CALCULATE QUALITY SCORE
# --------------------------------------------------


def check_objective_coverage(report: str) -> dict:
    """Read Researcher coverage diagnostics; absence is itself a reporting gap."""
    match = re.search(r"(?ims)^##\s+Evidence Coverage\s*$([\s\S]*?)(?=^##\s+|\Z)", report or "")
    if not match:
        return {"present": False, "evidence_found": 0, "insufficient_evidence": 0, "lines": []}
    body = match.group(1)
    evidence = re.findall(r"(?im)^[-*]\s*(?:Evidence found|Evidence located):", body)
    gaps = re.findall(r"(?im)^[-*]\s*Insufficient evidence:", body)
    return {
        "present": True,
        "evidence_found": len(evidence),
        "insufficient_evidence": len(gaps),
        "total_subtasks": len(evidence) + len(gaps),
        "coverage_ratio": round(len(evidence) / max(1, len(evidence) + len(gaps)), 2),
        "lines": [line.strip() for line in body.splitlines() if line.strip().startswith(("-", "*"))],
    }

def calculate_quality_score(
    ai_review: dict,
    structure_check: dict,
    citation_check: dict,
    verification_issues: dict,
) -> int:
    """Calculate quality using deterministic checks as the primary score."""

    rule_score = 100

    rule_score -= len(structure_check["missing_sections"]) * 12
    rule_score -= len(structure_check.get("empty_sections", [])) * 8
    rule_score -= len(citation_check["invalid_citations"]) * 15
    rule_score -= len(verification_issues["unsupported_claims"]) * 8
    rule_score -= len(verification_issues["contradictions"]) * 12
    rule_score -= len(verification_issues["missing_citations"]) * 5
    rule_score -= len(verification_issues.get("uncertain_claims", [])) * 2

    # Keep substantive AI-detected unsupported statements as a penalty.
    # Generic issues and optional suggestions do not independently reduce score.
    rule_score -= len(ai_review.get("unsupported_statements", [])) * 10

    # Objective coverage is a substantive quality dimension, not a formatting issue.
    coverage = ai_review.get("objective_coverage", {})
    if not coverage.get("present"):
        rule_score -= 15
    rule_score -= min(40, coverage.get("insufficient_evidence", 0) * 8)

    finding_quality = ai_review.get("finding_quality", {})
    if finding_quality.get("present"):
        rule_score -= min(24, finding_quality.get("generic_findings", 0) * 4)
        if finding_quality.get("substantive_findings", 0) < 3:
            rule_score -= 10
    else:
        rule_score -= 10

    # Source quality is a separate evidence-risk signal, not a claim of peer review.
    quality_summary = ai_review.get("source_quality_summary", {})
    weak_sources = sum(int(v) for k, v in quality_summary.items()
                       if any(flag in str(k).lower() for flag in ("low-trust", "commercial / promotional", "unclassified")))
    rule_score -= min(20, weak_sources * 2)

    return max(0, min(100, rule_score))


# --------------------------------------------------
# 11. DETERMINE FINAL VERDICT
# --------------------------------------------------

def determine_verdict(
    score: int,
    structure_check: dict,
    citation_check: dict,
    verification_issues: dict,
    ai_review: dict,
) -> str:
    """Determine verdict using all quality-control results."""

    unsupported = (
        ai_review.get("unsupported_statements") or []
    )

    ai_issues = (
        ai_review.get("issues") or []
    )

    evidence_consistency = ai_review.get(
        "evidence_consistency",
        "Unable to assess",
    )

    review_status = ai_review.get(
        "review_status",
        "completed",
    )

    coverage = ai_review.get("objective_coverage", {})
    finding_quality = ai_review.get("finding_quality", {})
    has_major_issues = (
        finding_quality.get("needs_revision", True)
        or not coverage.get("present")
        or coverage.get("insufficient_evidence", 0) > 0
        or not structure_check["structure_passed"]
        or not citation_check["citation_check_passed"]
        or bool(verification_issues["contradictions"])
        or bool(verification_issues.get("uncertain_claims", []))
        or bool(verification_issues["invalid_citations"])
        or bool(unsupported)
        or evidence_consistency == "Weak"
    )

    if score < 50:
        return "Rejected"

    if has_major_issues:
        return "Needs Revision"

    if score < 75:
        return "Needs Revision"

    if (
        verification_issues["unsupported_claims"]
        or verification_issues["missing_citations"]
    ):
        return "Needs Revision"

    # Generic AI issues/suggestions are advisory. Deterministic failures,
    # verifier findings, and substantive unsupported statements govern verdict.

    if review_status != "completed":
        return "Needs Revision"

    if evidence_consistency == "Unable to assess":
        return "Needs Revision"

    return "Approved"


# --------------------------------------------------
# 12. COMPLETE CRITIC AGENT
# --------------------------------------------------

def run_critic(
    topic: str,
    writer_result: dict,
    verification: dict,
    sources: list[dict],
) -> dict:
    """Execute the complete Critic Agent workflow."""

    start_time = time.perf_counter()

    validate_inputs(
        topic,
        writer_result,
        verification,
        sources,
    )

    logger.info(
        "Critic Agent started for topic: %s",
        topic,
    )

    report = writer_result["report"]
    objective_coverage = check_objective_coverage(report)

    # Stage 1: Deterministic report validation.
    structure_check = check_report_structure(report)

    citation_check = check_report_citations(
        report,
        sources,
    )

    verification_issues = check_verification_issues(
        verification
    )

    evidence_check = check_evidence_availability(
        sources
    )

    # Stage 2: Prepare evidence and verification.
    evidence = prepare_evidence(sources)

    verification_summary = prepare_verification_summary(
        verification
    )

    # Stage 3: The Critic assesses report quality independently of the
    # Verifier's factual traceability verdict. Unresolved verifier claims still
    # affect the final score/verdict, but must not suppress the quality review.
    if evidence_check["evidence_available"]:
        ai_review = review_with_ai(
            topic=topic,
            report=report,
            evidence=evidence,
            verification_summary=verification_summary,
            objective_coverage=objective_coverage,
        )
    else:
        ai_review = {
            "quality_score": 0,
            "strengths": [],
            "issues": [
                "AI evidence review was skipped because retrieved source content is unavailable."
            ],
            "unsupported_statements": [],
            "missing_information": [
                "Retrieved source text is required for an evidence-consistency assessment."
            ],
            "improvement_suggestions": [
                "Retrieve source content and rerun the Critic Agent."
            ],
            "evidence_consistency": "Unable to assess",
            "summary": "The Critic could not assess evidence consistency without retrieved source content.",
            "review_status": "skipped",
        }

    # Stage 4: Reconcile AI structural feedback
    # against deterministic Python validation.
    ai_review = reconcile_structure_feedback(
        ai_review=ai_review,
        structure_check=structure_check,
        report=report,
    )

    ai_review = reconcile_coverage_feedback(
        ai_review=ai_review,
        objective_coverage=objective_coverage,
    )

    ai_review = reconcile_ai_feedback(
        ai_review=ai_review,
        verification_issues=verification_issues,
        report=report,
        evidence_available=evidence_check["evidence_available"],
        structure_passed=structure_check["structure_passed"],
        sources=sources,
    )

    ai_review["objective_coverage"] = objective_coverage
    finding_quality = check_key_findings_quality(report)
    ai_review["finding_quality"] = finding_quality
    if finding_quality.get("needs_revision"):
        ai_review.setdefault("issues", []).append(
            "The Key Findings section contains too few substantive results or too many generic statements. "
            "Replace introductory claims with source-specific findings, comparisons, measured outcomes, "
            "or concrete qualitative observations. Do not invent numbers when studies do not report them."
        )
    quality_counts = {}
    for source in sources:
        if source.get("retrieved"):
            label = source.get("source_quality") or "Unclassified; inspect publisher and methodology"
            quality_counts[label] = quality_counts.get(label, 0) + 1
    ai_review["source_quality_summary"] = quality_counts
    if not objective_coverage.get("present"):
        ai_review.setdefault("issues", []).append(
            "The final report does not include an objective-level evidence coverage section."
        )
    elif objective_coverage.get("insufficient_evidence", 0):
        ai_review.setdefault("issues", []).append(
            f"{objective_coverage['insufficient_evidence']} research subtasks are explicitly marked as having insufficient evidence."
        )
    if quality_counts:
        weak_count = sum(v for k, v in quality_counts.items() if any(flag in k.lower() for flag in ("low-trust", "commercial / promotional", "unclassified")))
        if weak_count:
            ai_review.setdefault("issues", []).append(
                f"{weak_count} retrieved sources have low-trust, promotional, or unclassified source types; prioritize primary studies and official sources."
            )

    # Stage 5: Enforce evidence availability.
    if not evidence_check["evidence_available"]:

        ai_review["evidence_consistency"] = (
            "Unable to assess"
        )

        ai_review["issues"].append(
            "Actual retrieved source content was unavailable "
            "for independent evidence-level review."
        )

    # Stage 6: Prevent contradictory AI assessment.
    if ai_review["unsupported_statements"]:

        if ai_review["evidence_consistency"] == "Strong":
            ai_review["evidence_consistency"] = "Partial"

        ai_review["summary"] = (
            ai_review.get("summary", "")
            + " Unsupported statements were identified "
            "and require further review."
        )

    # Stage 7: Calculate final score.
    score = calculate_quality_score(
        ai_review=ai_review,
        structure_check=structure_check,
        citation_check=citation_check,
        verification_issues=verification_issues,
    )

    # Stage 8: Determine final verdict.
    verdict = determine_verdict(
        score=score,
        structure_check=structure_check,
        citation_check=citation_check,
        verification_issues=verification_issues,
        ai_review=ai_review,
    )

    elapsed = round(
        time.perf_counter() - start_time,
        2,
    )

    logger.info(
        "Critic Agent completed in %.2f seconds. "
        "Score: %s, Verdict: %s",
        elapsed,
        score,
        verdict,
    )

    return {
        "status": "success",
        "agent": "Critic Agent",
        "topic": topic,
        "model": MODEL_NAME,
        "quality_score": score,
        "verdict": verdict,
        "structure_check": structure_check,
        "citation_check": citation_check,
        "evidence_check": evidence_check,
        "objective_coverage": objective_coverage,
        "finding_quality": finding_quality,
        "verification_issues": verification_issues,
        "ai_review": ai_review,
        "execution_time_seconds": elapsed,
    }
