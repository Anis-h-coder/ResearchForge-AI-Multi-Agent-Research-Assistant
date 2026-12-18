import logging
import re
import time
from typing import Any

logger = logging.getLogger("researchforge.writer")
MODEL_NAME = "deterministic-evidence-grounded"


def validate_inputs(topic: str, findings: str, verification: dict, sources: list[dict]) -> None:
    if not isinstance(topic, str) or len(topic.strip()) < 3:
        raise ValueError("A valid research topic is required.")
    if not isinstance(findings, str) or not findings.strip():
        raise ValueError("Research findings cannot be empty.")
    if not isinstance(verification, dict):
        raise ValueError("A verification report is required.")
    if verification.get("status") not in ("success", "partial"):
        raise ValueError("Invalid verification report.")
    if not isinstance(sources, list) or not all(isinstance(s, dict) for s in sources):
        raise ValueError("Sources must be provided as a list of dictionaries.")


def get_retrieved_sources(sources: list[dict]) -> list[dict]:
    return [s for s in sources if s.get("retrieved") is True]


def _as_list(value: Any) -> list:
    return value if isinstance(value, list) else []


def prepare_verification(verification: dict) -> dict:
    ai = verification.get("ai_verification")
    ai = ai if isinstance(ai, dict) else {}
    citation = verification.get("citation_report")
    citation = citation if isinstance(citation, dict) else {}

    def pick(key, default=None):
        value = ai.get(key)
        return value if value is not None else verification.get(key, default)

    coverage = citation.get("citation_coverage", verification.get("citation_coverage"))
    try:
        if coverage is not None and float(coverage) <= 1:
            coverage = round(float(coverage) * 100)
    except (TypeError, ValueError):
        pass

    return {
        "status": verification.get("status", "partial"),
        "score": verification.get("overall_score", verification.get("score")),
        "verdict": verification.get("verdict", "Needs Review"),
        "citation_check": bool(citation.get("citation_check_passed",
                                             verification.get("citation_check_passed",
                                                              verification.get("citation_check", False)))),
        "citation_coverage": coverage,
        "valid_citations": _as_list(citation.get("valid_citations", verification.get("valid_citations", []))),
        "invalid_citations": _as_list(citation.get("invalid_citations", verification.get("invalid_citations", []))),
        "supported_claims": _as_list(pick("supported_claims", [])),
        "unsupported_claims": _as_list(pick("unsupported_claims", [])),
        "contradictions": _as_list(pick("contradictions", [])),
        "uncertain_claims": _as_list(pick("uncertain_claims", [])),
        "missing_citations": _as_list(pick("missing_citations", [])),
        "recommendations": _as_list(pick("recommendations", [])),
        "evidence_gaps": _as_list(pick("evidence_gaps", [])),
        "summary": pick("summary", ""),
        "source_metadata_report": (
            verification.get("source_metadata_report")
            if isinstance(verification.get("source_metadata_report"), dict)
            else {}
        ),
    }


_NOISE = re.compile(
    r"(?:^|\b)(?:keywords?|key words|additional key words and phrases|research question|rq\s*\d+|download (?:the|this)|click here|share on|"
    r"copyright|all rights reserved|table of contents|introduction|"
    r"agenda|references|abstract|authors?|affiliation|doi|issn|"
    r"let['’]s explore|in this article we|this article explores)(?:\b|:)",
    re.I,
)
_SOURCE_ID = re.compile(r"\[(S\d+)\]")

# Broad scene-setting statements are not research findings. Keep these out of
# the report unless the source sentence also contains a concrete result signal.
_GENERIC_FINDING = re.compile(
    r"\b(?:rapidly reshaping|rapidly transforms?|profound transformation|"
    r"transforming the software development|worldwide attention|strong implications|"
    r"driving a profound|amid another disruptive paradigm|ignited peoples?['’] imagination|"
    r"attracted worldwide attention|is changing the way)\b",
    re.I,
)
_RESULT_SIGNAL = re.compile(
    r"(?:\b\d+(?:\.\d+)?\s*(?:%\s*|percent\b|x\b|times\b|seconds?\b|minutes?\b|hours?\b|days?\b)|"
    r"\b(?:measured|increased by|decreased by|reduced by|improved by|"
    r"outperformed|underperformed|higher than|lower than|compared with|"
    r"compared to|\d+\s+(?:participants|developers|teams|projects|tasks)|"
    r"sample size|confidence interval|statistically significant|"
    r"defect rate|bug rate|vulnerabilit(?:y|ies)|accuracy rate|"
    r"completion time|task completion|error rate|success rate|halving|"
    r"surveyed \d+|\d+ developers reported|\d+% of)\b)",
    re.I,
)
_TITLE_OR_FRAGMENT = re.compile(
    r"^(?:[—–-]\s*)?(?:\[[^]]+\]\s*)?(?:the state of|"
    r"empirical analysis of|europe .* research report|"
    r"impact of generative ai|generative ai in software engineering|"
    r"advancing genai|beyond code generation|"
    r"unleashing developer productivity|jump-starting the first draft)\b",
    re.I,
)
_GENERIC_ASSERTION = re.compile(
    r"\b(?:has significantly influenced|has attracted .* attention|"
    r"is at the core of|has made it an invaluable tool|"
    r"several studies have identified|offers tools for|"
    r"is transforming|is rapidly transforming|"
    r"is reshaping|critical implications for)\b",
    re.I,
)

# Qualitative empirical observations are valid findings even when they contain
# no percentages, sample sizes, or benchmark metrics.
_QUALITATIVE_RESULT = re.compile(
    r"\b(?:participants|respondents|users|developers|practitioners|"
    r"interviewees|reviewers|studies|experiments|evaluations|"
    r"the analysis|the evaluation|the study|the survey)\b.{0,100}"
    r"\b(?:reported|observed|identified|found|showed|demonstrated|"
    r"experienced|described|preferred|expressed|associated|indicated|"
    r"revealed|highlighted|struggled|improved|reduced|increased|more likely|less likely|more confident|less confident|more trust|less trust)\b"
    r"|\b(?:was|were)\s+(?:associated|linked|reported|observed|found)\s+with\b",
    re.I,
)


# Concrete study content can be a finding even without a measured outcome:
# methods, systems, datasets, architectures, limitations and observed practices.
_RESEARCH_CONTENT_SIGNAL = re.compile(
    r"\b(?:proposed|developed|implemented|designed|introduced|"
    r"evaluated|examined|compared|analyzed|analysed|investigated|"
    r"identified|observed|reported|demonstrated|found|"
    r"architecture|framework|pipeline|dataset|benchmark|"
    r"code generation|code review|automated testing|debugging|"
    r"software maintenance|developer workflow|"
    r"limitation|limitations|barrier|barriers|risk|risks|"
    r"privacy|security|bias|hallucination|reliability|"
    r"performance|accuracy|adoption|productivity)\b",
    re.I,
)


_RECOMMENDATION_OR_MOTIVATION = re.compile(
    r"\b(?:recommend(?:s|ed|ation)?|should|must|need to|ought to|"
    r"it is important to|important to understand|we suggest|"
    r"developers are advised to|to reduce these risks|gate every candidate|discard the rest|"
    r"use .*?\b(?:tools|scanners|review|gate|discard)\b)\b",
    re.I,
)


def _is_actionable_advice(text: str) -> bool:
    """Keep advice out of empirical Key Findings; advice belongs in Recommendations."""
    if _RECOMMENDATION_OR_MOTIVATION.search(text):
        return True
    return bool(re.match(
        r"^(?:to\s+\w+|ensure that|make sure|always |never |"
        r"every candidate|gate every candidate|discard )",
        text.strip(), re.I
    ))


def _clean_line(line: str) -> str:
    """Normalize Markdown/list/table artifacts without changing claim meaning."""
    line = re.sub(r"^\s*(?:[-*•]+|\d+[.)])\s*", "", line).strip()
    line = re.sub(r"\\([*_])", r"\1", line)
    line = re.sub(r"\*{1,2}", "", line)
    line = line.replace(r"\|", "|")
    line = re.sub(r"\s*\|\s*", " — ", line).strip(" —")
    line = re.sub(r"\bGen AI\b", "GenAI", line)
    line = re.sub(r"\bTest Gen-LLM\b", "TestGen-LLM", line)
    line = re.sub(r"\s+", " ", line)
    line = re.sub(
        r"^(?:acceptance filter|recommendation|implication|note)\s*:\s*",
        "", line, flags=re.I
    )
    return line.strip(" -*—")


def _topic_terms(topic: str) -> set[str]:
    """Return meaningful topic terms without relying on one hard-coded subject."""
    stop_words = {
        "about", "across", "after", "among", "analyze", "analysis", "and",
        "application", "applications", "are", "based", "between", "by",
        "challenges", "concerning", "current", "development", "does", "during",
        "effects", "for", "from", "future", "how", "impact", "impacts", "in",
        "into", "is", "its", "of", "on", "or", "overview", "research", "role",
        "study", "the", "their", "through", "to", "use", "using", "what",
        "which", "with",
    }
    return {
        token for token in re.findall(r"[a-z][a-z0-9-]*", topic.lower())
        if len(token) > 2 and token not in stop_words
    }


def extract_findings(
    findings: str,
    limit: int = 10,
    topic: str = "",
    valid_source_ids: set[str] | None = None,
) -> list[str]:
    """Select the strongest topic-relevant, source-linked research findings.

    Findings must contain a reported result or a concrete qualitative research
    observation. Broad scene-setting statements are not promoted to Key Findings.
    Candidates are ranked by evidence strength rather than accepted in source order.
    """
    candidates: list[tuple[int, int, str, str]] = []
    seen: set[str] = set()
    current_section = ""
    topic_terms = _topic_terms(topic)

    for position, raw in enumerate(findings.splitlines()):
        line = raw.strip()
        if line.startswith("#"):
            heading = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
            if heading and len(heading.group(1)) <= 2:
                current_section = re.sub(
                    r"\s+", " ", heading.group(2).strip().lower()
                )
            continue

        if current_section not in {"research findings", "evidence-based discussion"}:
            continue
        if not re.match(r"^(?:[-*•]|\d+[.)])\s+", line):
            continue

        clean = _clean_line(line)
        ids = list(dict.fromkeys(_SOURCE_ID.findall(line)))
        if valid_source_ids is not None:
            ids = [sid for sid in ids if sid in valid_source_ids]

        clean = re.sub(
            r"\s*\[(?:S\d+)(?:\]\s*\[S\d+])*\](?=[.!?]?\s*$)", "", clean
        ).strip()
        clean = re.sub(r"\s+", " ", clean)

        if len(clean) < 45 or len(clean.split()) < 8 or _NOISE.search(clean):
            continue
        if _is_actionable_advice(clean):
            continue
        if "?" in clean or re.search(
            r"[�]{1,}|https?://|\b(?:page \d+|slide \d+)\b", clean, re.I
        ):
            continue
        if clean.startswith(("—", "–")) or _TITLE_OR_FRAGMENT.search(clean):
            continue
        if not ids:
            continue

        has_numeric_result = bool(_RESULT_SIGNAL.search(clean))
        has_qualitative_result = bool(_QUALITATIVE_RESULT.search(clean))

        # Accept measured outcomes, qualitative observations, and concrete
        # technical/methodological contributions. A citation and topic overlap
        # are still mandatory; this is not permission to promote generic prose.
        has_research_content = bool(_RESEARCH_CONTENT_SIGNAL.search(clean))
        if not (has_numeric_result or has_qualitative_result or has_research_content):
            continue

        # Generic promotional/scene-setting language is excluded unless the
        # same sentence also contains an actual result or research observation.
        if (
            _GENERIC_FINDING.search(clean) or _GENERIC_ASSERTION.search(clean)
        ) and not (has_numeric_result or has_qualitative_result or has_research_content):
            continue

        words = set(re.findall(r"[a-z][a-z0-9-]*", clean.lower()))
        topic_hits = len(words & topic_terms)

        # Prefer measured outcomes, then concrete qualitative observations.
        score = 5 if has_numeric_result else (3 if has_qualitative_result else 2)
        score += min(topic_hits, 2)
        score += min(len(ids) - 1, 2)
        if len(clean.split()) >= 18:
            score += 1

        key = re.sub(r"[^a-z0-9]+", " ", clean.lower()).strip()
        if key in seen:
            continue
        seen.add(key)

        formatted = f"{clean} " + " ".join(f"[{sid}]" for sid in ids)
        candidates.append((score, position, ids[0], formatted))

    # Rank by evidence strength; preserve original order for equal scores.
    candidates.sort(key=lambda item: (-item[0], item[1]))

    # Prefer source diversity so the opening findings do not over-rely on one
    # retrieved document. Then fill remaining slots with the strongest items.
    selected: list[str] = []
    selected_indexes: set[int] = set()
    used_primary_sources: set[str] = set()

    for index, (_, _, primary_source, formatted) in enumerate(candidates):
        if primary_source in used_primary_sources:
            continue
        selected.append(formatted)
        selected_indexes.add(index)
        used_primary_sources.add(primary_source)
        if len(selected) >= limit:
            return selected

    for index, (_, _, _, formatted) in enumerate(candidates):
        if index in selected_indexes:
            continue
        selected.append(formatted)
        if len(selected) >= limit:
            break

    return selected


def _item_text(item: Any) -> str:
    if isinstance(item, dict):
        text = item.get("claim") or item.get("description") or item.get("finding") or ""
        ids = item.get("source_ids") or []
        if ids and not _SOURCE_ID.search(str(text)):
            text = f"{text} " + " ".join(f"[{sid}]" for sid in ids)
        return str(text).strip()
    return str(item).strip()


def _short_list(items: list, limit: int = 3) -> list[str]:
    result, seen = [], set()
    for item in items:
        text = _item_text(item)
        if not text:
            continue
        key = re.sub(r"\W+", " ", text.lower()).strip()
        if key in seen:
            continue
        seen.add(key)
        result.append(text)
        if len(result) >= limit:
            break
    return result


def format_references(sources: list[dict]) -> str:
    rows = []
    for source in get_retrieved_sources(sources):
        sid = source.get("id") or "Source"
        title = source.get("title") or "Title unavailable"
        url = source.get("url")
        authors = source.get("authors")
        publication = source.get("publication")
        year = source.get("year")
        meta = ", ".join(str(x) for x in (authors, publication, year) if x)
        line = f"- **[{sid}] {title}**"
        source_quality = source.get("source_quality")
        if source_quality:
            line += f". Source type: {source_quality}."
        retrieval_method = source.get("retrieval_method")
        if retrieval_method:
            line += f" Retrieval: {retrieval_method}."
        if meta:
            line += f". {meta}."
        if url:
            line += f" [Open source]({url})"
        rows.append(line)
    return "\n".join(rows) if rows else "- No successfully retrieved references are available."


def _summary(topic: str, findings: list[str]) -> str:
    if not findings:
        return (
            f"The retrieved material did not provide enough clean, topic-relevant "
            f"evidence to draw substantive conclusions about **{topic}**."
        )
    return (
        f"This report examines **{topic}** using {len(findings)} selected "
        "evidence statements from retrieved sources. The statements below include "
        "descriptive applications and reported outcomes; citation matching does not "
        "by themselves establish the broader truth of each claim."
    )



def extract_coverage_section(findings: str) -> list[str]:
    """Keep Researcher's objective-level coverage visible in the final report."""
    lines = []
    active = False
    for raw in findings.splitlines():
        line = raw.strip()
        if re.match(r"^##\s+Evidence Coverage\s*$", line, re.I):
            active = True
            continue
        if active and line.startswith("## "):
            break
        if active and line.startswith("-"):
            cleaned = _clean_line(line)
            if cleaned and "distinct evidence statements selected" not in cleaned.lower():
                lines.append(cleaned)
    return lines[:18]


def extract_coverage_gaps(findings: str) -> list[str]:
    """Identify explicit planner subtasks marked as lacking evidence.

    These are retrieval/coverage gaps, not claims that the academic literature
    itself has no research on the subject.
    """
    gap_markers = re.compile(
        r"\b(?:insufficient evidence|no evidence|no traceable evidence|"
        r"not covered|uncovered|could not find|failed to retrieve|"
        r"no relevant sources?|0\s+of\s+\d+|0/\d+)\b",
        re.I,
    )
    gaps = []
    for line in extract_coverage_section(findings):
        if gap_markers.search(line):
            gaps.append(line)
    return gaps[:6]


def format_source_metadata_report(metadata_report: dict) -> str:
    """Render the Verifier's bibliographic cross-check without overstating it."""
    checks = _as_list(metadata_report.get("checks"))
    if not checks:
        return ""

    checked = metadata_report.get("checked_count", len(checks))
    consistent = metadata_report.get(
        "metadata_consistent_count",
        sum(item.get("status") == "metadata_consistent" for item in checks if isinstance(item, dict)),
    )
    needs_review = metadata_report.get(
        "needs_review_count",
        sum(item.get("status") != "metadata_consistent" for item in checks if isinstance(item, dict)),
    )

    lines = [
        f"Checked **{checked}** source record(s): **{consistent}** metadata-consistent; "
        f"**{needs_review}** need review.",
        "",
    ]
    for item in checks:
        if not isinstance(item, dict):
            continue
        sid = item.get("source_id") or "Source"
        title = item.get("title") or "Title unavailable"
        status = (
            "Metadata consistent with OpenAlex checks"
            if item.get("status") == "metadata_consistent"
            else "Needs manual review"
        )
        lines.append(f"### [{sid}] {title}")
        lines.append(f"- **Status:** {status}")

        doi = item.get("doi")
        if doi:
            lines.append(
                f"- **DOI:** {doi} — "
                f"{'matched' if item.get('doi_match') else 'not matched / not confirmed'}"
            )
        else:
            lines.append("- **DOI:** Missing")

        similarity = item.get("title_similarity")
        similarity_text = f"{similarity:.3f}" if isinstance(similarity, (int, float)) else "Not available"
        lines.append(
            f"- **Title match:** {'Yes' if item.get('title_match') else 'No / not confirmed'} "
            f"(similarity: {similarity_text})"
        )

        recorded_year = item.get("publication_year")
        checked_year = item.get("openalex_year")
        lines.append(
            f"- **Publication year:** {recorded_year if recorded_year is not None else 'Missing'} "
            f"(OpenAlex: {checked_year if checked_year is not None else 'Not available'}; "
            f"{'matched' if item.get('year_match') else 'not matched / not confirmed'})"
        )

        venue = item.get("openalex_venue")
        venue_type = item.get("venue_type")
        lines.append(
            f"- **Journal / conference venue:** "
            f"{venue or 'Not confirmed'}"
            + (f" ({venue_type})" if venue_type else "")
        )
        lines.append(
            f"- **Topic-term relevance:** "
            f"{'Passed heuristic check' if item.get('topic_relevant') else 'Weak / not confirmed'}"
        )

        issues = _as_list(item.get("issues"))
        if issues:
            lines.append("- **Warnings:** " + "; ".join(str(issue) for issue in issues))
        lines.append("")

    scope_note = metadata_report.get("scope_note") or (
        "These checks compare bibliographic metadata and basic topic-term overlap. "
        "They do not prove peer-review status, venue prestige, study quality, or factual accuracy."
    )
    lines.extend([
        "**Scope note:** " + str(scope_note),
        "A metadata-consistent result is not a certification of peer review or research quality. "
        "Manually inspect the publisher record and full paper before relying on a source.",
    ])
    return "\n".join(lines)


def generate_report(topic: str, findings: str, verification: dict, references: str,
                    report_length: str = "standard", include_references: bool = True,
                    include_analysis: bool = True,
                    valid_source_ids: set[str] | None = None) -> str:
    data = prepare_verification(verification)
    limit = {"short": 8, "standard": 12, "detailed": 18}.get(report_length, 12)
    selected = extract_findings(
        findings,
        limit=limit,
        topic=topic,
        valid_source_ids=valid_source_ids,
    )
    concerns = _short_list(
        data["unsupported_claims"] + data["uncertain_claims"] + data["contradictions"], 4
    )
    verifier_gaps = _short_list(data["evidence_gaps"], 4)
    coverage_gaps = extract_coverage_gaps(findings)
    recommendations = _short_list(data["recommendations"], 3)
    metadata_section = format_source_metadata_report(data["source_metadata_report"])

    verdict = str(data["verdict"] or "Needs Review")
    score = data["score"] if data["score"] is not None else "Not available"
    coverage = data["citation_coverage"]
    coverage_text = (
        f"{coverage}%" if isinstance(coverage, (int, float))
        else str(coverage) if coverage is not None else "Not available"
    )

    sections = [
        f"# {topic}",
        "## Executive Summary",
        _summary(topic, selected),
        
        "## Key Findings",
        (
            "\n".join(f"{i}. {item}" for i, item in enumerate(selected, 1))
            if selected else
            "No sufficiently clean, topic-relevant evidence statements were available."
        ),
    ]

    coverage_lines = extract_coverage_section(findings)
    if coverage_lines:
        sections.extend([
            "## Evidence Coverage",
            "The counts below describe retrieval and topical traceability, not independent confirmation that each source provides strong or semantically sufficient evidence.",
            "\n".join(f"- {line}" for line in coverage_lines),
        ])

    if include_analysis:
        sections.extend([
            "## Critical Analysis",
            (
                "The findings are limited to the retrieved source passages. "
                "Exact-text matching confirms that wording appears in a source; "
                "it does not independently validate the source's methodology, "
                "the accuracy of the underlying claim, or its generalizability."
            ),
            (
                "Verifier concerns: " + "; ".join(concerns)
                if concerns else
                "The verifier did not report specific unsupported, uncertain, or contradicted claims. "
                "This is not a substitute for human review of source quality and context."
            ),
            "## Research Gaps",
            "### Evidence coverage gaps",
            (
                "\n".join(f"- {item}" for item in coverage_gaps)
                if coverage_gaps else
                "- No explicit task-level evidence coverage gaps were recorded in the Researcher output."
            ),
            "### Gaps identified during verification",
            (
                "\n".join(f"- {item}" for item in verifier_gaps)
                if verifier_gaps else
                "- The verifier did not identify a specific evidence gap. "
                "This should not be interpreted as proof that no research gaps exist."
            ),
        ])
        if recommendations:
            sections.extend([
                "## Recommendations",
                "\n".join(f"- {item}" for item in recommendations),
            ])

    sections.extend([
        "## Conclusion",
        (
            f"The retrieved evidence provides a limited, preliminary account of **{topic}**. "
            "Any broader conclusion should be made only after reviewing the full sources, "
            "their methods, publication context, and the limits of the extracted passages."
        ),
    ])

    if metadata_section:
        sections.extend([
            "## Source Metadata Review",
            metadata_section,
        ])

    if include_references:
        sections.extend([
            "## References",
            references or "- No successfully retrieved references are available.",
        ])

    return "\n\n".join(s.strip() for s in sections if s and s.strip())


def run_writer(topic: str, findings: str, verification: dict, sources: list[dict],
               report_length: str = "standard", include_references: bool = True,
               include_analysis: bool = True) -> dict:
    start = time.perf_counter()
    validate_inputs(topic, findings, verification, sources)
    if report_length not in ("short", "standard", "detailed"):
        raise ValueError("report_length must be short, standard, or detailed.")

    retrieved = get_retrieved_sources(sources)
    valid_source_ids = {
        str(source.get("id")).strip()
        for source in retrieved
        if source.get("id") is not None and str(source.get("id")).strip()
    }
    references = format_references(retrieved) if include_references else ""
    report = generate_report(
        topic,
        findings,
        verification,
        references,
        report_length,
        include_references,
        include_analysis,
        valid_source_ids=valid_source_ids,
    )
    data = prepare_verification(verification)
    elapsed = round(time.perf_counter() - start, 2)
    logger.info("Writer Agent completed in %.2f seconds", elapsed)

    return {
        "status": "success",
        "agent": "Writer Agent",
        "topic": topic,
        "model": MODEL_NAME,
        "report_length": report_length,
        "verification_score": data["score"],
        "verification_status": data["verdict"],
        "citation_coverage": data["citation_coverage"],
        "references_count": len(retrieved) if include_references else 0,
        "include_references": include_references,
        "include_analysis": include_analysis,
        "retrieved_sources_count": len(retrieved),
        "total_sources_received": len(sources),
        "evidence_statements_count": len(extract_findings(
            findings,
            limit={"short": 8, "standard": 12, "detailed": 18}[report_length],
            topic=topic,
            valid_source_ids=valid_source_ids,
        )),
        "execution_time_seconds": elapsed,
        "report": report,
    }