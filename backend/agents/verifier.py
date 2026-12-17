import json
import logging
import re
import time
from typing import Any

import ollama


logger = logging.getLogger("researchforge.verifier")
MODEL_NAME = "qwen2.5:3b"

MAX_CLAIMS = 12
MAX_CHARS_PER_SOURCE = 7000  # same limit as the Researcher
NUM_CTX = 4096
NUM_PREDICT = 650


def validate_inputs(findings: str, sources: list[dict]) -> None:
    """Validate the report text; empty evidence is handled as a partial result."""
    if not isinstance(findings, str) or not findings.strip():
        raise ValueError("Research findings cannot be empty.")
    if not isinstance(sources, list):
        raise ValueError("Sources must be provided as a list.")


def _source_sort_key(value: str) -> tuple[int, str]:
    match = re.fullmatch(r"S(\d+)", str(value))
    return (int(match.group(1)), str(value)) if match else (10**9, str(value))


def check_citations(findings: str, sources: list[dict]) -> dict:
    available = {
        str(s.get("id")) for s in sources
        if isinstance(s, dict) and s.get("id")
        and s.get("retrieved")
        and any(
            isinstance(s.get(field), str) and s[field].strip()
            for field in ("content", "full_text", "abstract", "raw_content")
        )
    }
    cited = set(re.findall(r"\[(S\d+)\]", findings))
    valid = sorted(cited & available, key=_source_sort_key)
    invalid = sorted(cited - available, key=_source_sort_key)
    uncited = sorted(available - cited, key=_source_sort_key)
    return {
        "available_source_ids": sorted(available, key=_source_sort_key),
        "cited_source_ids": sorted(cited, key=_source_sort_key),
        "valid_citations": valid,
        "invalid_citations": invalid,
        "uncited_sources": uncited,
        # Coverage measures whether citations actually used in the findings
        # resolve to retrieved sources. Unused retrieved sources are not
        # missing citations; they are simply omitted from the report.
        "citation_coverage": round(len(valid) / len(cited), 2) if cited else 0.0,
        "citation_check_passed": bool(valid) and not invalid,
    }


def extract_claims(findings: str, max_claims: int = MAX_CLAIMS) -> list[str]:
    """Extract individual factual bullets from the requested findings sections.

    Only level-two headings change the active section. This is important because
    Researcher output uses level-three headings (for example, "Healthcare
    Applications") to group bullets inside the level-two "Research Findings"
    section.
    """
    claims: list[str] = []
    active_section = ""
    accepted_sections = {"research findings", "evidence-based discussion"}
    noise_patterns = (
        r"^keywords?\s*:",
        r"^additional key words and phrases\b",
        r"^(?:rq\s*\d+|research question)\s*:",
        r"^mesh terms?\s*:",
        r"^this (?:narrative )?(?:review|article|study) aims? to ",
        r"^(?:this|the) (?:review|article|study) (?:provides|presents|offers) (?:a |an )?(?:timely |comprehensive )?(?:overview|review|summary)",
        r"^it (?:aims|seeks|intends|elucidates) ",
        r"^specifically, this (?:study|review|article) investigates ",
        r"^this review paper provides ",
        r"^the aim of this (?:study|review) ",
        r"^the objective of this (?:study|review) ",
        r"^we (?:conducted|searched|reviewed|aimed|sought) ",
        r"^databases? such as ",
        r"^the article (?:organizes|aims|seeks|intends) ",
        r"^the outcome of this (?:survey|review|study) ",
        r"^generative ai in medical practice\s*:",
        r"^copyright", r"^©", r"^pmid\b", r"^doi\b",
        r"^in this (?:review|article|study),",
        r"^this report ",
        r"^findings are grouped ",
        r"^the findings are grouped ",
        r"^no (?:separate )?(?:objective|finding|claim)s? ",
    )
    for raw in findings.splitlines():
        line = raw.strip()
        if not line:
            continue

        heading = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if heading:
            level = len(heading.group(1))
            # Ignore category headings (###) and deeper headings. They remain
            # inside the current level-two section.
            if level <= 2:
                active_section = re.sub(r"\s+", " ", heading.group(2)).strip().lower()
            continue

        if active_section not in accepted_sections:
            continue
        if not re.match(r"^[-*+]\s+", line):
            continue

        claim = re.sub(r"^[-*+]\s+", "", line)
        claim = re.sub(r"\*\*(.*?)\*\*", r"\1", claim)
        claim = re.sub(r"`([^`]*)`", r"\1", claim)
        claim = re.sub(r"\s*\[(?:S\d+|Needs evidence review)\]", "", claim)
        claim = re.sub(r"\s+", " ", claim).strip(" -•\t")
        claim = re.sub(
            r"^(?:background|objective|objectives|methods?|results|conclusions?)\s*:\s*",
            "", claim, flags=re.IGNORECASE
        ).strip()
        if len(claim) < 25 or (claim.endswith(":") and len(claim) < 90):
            continue
        if "?" in claim or re.match(r"^(?:rq\s*\d+|research question|additional key words|keywords?|key words)\s*[:.]", claim, re.I):
            continue

        lower = claim.lower()
        if any(re.search(pattern, lower) for pattern in noise_patterns):
            continue
        if re.match(r"^(?:s\d+\s*:|references?\b)", lower):
            continue
        if claim not in claims:
            claims.append(claim)
        if len(claims) >= max_claims:
            break

    return claims


def _source_records(sources: list[dict]) -> list[dict]:
    records = []
    for source in sources:
        if not isinstance(source, dict) or not source.get("retrieved"):
            continue
        content = (
            source.get("content")
            or source.get("full_text")
            or source.get("abstract")
            or source.get("raw_content")
            or ""
        )
        if not isinstance(content, str) or not content.strip():
            continue
        records.append({
            "id": str(source.get("id", "")),
            "title": str(source.get("title", "")),
            "url": str(source.get("url", "")),
            "content": content.strip()[:MAX_CHARS_PER_SOURCE],
        })
    return records


_STOPWORDS = {
    "about", "after", "again", "also", "among", "being", "both", "could",
    "does", "each", "from", "have", "into", "more", "most", "other",
    "over", "such", "than", "that", "their", "them", "there", "these",
    "they", "this", "those", "through", "using", "very", "what", "when",
    "where", "which", "while", "with", "within", "would", "your", "healthcare",
    "generative", "artificial", "intelligence", "health", "helps", "help",
    "used", "uses", "support", "supports", "based", "can", "into", "from",
}


def _tokens(text: str) -> set[str]:
    return {
        token for token in re.findall(r"[a-zA-Z]{3,}", text.lower())
        if token not in _STOPWORDS
    }


def _sentences(text: str) -> list[str]:
    cleaned = re.sub(r"\s+", " ", text)
    return [
        part.strip(" \t\r\n-•")
        for part in re.split(r"(?<=[.!?])\s+|\n+", cleaned)
        if len(part.strip()) >= 25
    ]


def _find_evidence(claim: str, source_records: list[dict]) -> list[dict]:
    """
    Find source excerpts using deterministic term overlap.
    This is a retrieval aid, not a truth judgement.
    """
    claim_terms = _tokens(claim)
    if not claim_terms:
        return []

    matches = []
    for source in source_records:
        best = None
        for sentence in _sentences(source["content"]):
            sentence_terms = _tokens(sentence)
            if not sentence_terms:
                continue
            overlap = len(claim_terms & sentence_terms)
            recall = overlap / len(claim_terms)
            precision = overlap / len(sentence_terms)
            # Favour a concise sentence that covers a meaningful share of
            # claim terms, without requiring every word to be repeated.
            score = (2 * recall * precision / (recall + precision)) if recall + precision else 0
            if best is None or score > best["match_score"]:
                best = {
                    "source_id": source["id"],
                    "title": source["title"],
                    "excerpt": sentence[:420],
                    "match_score": round(score, 3),
                    "matched_terms": sorted(claim_terms & sentence_terms),
                }
        if best and best["match_score"] >= 0.18 and len(best["matched_terms"]) >= 2:
            matches.append(best)

    return sorted(matches, key=lambda x: x["match_score"], reverse=True)


def _normalize_for_exact_match(text: str) -> str:
    """Normalize punctuation/whitespace while preserving word order."""
    text = re.sub(r"\s*\[(?:S\d+|Needs evidence review)\]", "", text or "")
    text = re.sub(r"[*`#>]", " ", text)
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def _find_exact_evidence(claim: str, source_records: list[dict]) -> dict | None:
    """Find a verbatim/near-verbatim sentence match without an LLM call."""
    normalized_claim = _normalize_for_exact_match(claim)
    if len(normalized_claim.split()) < 5:
        return None

    for source in source_records:
        for sentence in _sentences(source["content"]):
            normalized_sentence = _normalize_for_exact_match(sentence)
            if normalized_claim and normalized_claim in normalized_sentence:
                return {
                    "source_id": source["id"],
                    "title": source["title"],
                    "excerpt": sentence[:420],
                    "match_type": "exact_text_match",
                }
    return None


def _build_ai_prompt(topic: str, claim: str, evidence_matches: list[dict]) -> str:
    evidence_text = "\n".join(
        f"{m['source_id']} | {m['excerpt']}" for m in evidence_matches[:4]
    )
    return f"""Assess ONE research claim against the exact evidence excerpts.

TOPIC: {topic}
CLAIM: {claim}

EXACT SOURCE EXCERPTS:
{evidence_text if evidence_text else "No relevant excerpt was retrieved."}

Return compact JSON:
{{"classification":"supported|unsupported|contradicted|uncertain","source_id":"S1","quote":"exact words copied from the excerpt","reason":"one short sentence"}}

Rules:
- Supported: excerpt directly supports the claim.
- Unsupported: no excerpt supports the claim; absence is not contradiction.
- Contradicted: an excerpt explicitly states the opposite.
- Uncertain: evidence is ambiguous or indirect.
- The quote must be copied exactly from one excerpt. If no exact quote supports your decision, use an empty quote and choose uncertain.
- Do not infer that a claim is false because details are missing.
- JSON only.
"""


def _run_ai_for_claim(topic: str, claim: str, matches: list[dict]) -> dict:
    prompt = _build_ai_prompt(topic, claim, matches)
    response = ollama.chat(
        model=MODEL_NAME,
        messages=[
            {
                "role": "system",
                "content": "You are a cautious evidence reviewer. Return only compact valid JSON.",
            },
            {"role": "user", "content": prompt},
        ],
        format="json",
        options={
            "temperature": 0,
            "num_ctx": NUM_CTX,
            "num_predict": 220,
        },
        keep_alive="5m",
    )
    raw = response.get("message", {}).get("content", "").strip()
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("AI claim review did not return a JSON object.")
    return data


def _validate_ai_decision(
    decision: dict,
    matches: list[dict],
    allowed_ids: set[str],
) -> dict:
    classification = str(decision.get("classification", "uncertain")).lower()
    if classification not in {"supported", "unsupported", "contradicted", "uncertain"}:
        classification = "uncertain"

    source_id = str(decision.get("source_id", ""))
    quote = decision.get("quote", "")
    reason = decision.get("reason", "")
    if not isinstance(quote, str):
        quote = ""
    if not isinstance(reason, str):
        reason = ""

    # A model decision is accepted only when its quoted evidence is an exact
    # substring of the retrieved excerpt and the source ID is valid.
    exact_match = next(
        (
            match for match in matches
            if match["source_id"] == source_id
            and quote.strip()
            and quote.strip() in match["excerpt"]
        ),
        None,
    )

    if classification in {"supported", "contradicted"}:
        if source_id not in allowed_ids or exact_match is None:
            classification = "uncertain"
            exact_match = None

    if classification == "unsupported" and matches:
        # Relevant source evidence exists. A small model's unsupported label
        # is not trusted when deterministic retrieval found relevant excerpts.
        classification = "uncertain"

    return {
        "classification": classification,
        "source_id": exact_match["source_id"] if exact_match else None,
        "evidence": exact_match["excerpt"] if exact_match else None,
        "reason": reason.strip() or "The available evidence was insufficient for a confident decision.",
    }



def _run_ai_for_claims(topic: str, items: list[dict]) -> list[dict]:
    """Review several claims in one local-model call to reduce CPU overhead."""
    payload = [
        {
            "claim_index": item["index"],
            "claim": item["claim"],
            "evidence": [
                {"source_id": match["source_id"], "excerpt": match["excerpt"]}
                for match in item["matches"][:3]
            ],
        }
        for item in items
    ]
    prompt = f"""Review each research claim only against its supplied source excerpts.
TOPIC: {topic}
CLAIMS AND EVIDENCE:
{json.dumps(payload, ensure_ascii=False)}

Return JSON only:
{{"reviews":[{{"claim_index":1,"classification":"supported|unsupported|contradicted|uncertain","source_id":"S1","quote":"exact excerpt text","reason":"one short sentence"}}]}}

Rules:
- supported means the excerpt directly supports the whole claim.
- contradicted means the excerpt explicitly states the opposite.
- unsupported means checked evidence does not support the claim.
- uncertain means evidence is ambiguous, incomplete, or indirect.
- Missing information is never a contradiction.
- The quote must be an exact substring of the selected excerpt.
- If no exact quote justifies a decision, choose uncertain with an empty quote.
- Do not use outside knowledge. Return one review per claim_index.
"""
    response = ollama.chat(
        model=MODEL_NAME,
        messages=[
            {"role": "system", "content": "You are a cautious research evidence reviewer. Return only valid JSON."},
            {"role": "user", "content": prompt},
        ],
        format="json",
        options={"temperature": 0, "num_ctx": NUM_CTX, "num_predict": NUM_PREDICT},
        keep_alive="5m",
    )
    data = json.loads(response.get("message", {}).get("content", ""))
    if not isinstance(data, dict) or not isinstance(data.get("reviews"), list):
        raise ValueError("AI batch review did not return a reviews list.")
    return data["reviews"]


def _make_claim_record(claim: str, decision: dict) -> dict:
    record = {"claim": claim, "reason": decision["reason"]}
    if decision.get("source_id"):
        record["source_ids"] = [decision["source_id"]]
        record["evidence"] = decision.get("evidence")
    return record


def run_verifier(topic: str, findings: str, sources: list[dict]) -> dict:
    """
    Hybrid verification:
    1. Python retrieves relevant excerpts from each source.
    2. Ollama reviews each claim against those exact excerpts.
    3. Model decisions are accepted only when backed by an exact source quote.
    4. Score is calculated from accepted claim classifications, not the model's score.
    """
    start = time.perf_counter()
    validate_inputs(findings, sources)

    citation_report = check_citations(findings, sources)
    claims = extract_claims(findings)
    source_records = _source_records(sources)
    allowed_ids = {s["id"] for s in source_records if s["id"]}

    # Do not crash the complete workflow when scholarly discovery or retrieval
    # returns no usable evidence. Report the evidence gap honestly and let the
    # caller display a partial result instead of attempting unsupported review.
    if not source_records:
        elapsed = round(time.perf_counter() - start, 2)
        uncertain = [
            {
                "claim": claim,
                "reason": "No successfully retrieved scholarly source content was available to assess this claim.",
            }
            for claim in claims
        ]
        summary = (
            "Verification could not be performed because the Researcher Agent "
            "did not provide any successfully retrieved source content. "
            "No claims have been marked as supported or contradicted."
        )
        ai_report = {
            "overall_score": 0,
            "verdict": "Needs Review",
            "traceability_status": "No source evidence available; human review required",
            "supported_claims": [],
            "unsupported_claims": [],
            "contradictions": [],
            "uncertain_claims": uncertain,
            "missing_citations": [
                f"Invalid citation: {source_id}"
                for source_id in citation_report["invalid_citations"]
            ],
            "evidence_gaps": [
                "No academic source content was successfully retrieved."
            ],
            "recommendations": [
                "Retry scholarly discovery after checking provider availability and rate limits.",
                "Do not treat the generated findings as evidence-backed until sources are retrieved.",
            ],
            "summary": summary,
            "claim_extraction_note": (
                "No individual factual bullets were found under Research Findings or "
                "Evidence-Based Discussion; verification was not performed."
                if not claims else None
            ),
            "verification_method": (
                "Verification skipped because no successfully retrieved source content "
                "was available. No factual accuracy or source-quality assessment was made."
            ),
            "score_label": "Textual traceability score (not a factual accuracy or source-quality score)",
            "human_review_required": True,
            "claim_count": len(claims),
            "ai_failures": [],
        }
        return {
            "status": "partial",
            "agent": "Verifier Agent",
            "topic": topic,
            "model": MODEL_NAME,
            "overall_score": 0,
            "verdict": "Needs Review",
            "citation_report": citation_report,
            "ai_verification": ai_report,
            "evidence_map": [
                {"claim": claim, "matched_sources": [], "matching_note": "No source content was retrieved; no verification performed."}
                for claim in claims
            ],
            "error": "No successfully retrieved source content was available for verification.",
            "execution_time_seconds": elapsed,
        }

    supported = []
    unsupported = []
    contradictions = []
    uncertain = []
    evidence_map = []
    ai_failures = []

    prepared = []
    for index, claim in enumerate(claims, start=1):
        exact_match = _find_exact_evidence(claim, source_records)
        matches = _find_evidence(claim, source_records)
        evidence_map.append({
            "claim": claim,
            "matched_sources": [exact_match] if exact_match else matches[:3],
            "matching_note": (
                "Exact text match."
                if exact_match
                else "Lexical retrieval candidates only; these are not verified support."
            ),
        })
        prepared.append({
            "index": index,
            "claim": claim,
            "exact_match": exact_match,
            "matches": matches,
        })

    # Review non-verbatim claims together to avoid one slow model call per claim.
    review_items = [
        item for item in prepared
        if not (item["exact_match"] and item["exact_match"]["source_id"] in allowed_ids)
    ]
    ai_decisions = {}
    if review_items:
        try:
            for review in _run_ai_for_claims(topic, review_items):
                if isinstance(review, dict):
                    try:
                        ai_decisions[int(review.get("claim_index"))] = review
                    except (TypeError, ValueError):
                        continue
        except Exception as exc:
            logger.warning("Batched AI claim review failed: %s", exc)
            ai_failures.append(str(exc))

    for item in prepared:
        claim = item["claim"]
        exact_match = item["exact_match"]
        matches = item["matches"]

        if exact_match and exact_match["source_id"] in allowed_ids:
            decision = {
                "classification": "supported",
                "source_id": exact_match["source_id"],
                "evidence": exact_match["excerpt"],
                "reason": "The claim matches the retrieved source text verbatim.",
            }
        elif item["index"] in ai_decisions:
            # Keep source attribution only when the model's source ID and
            # verbatim quote were both validated against the supplied excerpt.
            # A lexical overlap is a retrieval hint, not proof that this source
            # supports the claim; falling back to matches[0] caused false
            # source-to-claim attribution.
            decision = _validate_ai_decision(
                ai_decisions[item["index"]],
                matches,
                allowed_ids,
            )
        else:
            decision = {
                "classification": "uncertain",
                "source_id": matches[0]["source_id"] if matches else None,
                "evidence": matches[0]["excerpt"] if matches else None,
                "reason": (
                    "AI semantic review was unavailable; related source text was retrieved "
                    "but support could not be established."
                    if matches else
                    "No sufficiently relevant source excerpt was found for this claim."
                ),
            }

        record = _make_claim_record(claim, decision)
        if decision["classification"] == "supported":
            supported.append(record)
        elif decision["classification"] == "unsupported":
            unsupported.append(record)
        elif decision["classification"] == "contradicted":
            contradictions.append(record)
        else:
            uncertain.append(record)

    total = len(claims)
    # Only claims with an exact-quote-backed semantic decision count as
    # supported. Uncertain claims remain in the denominator.
    score = round(100 * len(supported) / total) if total else 0

    missing_citations = [
        f"Invalid citation: {source_id}"
        for source_id in citation_report["invalid_citations"]
    ]
    citation_problem = bool(
        citation_report["invalid_citations"]
        or not citation_report["valid_citations"]
    )

    # Exact text presence and citation resolution establish traceability only.
    # This verifier does not independently assess source methodology, publication
    # quality, study design, or whether a claim generalizes beyond its source.
    # Therefore it must never label a report factually "Verified" on text matching
    # alone, even when every extracted claim is verbatim.
    verdict = "Needs Review"
    if total and score >= 80 and not citation_problem and not uncertain and not unsupported and not contradictions:
        traceability_status = "High textual traceability; human factual review required"
    elif total and score >= 50:
        traceability_status = "Partial textual traceability; human factual review required"
    else:
        traceability_status = "Low or unestablished textual traceability; human factual review required"

    status = "success" if not ai_failures else "partial"
    summary = (
        f"{len(supported)} of {total} extracted claims matched retrieved source text "
        f"verbatim; {len(unsupported)} unsupported, {len(contradictions)} contradicted, "
        f"and {len(uncertain)} uncertain. This is a traceability result, not proof "
        f"of factual accuracy or source quality."
    )
    if ai_failures:
        summary += " Some claim reviews could not be completed."

    elapsed = round(time.perf_counter() - start, 2)
    ai_report = {
        "overall_score": score,
        "verdict": verdict,
        "traceability_status": traceability_status,
        "supported_claims": supported,
        "unsupported_claims": unsupported,
        "contradictions": contradictions,
        "uncertain_claims": uncertain,
        "missing_citations": missing_citations,
        "evidence_gaps": [
            f"Semantic review remains uncertain for: {item['claim']}"
            for item in uncertain
        ],
        "recommendations": [
            "Add inline [S#] citations to factual findings."
        ] if citation_problem else [],
        "summary": summary,
        "claim_extraction_note": (
            "No individual factual bullets were found under Research Findings or "
            "Evidence-Based Discussion; verification was not performed."
            if not claims else None
        ),
        "verification_method": (
            "Deterministic verbatim text matching; term-overlap matches remain uncertain. "
            "This checks whether wording can be traced to retrieved passages. It does not "
            "validate source credibility, peer-review status, methodology, sample quality, "
            "causality, or independent factual truth."
        ),
        "score_label": "Textual traceability score (not a factual accuracy or source-quality score)",
        "human_review_required": True,
        "claim_count": total,
        "ai_failures": ai_failures,
    }

    return {
        "status": status,
        "agent": "Verifier Agent",
        "topic": topic,
        "model": MODEL_NAME,
        "overall_score": score,
        "verdict": verdict,
        "citation_report": citation_report,
        "ai_verification": ai_report,
        "evidence_map": evidence_map,
        "error": None,
        "execution_time_seconds": elapsed,
    }