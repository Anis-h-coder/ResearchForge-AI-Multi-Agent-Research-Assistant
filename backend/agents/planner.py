
import re
import time
import logging
from llm_client import ollama


logger = logging.getLogger("researchforge.planner")

MODEL_NAME = "Gemini primary / Groq fallback"


RESEARCH_SETTINGS = {
    "quick": {
        "tasks": 3,
        "subtasks": 2,
        "max_tokens": 1800,
    },
    "standard": {
        "tasks": 4,
        "subtasks": 2,
        "max_tokens": 2600,
    },
    "deep": {
        "tasks": 5,
        "subtasks": 3,
        "max_tokens": 3800,
    },
}


def validate_inputs(
    topic: str,
    depth: str,
    domains: list[str] | None,
    source_count: int,
) -> None:
    if not isinstance(topic, str) or len(topic.strip()) < 3:
        raise ValueError("A valid research topic is required.")

    if depth not in RESEARCH_SETTINGS:
        raise ValueError(
            "Research depth must be quick, standard, or deep."
        )

    if not isinstance(source_count, int) or source_count < 1:
        raise ValueError(
            "Source count must be a positive integer."
        )

    if domains is not None:
        if not isinstance(domains, list):
            raise ValueError("Domains must be a list.")

        if not all(
            isinstance(domain, str) and domain.strip()
            for domain in domains
        ):
            raise ValueError("Every domain must be a non-empty string.")


def build_research_prompt(
    topic: str,
    depth: str,
    domains: list[str],
    source_count: int,
    include_references: bool,
    include_analysis: bool,
) -> str:

    settings = RESEARCH_SETTINGS[depth]

    task_count = settings["tasks"]
    subtask_count = settings["subtasks"]

    domain_text = ", ".join(domains) if domains else "General"

    optional_sections = []

    if include_references:
        optional_sections.append("""
## References and Source Strategy

- Identify appropriate academic databases, official documentation,
  technical publications, and credible primary sources.
- Explain the preferred source-quality criteria.
- Distinguish primary research from secondary sources.
- Do not invent paper titles, authors, publication years, or URLs.
- The requested source count is a collection target, not
  a list of sources already retrieved.
""")

    if include_analysis:
        optional_sections.append("""
## Critical Evaluation

- Identify methodological limitations.
- Consider conflicting findings and alternative explanations.
- Identify research gaps.
- Explain potential biases and limitations in available evidence.
- Identify unanswered research questions.
""")

    optional_text = "\n".join(optional_sections)

    return f"""
You are the senior Research Planning Agent of ResearchForge AI.

Your responsibility is to create a rigorous, topic-specific,
evidence-driven research plan.

RESEARCH TOPIC:
{topic}

RESEARCH DEPTH:
{depth}

SELECTED DOMAINS:
{domain_text}

TARGET SOURCE COUNT:
{source_count}

TASK REQUIREMENTS:

Generate EXACTLY {task_count} independent research tasks.

Each task must contain:

1. A specific and meaningful research title.
2. One clear research objective.
3. EXACTLY {subtask_count} numbered research questions.

SUBTASK REQUIREMENTS:

- Every subtask must investigate a distinct question.
- Each question must be independently researchable.
- Identify the relevant population, technology, environment,
  dataset, industry, or context where appropriate.
- Include measurable outcomes and comparison dimensions
  whenever credible evidence supports them.
- Accept qualitative evidence when numerical measurements
  are unavailable.
- Avoid duplicate or overlapping questions.
- Do not generate generic questions.
- Do not use placeholder text or copy the example labels below.
- Never use titles such as "Specific Research Title".
- Never use question text such as "First specific research question".
- Write the actual title and actual research question for this topic.

DOMAIN ADAPTATION:

Adapt the research methodology to the actual topic.

For computer science and AI:
Consider algorithms, architectures, datasets, model performance,
evaluation metrics, computational efficiency, and limitations.

For healthcare:
Consider clinical outcomes, populations, study design,
patient safety, and evidence quality.

For business and economics:
Consider organizational outcomes, costs, productivity,
market conditions, and measurable performance.

For other domains:
Identify the relevant discipline-specific research methods,
evaluation criteria, and evidence sources.

These examples are guidance only.
Do not force unrelated methodologies into the research topic.

TOPIC SCOPE AND COHERENCE (CRITICAL):

- Treat the exact RESEARCH TOPIC as the controlling scope of the entire plan.
- Every task title, objective, and subtask must investigate the same central
  subject stated in the research topic.
- Selected domains are supporting classification/context only. They are NOT
  permission to introduce additional industries, populations, or applications
  that the topic did not ask to investigate.
- Do not turn a focused topic into a general survey of unrelated sectors.
  For example, a topic about Generative AI in software engineering must not
  produce tasks about customer service, supply chains, or employee operations.
- Only include a sector or application when it is explicitly named in the
  research topic or is clearly necessary to investigate that topic.
- Tasks may examine different dimensions (methods, adoption, performance,
  risks, evaluation, limitations), but each dimension must remain anchored
  to the same topic.
- Before returning the plan, check every task and subtask against the exact
  research topic. Rewrite any item that could not reasonably help answer it.
- Do not broaden the topic merely to fill the required number of tasks.
  If the topic is narrow, create distinct research dimensions within that
  narrow scope instead of inventing unrelated subject areas.

RESEARCH QUALITY RULES:

- Avoid unsupported assumptions.
- Avoid fabricated numerical targets.
- Do not present research questions as established findings.
- Do not invent research papers or citations.
- Prefer specific, evidence-based questions.
- Maintain a logical progression between research tasks.
- Ensure every task directly relates to the research topic.
- Do not repeat the same question using different wording.

REQUIRED OUTPUT FORMAT:

Return these sections in this order:
- # Research Plan
- ## Research Overview
- ## Research Objectives
- ## Research Tasks
- Optional sections requested above
- ## Research Methodology
- ## Expected Outcome

Under Research Tasks, create task headings using this syntax:
### Task 1: followed immediately by a real, topic-specific title
Then include one line beginning **Objective:** followed by the real objective.
Then include **Subtasks:** followed by exactly {subtask_count} numbered research questions.
Repeat for task numbers 2 through {task_count}.

IMPORTANT: The words after each task number must be an actual research title, not instructions or a template label. Every objective and numbered item must contain fully written content. Do not print these instructions in the answer.

{optional_text}

## Research Methodology

Explain the appropriate approach for collecting,
analyzing, and comparing evidence.

## Expected Outcome

Describe the expected research contributions
without inventing findings.

STRICT OUTPUT RULES:

- Generate EXACTLY {task_count} tasks.
- Generate EXACTLY {subtask_count} subtasks per task.
- Never output placeholder questions or generic task titles.
- Never copy example wording such as "Specific Research Title" or
  "First specific research question".
- Each title must name the actual subject, method, outcome, or context.
- Each research question must be concrete enough to guide source retrieval.
- Never add extra research tasks.
- Do not fabricate citations, papers, authors, or findings.
- Return clean Markdown only.
"""


def _is_placeholder_or_generic(value: str, kind: str) -> bool:
    """Reject template labels and vague research wording."""
    text = re.sub(r"\s+", " ", value or "").strip()
    normalized = re.sub(r"[^a-z0-9 ]", "", text.lower())

    placeholder_phrases = {
        "title": (
            "specific research title",
            "research title",
            "task title",
            "title",
            "insert title",
            "enter title",
        ),
        "objective": (
            "one clear research objective",
            "one sentence objective",
            "objective",
            "insert objective",
        ),
        "question": (
            "first specific research question",
            "second specific research question",
            "one specific independently researchable question",
            "specific research question",
            "research question",
            "insert question",
        ),
    }

    if normalized in placeholder_phrases[kind]:
        return True

    if re.search(
        r"\[(?:.*?(?:title|objective|question|author|year|placeholder).*?)\]",
        text,
        re.IGNORECASE,
    ):
        return True

    if kind == "title":
        vague_starts = (
            "an overview of",
            "a study of",
            "research on",
            "impact of the topic",
            "specific research",
        )
        if len(text.split()) < 4 or normalized.startswith(vague_starts):
            return True

    if kind == "question":
        # Common question wording is not automatically generic.
        # Reject only very short questions; specificity is assessed
        # from the actual context and measurable subject of the question.
        if len(text.split()) < 8:
            return True

    if kind == "objective" and len(text.split()) < 7:
        return True

    return False


def validate_plan_structure(
    content: str,
    depth: str,
) -> tuple[bool, list[str]]:
    """Validate task count, task specificity, and subtask quality."""
    settings = RESEARCH_SETTINGS[depth]
    expected_tasks = settings["tasks"]
    expected_subtasks = settings["subtasks"]
    issues = []

    task_matches = list(
        re.finditer(
            r"(?im)^###\s*Task\s+\d+\s*:\s*(.+?)\s*$",
            content,
        )
    )

    if len(task_matches) != expected_tasks:
        issues.append(
            f"Expected {expected_tasks} tasks, but received {len(task_matches)}."
        )

    seen_questions = set()

    for index, match in enumerate(task_matches):
        task_number = index + 1
        title = match.group(1).strip()

        if _is_placeholder_or_generic(title, "title"):
            issues.append(
                f"Task {task_number} has a generic or placeholder title: {title}"
            )

        start = match.start()
        end = (
            task_matches[index + 1].start()
            if index + 1 < len(task_matches)
            else len(content)
        )
        task_content = content[start:end]

        objective = re.search(
            r"(?im)^\*\*Objective:\*\*\s*(.+)$",
            task_content,
        )

        if not objective or _is_placeholder_or_generic(
            objective.group(1) if objective else "",
            "objective",
        ):
            issues.append(
                f"Task {task_number} has a missing, generic, or incomplete objective."
            )

        subtask_section = re.search(
            r"(?ims)^\*\*Subtasks:\*\*\s*(.*?)(?=^##|^###|\Z)",
            task_content,
        )

        if not subtask_section:
            issues.append(
                f"Task {task_number} is missing its subtasks section."
            )
            continue

        subtask_text = subtask_section.group(1)
        raw_subtasks = re.findall(
            r"(?m)^\s*(?:\d+[.)]\s+|[-*]\s+(?:\*\*Subtask\s*\d+:\*\*\s*)?)(.+?)\s*$",
            subtask_text,
        )

        # Small local models sometimes number a formatting label such as
        # "3. **Research Questions:**" as though it were another question.
        # Ignore numbered section labels; only count actual question content.
        label_pattern = re.compile(
            r"^\*{0,2}(?:research questions?|subtasks?|questions?)\s*:?\s*\*{0,2}\s*:?\s*$",
            re.IGNORECASE,
        )
        subtasks = [
            item.strip()
            for item in raw_subtasks
            if not label_pattern.fullmatch(item.strip())
        ]

        if len(subtasks) != expected_subtasks:
            issues.append(
                f"Task {task_number}: expected {expected_subtasks} subtasks, "
                f"received {len(subtasks)}."
            )

        for subtask_index, question in enumerate(subtasks, start=1):
            if _is_placeholder_or_generic(question, "question"):
                issues.append(
                    f"Task {task_number}, subtask {subtask_index} is generic "
                    f"or placeholder text: {question}"
                )

            normalized_question = re.sub(
                r"\W+", " ", question.lower()
            ).strip()
            if normalized_question in seen_questions:
                issues.append(
                    f"Task {task_number}, subtask {subtask_index} duplicates "
                    "another research question."
                )
            seen_questions.add(normalized_question)

    if re.search(
        r"\[(?:One specific|Title|Objective|Year|Author|.*placeholder.*)\]",
        content,
        re.IGNORECASE,
    ):
        issues.append("Placeholder content detected in the research plan.")

    return not issues, issues



def normalize_task_headings(content: str) -> str:
    """
    Normalize both:
      ### Task 1: Actual title
      ### Task 1

    When a title is omitted, derive a compact heading from the task's
    Objective line while preserving the original objective.
    """
    lines = content.splitlines()
    output = []

    for index, line in enumerate(lines):
        match = re.match(
            r"^(\s*###\s*Task\s+\d+)\s*(?::\s*(.*?)\s*)?$",
            line,
            re.IGNORECASE,
        )
        if not match:
            output.append(line)
            continue

        prefix = match.group(1).strip()
        title = (match.group(2) or "").strip()

        if not title:
            objective = ""
            for following in lines[index + 1:]:
                if re.match(r"^\s*###\s*Task\s+\d+\b", following, re.IGNORECASE):
                    break
                if re.match(r"^\s*##\s+", following):
                    break
                objective_match = re.match(
                    r"^\s*\*\*Objective:\*\*\s*(.+?)\s*$",
                    following,
                    re.IGNORECASE,
                )
                if objective_match:
                    objective = objective_match.group(1).strip()
                    break

            title = re.sub(
                r"^(?:to\s+)?(?:investigate|analyze|analyse|evaluate|examine|assess|explore|study)\s+",
                "",
                objective,
                flags=re.IGNORECASE,
            ).strip(" .:;")

            if not title:
                title = "Research Focus"

            words = title.split()
            if len(words) > 12:
                title = " ".join(words[:12]).rstrip(" ,;:.") + "..."

        output.append(f"{prefix}: {title}")

    return "\n".join(output).strip()


def normalize_subtask_count(content: str, depth: str) -> str:
    """
    Keep the required number of research questions when a local model
    produces extra numbered items. Preserve all other plan content.
    """
    expected = RESEARCH_SETTINGS[depth]["subtasks"]
    lines = content.splitlines()
    output = []
    in_task = False
    in_subtasks = False
    kept_questions = 0

    label_pattern = re.compile(
        r"^\*{0,2}(?:research questions?|subtasks?|questions?)\s*:?\s*\*{0,2}:?\s*$",
        re.IGNORECASE,
    )

    for line in lines:
        if re.match(r"^\s*###\s*Task\s+\d+\s*:", line, re.IGNORECASE):
            in_task = True
            in_subtasks = False
            kept_questions = 0
            output.append(line)
            continue

        if in_task and re.match(r"^\s*\*\*Subtasks:\*\*", line, re.IGNORECASE):
            in_subtasks = True
            kept_questions = 0
            output.append(line)
            continue

        if in_subtasks and re.match(r"^\s*#{2,3}\s+", line):
            in_subtasks = False
            in_task = False
            output.append(line)
            continue

        if in_subtasks:
            numbered = re.match(r"^\s*\d+[.)]\s+(.+?)\s*$", line)
            if numbered:
                item = numbered.group(1).strip()
                if label_pattern.fullmatch(item):
                    output.append(line)
                    continue
                kept_questions += 1
                if kept_questions > expected:
                    continue

        output.append(line)

    return "\n".join(output).strip()


def generate_plan(
    prompt: str,
    max_tokens: int,
) -> str:

    response = ollama.chat(
        model=MODEL_NAME,
        messages=[
            {
                "role": "system",
                "content": (
                    "You are an expert academic research planner. "
                    "Generate precise, topic-specific research plans. "
                    "Follow all task counts and output requirements. "
                    "Never use placeholder text. Return Markdown only."
                ),
            },
            {
                "role": "user",
                "content": prompt,
            },
        ],
        options={
            "temperature": 0.35,
            "num_ctx": 4096,
            "num_predict": max_tokens,
        },
        keep_alive="10m",
    )

    content = response["message"]["content"].strip()
    print("\n========== RAW PLANNER OUTPUT ==========")
    print(repr(content))
    print("========== END RAW PLANNER OUTPUT ==========\n")

    if not content:
        raise RuntimeError(
            "Planner Agent returned an empty response."
        )

    return content


def create_research_plan(
    topic: str,
    depth: str = "standard",
    domains: list[str] | None = None,
    source_count: int = 10,
    include_references: bool = True,
    include_analysis: bool = True,
):
    start_time = time.perf_counter()

    depth = depth.lower().strip()

    validate_inputs(
        topic,
        depth,
        domains,
        source_count,
    )

    selected_domains = [
        domain.strip()
        for domain in (domains or ["General"])
    ]

    settings = RESEARCH_SETTINGS[depth]

    prompt = build_research_prompt(
        topic=topic,
        depth=depth,
        domains=selected_domains,
        source_count=source_count,
        include_references=include_references,
        include_analysis=include_analysis,
    )

    content = generate_plan(
        prompt,
        settings["max_tokens"],
    )
    content = normalize_task_headings(content)
    content = normalize_subtask_count(content, depth)

    valid, issues = validate_plan_structure(
        content,
        depth,
    )

    # One automatic correction attempt.
    if not valid:

        logger.warning(
            "Planner structure validation failed: %s",
            issues,
        )

        correction_prompt = f"""
You are correcting a failed research plan. The previous answer copied
instructional template labels instead of writing real research content.

Research topic: {topic}
Domains: {', '.join(selected_domains)}

STRICT SCOPE CORRECTION:
The research topic above is the controlling scope. The selected domains are
not permission to introduce unrelated sectors or applications. Every task,
objective, and question must directly investigate the same central topic.
Do not branch into other industries unless the topic explicitly asks for a
cross-industry study. Remove unrelated areas and replace them with distinct
research dimensions that remain inside the stated topic.

Required task count: {settings["tasks"]}
Required numbered questions per task: {settings["subtasks"]}

Problems to correct:
{chr(10).join(issues)}

Write a NEW complete plan. Do not reuse the previous task titles or
placeholder wording. Do not include examples or explanatory instructions.

Create {settings["tasks"]} different, concrete research task titles that
name distinct aspects of the given topic. For each task, write a meaningful
objective and exactly {settings["subtasks"]} distinct, specific questions.
Questions must name the relevant technology, group, context, comparison,
or outcome where appropriate. Avoid generic questions that could apply to
any research topic. Check every task against the exact research topic and
remove any unrelated industry, application, or subject area. All tasks must
remain within one coherent topic scope.

Use Markdown task headings with the task number, a colon, and the actual
title on the same line. Do not include instructional words in the title.
Each task must contain **Objective:** and **Subtasks:** labels.
Return complete Markdown only. No placeholder text, no fabricated findings,
and no fabricated citations.
"""

        # Give the correction attempt enough room to return the complete plan.
        content = generate_plan(
            correction_prompt,
            max(settings["max_tokens"], 3000),
        )
        content = normalize_task_headings(content)
        content = normalize_subtask_count(content, depth)

        valid, issues = validate_plan_structure(
            content,
            depth,
        )

    elapsed_time = round(
        time.perf_counter() - start_time,
        2,
    )

    task_count = len(
        re.findall(
            r"(?im)^###\s*Task\s+\d+\s*:",
            content,
        )
    )

    print("\n========== PLANNER AGENT METRICS ==========")
    print(f"LLM routing: {MODEL_NAME}")
    print(f"Research topic: {topic}")
    print(f"Research depth: {depth}")
    print(f"Selected domains: {selected_domains}")
    print(f"Tasks requested: {settings['tasks']}")
    print(f"Tasks generated: {task_count}")
    print(f"Structure valid: {valid}")
    print(f"Generation time: {elapsed_time} seconds")
    print("===========================================\n")

    if not valid:
        logger.error(
            "Planner generated an invalid research plan: %s",
            issues,
        )
        raise RuntimeError(
            "Planner could not generate a valid research structure "
            f"after retry: {'; '.join(issues)}"
        )

    return content
