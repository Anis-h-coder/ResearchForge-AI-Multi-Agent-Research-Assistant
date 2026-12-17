import { useState } from "react";
import { runResearch } from "../services/api";
import { useNavigate } from "react-router-dom";
import { motion } from "framer-motion";
import ReactMarkdown from "react-markdown";
import {
  Sparkles,
  Search,
  Globe,
  BookOpen,
  GraduationCap,
  BriefcaseBusiness,
  HeartPulse,
  Cpu,
  FileText,
  ArrowRight,
  Check,
  SlidersHorizontal,
  Clock3,
  ShieldCheck,
  Lightbulb,
  Loader2,
  AlertCircle,
  Bot,
  Download,
  ExternalLink,
  Eye,
} from "lucide-react";

const domains = [
  { name: "Technology", icon: Cpu },
  { name: "Healthcare", icon: HeartPulse },
  { name: "Academic", icon: GraduationCap },
  { name: "Business", icon: BriefcaseBusiness },
  { name: "Science", icon: Lightbulb },
  { name: "General", icon: Globe },
];

const modes = [
  {
    name: "Quick Research",
    time: "1–2 minutes",
    description: "Fast overview with essential findings.",
    icon: Sparkles,
  },
  {
    name: "Standard Research",
    time: "3–5 minutes",
    description: "Balanced research with detailed insights.",
    icon: Search,
  },
  {
    name: "Deep Research",
    time: "5–10 minutes",
    description: "Comprehensive analysis with deeper evidence.",
    icon: BookOpen,
  },
];

const getReportText = (result) => {
  const candidates = [
    result?.report?.report,
    result?.report,
    result?.writer?.report,
    result?.result?.writer?.report,
  ];

  return candidates.find((value) => typeof value === "string" && value.trim()) || "";
};

// localStorage holds only about 5 MB, so keep just what the pages display.
const slimSource = ({ content, raw_content, ...source }) => ({
  ...source,
  snippet: String(source.snippet || content || "").slice(0, 700),
});

// Also shrinks reports saved by the old code, without removing any of them.
// Preserve the complete five-agent execution record for Agent Workflow.
// Source full-text is compacted separately to keep browser storage manageable.
const compactReport = ({ result, ...entry }) => {
  const run = entry.run_data || result || {};
  const sources = (entry.sources || run.sources || []).map(slimSource);

  return {
    ...entry,
    status: entry.status ?? run.status,
    depth: entry.depth ?? run.depth,
    workflow: entry.workflow ?? run.workflow,
    agent_metrics: entry.agent_metrics ?? run.agent_metrics,
    agent_execution: entry.agent_execution ?? run.agent_execution ?? [],
    run_id: entry.run_id ?? run.run_id ?? null,
    started_at: entry.started_at ?? run.started_at ?? null,
    finished_at: entry.finished_at ?? run.finished_at ?? null,
    research_plan: entry.research_plan ?? run.research_plan ?? "",
    planner: entry.planner ?? run.planner ?? null,
    researcher: entry.researcher ?? run.researcher ?? null,
    verifier: entry.verifier ?? run.verifier ?? null,
    writer: entry.writer ?? run.writer ?? null,
    critic: entry.critic ?? run.critic ?? null,
    final_quality: entry.final_quality ?? run.final_quality ?? null,
    sources,
    run_data: {
      ...run,
      sources,
    },
  };
};

const saveResearchReport = (result, requestConfig) => {
  const reportText = getReportText(result);
  if (!reportText) return null;

  try {
    const existingReports = JSON.parse(
      localStorage.getItem("researchforge_reports") || "[]"
    );

    const savedReport = {
      id: `research-${Date.now()}`,
      title: result.topic || "Untitled Research",
      topic: result.topic || "Untitled Research",
      createdAt: new Date().toISOString(),
      created_at: new Date().toISOString(),
      timestamp: new Date().toISOString(),
      report: reportText,
      sources: result.sources || [],
      run_id: result.run_id ?? null,
      started_at: result.started_at ?? null,
      finished_at: result.finished_at ?? null,
      research_plan: result.research_plan ?? "",
      workflow: result.workflow,
      agent_metrics: result.agent_metrics,
      agent_execution: result.agent_execution ?? [],
      // Keep each agent's actual response, not only its status/score.
      planner: result.planner ?? null,
      researcher: result.researcher ?? null,
      verifier: result.verifier ?? null,
      writer: result.writer ?? null,
      critic: result.critic ?? null,
      final_quality: result.final_quality ?? null,
      // Retain the complete API response for future page-level inspection.
      run_data: result,
      metrics: {
        verification_score: result.final_quality?.verification_score ?? null,
        critic_score: result.final_quality?.critic_score ?? null,
        final_verdict: result.final_quality?.final_verdict ?? null,
        execution_time_seconds:
          result.workflow?.execution_time_seconds ?? null,
      },
      status: result.status,
      depth: result.depth,
      request_config: requestConfig,
    };

    const updatedReports = [
      savedReport,
      ...(Array.isArray(existingReports) ? existingReports : []),
    ].slice(0, 50).map(compactReport);

    localStorage.setItem(
      "researchforge_reports",
      JSON.stringify(updatedReports)
    );
    window.dispatchEvent(new Event("researchforge:report-saved"));
    return savedReport.id;
  } catch (storageError) {
    console.error("Unable to save the research report:", storageError);
    return null;
  }
};

const OVERVIEW_SECTIONS = [
  "Research Overview",
  "Research Tasks",
  "References and Source Strategy",
  "Critical Evaluation",
  "Research Methodology",
  "Expected Outcome",
];

const extractOverviewSections = (markdown = "") => {
  const lines = String(markdown).split("\n");
  const sections = [];
  let current = null;
  for (const line of lines) {
    const heading = line.match(/^#{1,3}\s+(.+?)\s*#*$/)?.[1]?.trim();
    if (heading) {
      const normalized = heading.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
      const match = OVERVIEW_SECTIONS.find((name) => name.toLowerCase() === normalized);

      if (match) {
        current = { title: match, content: [] };
        sections.push(current);
      } else if (current) {
        // Keep nested headings (for example, ### Task 1: ...) inside
        // the current section instead of accidentally ending that section.
        current.content.push(line);
      }
      continue;
    }
    if (current) current.content.push(line);
  }
  return sections.map((section) => ({ ...section, content: section.content.join("\n").trim() })).filter((section) => section.content);
};

const extractResearchTasks = (markdown = "") => {
  const taskSection = extractOverviewSections(markdown).find(
    (section) => section.title === "Research Tasks"
  );
  if (!taskSection?.content) return [];

  const lines = taskSection.content.split("\n");
  const taskStarts = [];
  lines.forEach((line, index) => {
    // Only explicitly labelled Task N headings start task cards.
    // Numbered question headings such as "### 1. How does...?" remain
    // inside their parent task as subtasks.
    const headingTask = line.match(/^\s{0,3}#{1,4}\s*Task\s+(\d+)\s*[:.)-]\s*(.+)$/i);
    const plainTask = line.match(/^\s*Task\s+(\d+)\s*[:.)-]\s+(.+)$/i);
    if (headingTask || plainTask) {
      const match = headingTask || plainTask;
      taskStarts.push({
        index,
        title: match[2].trim(),
        number: match[1],
      });
    }
  });

  if (!taskStarts.length) {
    return [{ number: "1", title: "Research tasks", content: taskSection.content }];
  }

  return taskStarts.map((task, index) => {
    const start = task.index + 1;
    const end = taskStarts[index + 1]?.index ?? lines.length;
    const content = lines.slice(start, end).join("\n").trim();
    return { ...task, content };
  });
};

const printReportAsPdf = (title, markdown, tasksMarkdown = "") => {
  const escapeHtml = (value) =>
    String(value).replace(/[&<>"']/g, (char) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[char]));

  const content = String(markdown || "").split(/\n{2,}/).map((block) => {
    const value = block.trim();
    if (!value) return "";
    const heading = value.match(/^#{1,3}\s+(.+)$/);
    if (heading) return `<h2>${escapeHtml(heading[1])}</h2>`;
    if (/^[-*]\s/m.test(value)) {
      return `<ul>${value.split("\n").filter((line) => /^[-*]\s/.test(line))
        .map((line) => `<li>${escapeHtml(line.replace(/^[-*]\s/, ""))}</li>`).join("")}</ul>`;
    }
    return `<p>${escapeHtml(value).replace(/\n/g, "<br>")}</p>`;
  }).join("\n");

  const taskContent = tasksMarkdown
    ? `<section class="task-plan"><h2>Research Tasks</h2>${String(tasksMarkdown).split("\n").map((line) => {
        const value = line.trim();
        if (!value) return "";
        const heading = value.match(/^#{1,4}\s+(.+)$/);
        if (heading) return `<h3>${escapeHtml(heading[1])}</h3>`;
        const bullet = value.match(/^[-*]\s+(.+)$/);
        const numbered = value.match(/^\d+[.)]\s+(.+)$/);
        if (bullet || numbered) return `<p class="task-item">• ${escapeHtml((bullet || numbered)[1])}</p>`;
        return `<p>${escapeHtml(value.replace(/^\*\*(.+?)\*\*:?\s*/, "$1: "))}</p>`;
      }).join("\n")}</section>`
    : "";

  const printWindow = window.open("", "_blank", "width=900,height=700");
  if (!printWindow) {
    window.alert("Please allow pop-ups for ResearchForge AI to save the report as PDF.");
    return;
  }

  printWindow.document.open();
  printWindow.document.write(`<!doctype html><html><head><meta charset="utf-8">
    <title>${escapeHtml(title)}</title>
    <style>
      @page { size: A4; margin: 20mm; }
      body { font-family: Arial, sans-serif; line-height: 1.65; color: #243047; }
      h1 { color: #312e81; border-bottom: 2px solid #ddd; padding-bottom: 12px; }
      h2 { color: #4338ca; margin-top: 28px; }
      h3 { color: #5b21b6; margin-top: 18px; }
      .task-plan { page-break-after: always; }
      p, li { font-size: 11pt; }
      .task-item { margin-left: 18px; }
    </style></head><body><h1>${escapeHtml(title)}</h1>${taskContent}${content}
    <script>window.onload = () => { window.focus(); window.print(); };</script>
    </body></html>`);
  printWindow.document.close();
};

export default function NewResearch() {
  const navigate = useNavigate();
  const [savedReportId, setSavedReportId] = useState(null);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [topic, setTopic] = useState("");
  const [mode, setMode] = useState("Standard Research");
  const [selectedDomains, setSelectedDomains] = useState(["Academic"]);
  const [sourceCount, setSourceCount] = useState(10);
  const [includeReferences, setIncludeReferences] = useState(true);
  const [includeAnalysis, setIncludeAnalysis] = useState(true);

  const [loading, setLoading] = useState(false);
  const [researchResult, setResearchResult] = useState(null);
  const [error, setError] = useState("");

  const toggleDomain = (name) => {
    setSelectedDomains((previous) =>
      previous.includes(name)
        ? previous.filter((item) => item !== name)
        : [...previous, name]
    );
  };

  const handleSubmit = async (event) => {
    event.preventDefault();

    if (!topic.trim() || loading) return;

    setLoading(true);
    setError("");
    setResearchResult(null);
    setSavedReportId(null);

    const requestConfig = {
      topic: topic.trim(),
      depth: {
        "Quick Research": "quick",
        "Standard Research": "standard",
        "Deep Research": "deep",
      }[mode],
      domains: selectedDomains,
      source_count: sourceCount,
      include_references: includeReferences,
      include_analysis: includeAnalysis,
    };

    try {
      // The backend executes the five agents and saves the complete result
      // to SQLite before returning the response.
      const data = await runResearch(requestConfig);

      const completedResult = {
        ...data,
        request_config: {
          ...requestConfig,
          include_references: includeReferences,
          include_analysis: includeAnalysis,
        },
      };

      setResearchResult(completedResult);

      // Keep a temporary browser copy for compatibility with the existing
      // History and Agent Workflow pages while they are being migrated to the API.
      const reportId = saveResearchReport(
        completedResult,
        completedResult.request_config
      );
      setSavedReportId(reportId || completedResult.run_id || null);

      // Notify any currently mounted history components to refresh their view.
      window.dispatchEvent(new Event("researchforge:report-saved"));
    } catch (err) {
      setError(
        err.message ||
          "Unable to connect to ResearchForge AI. Check whether the backend and AI model are running."
      );
    } finally {
      setLoading(false);
    }
  };

  const suggestedTopics = [
    "Future of AI Agents",
    "Generative AI in Healthcare",
    "RAG vs Fine-tuning",
  ];

  return (
    <div className="max-w-[1100px] mx-auto space-y-7">

      {/* Heading */}
      <motion.div
        initial={{ opacity: 0, y: 12 }}
        animate={{ opacity: 1, y: 0 }}
      >
        <div className="flex items-center gap-2 text-violet-600 text-xs font-semibold mb-3">
          <Sparkles size={15} />
          AUTONOMOUS RESEARCH ENGINE
        </div>

        <h1 className="text-2xl md:text-3xl font-bold tracking-tight text-slate-800">
          Start a new research
        </h1>

        <p className="text-sm text-slate-500 mt-2">
          Build a literature-focused review using scholarly journal records and conference proceedings.
        </p>
      </motion.div>

      {/* Research Form */}
      <motion.form
        onSubmit={handleSubmit}
        initial={{ opacity: 0, y: 15 }}
        animate={{ opacity: 1, y: 0 }}
        className="bg-white border border-slate-100 rounded-3xl p-5 md:p-7 shadow-sm space-y-6"
      >

        {/* Research Topic */}
        <div>
          <div className="flex items-center justify-between mb-3">
            <label className="text-sm font-bold text-slate-800">
              What would you like to research?
            </label>

            <span className="text-[10px] text-slate-400">
              Research prompt
            </span>
          </div>

          <div className="border border-slate-200 rounded-2xl p-4 focus-within:border-violet-400 focus-within:ring-4 focus-within:ring-violet-50 transition">
            <textarea
              value={topic}
              onChange={(e) => {
                setTopic(e.target.value);
                setResearchResult(null);
                setError("");
              }}
              placeholder="Example: Analyze the impact of Generative AI in healthcare, including recent applications, challenges, ethical concerns and future opportunities..."
              rows={5}
              maxLength={2000}
              className="w-full resize-none outline-none text-sm text-slate-700 placeholder:text-slate-400 leading-relaxed"
            />

            <div className="flex items-center justify-between border-t border-slate-100 pt-3 mt-2">
              <div className="flex items-center gap-2 text-[11px] text-slate-400">
                <Sparkles size={14} className="text-violet-500" />
                Academic literature search and evidence synthesis
              </div>

              <span className="text-[10px] text-slate-400">
                {topic.length}/2000
              </span>
            </div>
          </div>
        </div>

        {/* Suggested Topics */}
        <div>
          <p className="text-[11px] font-semibold text-slate-500 mb-3">
            TRY THESE RESEARCH TOPICS
          </p>

          <div className="flex flex-wrap gap-2">
            {suggestedTopics.map((suggestion) => (
              <button
                type="button"
                key={suggestion}
                onClick={() => {
                  setTopic(suggestion);
                  setResearchResult(null);
                  setError("");
                }}
                className="text-[11px] px-3 py-2 rounded-lg border border-slate-200 text-slate-500 hover:border-violet-300 hover:bg-violet-50 hover:text-violet-700 transition"
              >
                + {suggestion}
              </button>
            ))}
          </div>
        </div>

        <div className="border-t border-slate-100" />

        {/* Research Depth */}
        <section>
          <div className="mb-4">
            <h2 className="text-sm font-bold text-slate-800">
              Research depth
            </h2>

            <p className="text-xs text-slate-400 mt-1">
              Choose how comprehensive your research should be.
            </p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            {modes.map((item) => {
              const Icon = item.icon;
              const active = mode === item.name;

              return (
                <button
                  type="button"
                  key={item.name}
                  onClick={() => setMode(item.name)}
                  className={`relative text-left p-4 rounded-2xl border-2 transition-all ${
                    active
                      ? "border-violet-500 bg-violet-50/70"
                      : "border-slate-100 bg-white hover:border-violet-200"
                  }`}
                >
                  {active && (
                    <span className="absolute top-3 right-3 w-5 h-5 bg-violet-600 rounded-full flex items-center justify-center">
                      <Check size={12} className="text-white" />
                    </span>
                  )}

                  <div
                    className={`w-10 h-10 rounded-xl flex items-center justify-center mb-4 ${
                      active
                        ? "bg-violet-100 text-violet-700"
                        : "bg-slate-50 text-slate-500"
                    }`}
                  >
                    <Icon size={20} />
                  </div>

                  <h3 className="text-xs font-bold text-slate-800">
                    {item.name}
                  </h3>

                  <p className="text-[10px] text-slate-400 mt-2 leading-relaxed min-h-8">
                    {item.description}
                  </p>

                  <div className="flex items-center gap-1 text-[10px] text-slate-500 mt-3">
                    <Clock3 size={12} />
                    {item.time}
                  </div>
                </button>
              );
            })}
          </div>
        </section>

        <div className="border-t border-slate-100" />

        {/* Research Domains */}
        <section>
          <h2 className="text-sm font-bold text-slate-800">
            Research domains
          </h2>

          <p className="text-xs text-slate-400 mt-1 mb-4">
            Select Academic to prioritize scholarly literature. Other domains add subject context; they do not mean general websites should be treated as papers.
          </p>

          <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
            {domains.map(({ name, icon: Icon }) => {
              const active = selectedDomains.includes(name);

              return (
                <button
                  type="button"
                  key={name}
                  onClick={() => toggleDomain(name)}
                  className={`flex items-center gap-3 p-3 rounded-xl border transition ${
                    active
                      ? "bg-violet-50 border-violet-300 text-violet-700"
                      : "border-slate-100 text-slate-500 hover:border-violet-200"
                  }`}
                >
                  <Icon size={18} />

                  <span className="text-xs font-medium flex-1 text-left">
                    {name}
                  </span>

                  {active && <Check size={15} />}
                </button>
              );
            })}
          </div>
        </section>

        <div className="border-t border-slate-100" />

        {/* Source Configuration */}
        <section>
          <div className="flex items-center justify-between mb-4">
            <div>
              <h2 className="text-sm font-bold text-slate-800">
                Source configuration
              </h2>

              <p className="text-xs text-slate-400 mt-1">
                Maximum scholarly records to collect
              </p>
            </div>

            <span className="text-sm font-bold text-violet-700 bg-violet-50 px-4 py-2 rounded-xl">
              {sourceCount} papers
            </span>
          </div>

          <div className="grid grid-cols-4 gap-2">
            {[5, 10, 15, 30].map((count) => (
              <button
                type="button"
                key={count}
                onClick={() => setSourceCount(count)}
                className={`rounded-xl border px-3 py-2 text-xs font-semibold transition ${sourceCount === count ? "border-violet-500 bg-violet-50 text-violet-700" : "border-slate-200 bg-white text-slate-500 hover:border-violet-300"}`}
              >
                {count}
              </button>
            ))}
          </div>
        </section>

        {/* Advanced Settings */}
        <section className="bg-slate-50 rounded-2xl p-4 space-y-4">
          <div className="flex items-center gap-2">
            <SlidersHorizontal size={16} className="text-violet-600" />

            <h2 className="text-sm font-bold text-slate-800">
              Report preferences
            </h2>
          </div>

          <label className="flex items-center justify-between gap-3 cursor-pointer">
            <div>
              <p className="text-xs font-semibold text-slate-700">
                Include source references
              </p>

              <p className="text-[10px] text-slate-400 mt-1">
                Attach source links and citations to findings.
              </p>
            </div>

            <input
              type="checkbox"
              checked={includeReferences}
              onChange={(e) => setIncludeReferences(e.target.checked)}
              className="w-4 h-4 accent-violet-600"
            />
          </label>

          <label className="flex items-center justify-between gap-3 cursor-pointer">
            <div>
              <p className="text-xs font-semibold text-slate-700">
                Include critical analysis
              </p>

              <p className="text-[10px] text-slate-400 mt-1">
                Identify limitations, gaps and conflicting evidence.
              </p>
            </div>

            <input
              type="checkbox"
              checked={includeAnalysis}
              onChange={(e) => setIncludeAnalysis(e.target.checked)}
              className="w-4 h-4 accent-violet-600"
            />
          </label>
        </section>

        {/* Submit */}
        <div className="flex flex-col sm:flex-row items-center justify-between gap-4 pt-2">
          <p className="text-[10px] text-slate-400 flex items-center gap-2">
            <ShieldCheck size={15} className="text-emerald-500" />
AI planning by your local Qwen model · scholarly sources depend on provider availability.
          </p>

          <button
            type="submit"
            disabled={!topic.trim() || selectedDomains.length === 0 || loading}
            className="w-full sm:w-auto flex items-center justify-center gap-2 px-7 py-3.5 rounded-xl bg-violet-600 text-white text-xs font-bold shadow-lg shadow-violet-200 hover:bg-violet-700 disabled:opacity-40 disabled:cursor-not-allowed transition"
          >
            {loading ? (
              <>
                <Loader2 size={16} className="animate-spin" />
                Running Five-Agent Research...
              </>
            ) : (
              <>
                <Sparkles size={16} />
                Prepare Research
                <ArrowRight size={15} />
              </>
            )}
          </button>
        </div>
      </motion.form>

      {/* Loading State */}
      {loading && (
        <motion.div
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          className="bg-violet-50 border border-violet-100 rounded-2xl p-6 text-center"
        >
          <div className="w-12 h-12 rounded-2xl bg-white text-violet-600 flex items-center justify-center mx-auto mb-3">
            <Bot size={25} />
          </div>

          <h3 className="text-sm font-bold text-slate-800">
            ResearchForge AI is working...
          </h3>

          <p className="text-xs text-slate-500 mt-2">
            Five specialized agents are planning, researching sources, verifying evidence, writing the report and reviewing its quality. This may take a little time.
          </p>

          <div className="w-full max-w-xs h-1.5 bg-white rounded-full overflow-hidden mx-auto mt-4">
            <div className="h-full w-1/2 bg-violet-500 rounded-full animate-pulse" />
          </div>
        </motion.div>
      )}

      {/* Error State */}
      {error && (
        <motion.div
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          className="bg-rose-50 border border-rose-200 rounded-2xl p-5"
        >
          <div className="flex items-center gap-2 text-rose-700 font-bold text-sm">
            <AlertCircle size={18} />
            Research generation failed
          </div>

          <p className="text-xs text-rose-600 mt-2 break-words">
            {error}
          </p>

          <p className="text-[11px] text-rose-500 mt-3">
            Check that Ollama and your FastAPI backend are running, then try
            again.
          </p>
        </motion.div>
      )}

      {/* Research overview + final report */}
      {researchResult && (() => {
        const reportText = getReportText(researchResult);
        const overviewSections = extractOverviewSections(researchResult.research_plan || "");
        const researchTasksSection = overviewSections.find((section) => section.title === "Research Tasks");
        const researchTasks = extractResearchTasks(researchResult.research_plan || "");
        const reportTitle = researchResult.topic || topic || "Research Report";
        return (
          <motion.section initial={{ opacity: 0, y: 15 }} animate={{ opacity: 1, y: 0 }} className="space-y-5">
            <div className="rounded-3xl border border-slate-200 bg-white p-5 shadow-sm md:p-7">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-5">
                <div>
                  <div className="flex items-center gap-2 text-xs font-bold tracking-wide text-emerald-700"><Check size={15} /> RESEARCH PREPARATION COMPLETE</div>
                  <h2 className="mt-3 text-xl font-bold text-slate-900">{reportTitle}</h2>
                  <p className="mt-1 text-xs text-slate-500">{researchResult.workflow?.completed_agents ?? 0} of 5 agents completed</p>
                </div>
                <span className="rounded-full bg-violet-50 px-3 py-1.5 text-xs font-semibold text-violet-700">{overviewSections.length} preparation sections</span>
              </div>

              <div className="mt-5 space-y-4">
                {overviewSections.filter((section) => section.title !== "Research Tasks").length ? overviewSections.filter((section) => section.title !== "Research Tasks").map((section, index) => (
                  <section key={section.title} className="rounded-2xl border border-slate-100 bg-slate-50/70 p-4 md:p-5">
                    <div className="mb-3 flex items-center gap-3">
                      <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-violet-100 text-xs font-bold text-violet-700">{String(index + 1).padStart(2, "0")}</span>
                      <h3 className="text-sm font-bold text-slate-900">{section.title}</h3>
                    </div>
                    <div className="text-sm leading-7 text-slate-600 [&_h1]:hidden [&_h2]:hidden [&_h3]:hidden [&_p]:mb-3 [&_ul]:mb-3 [&_ul]:list-disc [&_ul]:pl-5 [&_ol]:mb-3 [&_ol]:list-decimal [&_ol]:pl-5 [&_li]:mb-1 [&_strong]:font-semibold [&_strong]:text-slate-800">
                      <ReactMarkdown>{section.content}</ReactMarkdown>
                    </div>
                  </section>
                )) : (
                  <p className="rounded-xl bg-amber-50 p-4 text-sm text-amber-800">The planner did not return the six expected section headings. Check the Planner Agent output and ensure it uses the requested section titles.</p>
                )}
              </div>
            </div>

            <section className="rounded-3xl border border-slate-200 bg-white p-5 shadow-sm md:p-7">
              <div className="mb-5 flex items-center justify-between gap-3">
                <div>
                  <h2 className="text-base font-bold text-slate-900">Research Tasks</h2>
                  <p className="mt-1 text-xs text-slate-500">The planned work broken into individual tasks and subtasks.</p>
                </div>
                <span className="rounded-full bg-violet-50 px-3 py-1.5 text-xs font-semibold text-violet-700">{researchTasks.length} tasks</span>
              </div>
              {researchTasks.length ? (
                <div className="space-y-3">
                  {researchTasks.map((task, index) => (
                    <article key={`${task.number}-${index}`} className="rounded-2xl border border-slate-100 bg-slate-50/70 p-4 md:p-5">
                      <div className="mb-3 flex items-start gap-3">
                        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-violet-100 text-xs font-bold text-violet-700">{String(index + 1).padStart(2, "0")}</span>
                        <h3 className="pt-1 text-sm font-bold text-slate-900">{task.title}</h3>
                      </div>
                      <div className="pl-11 text-sm leading-7 text-slate-600 [&_h1]:hidden [&_h2]:mb-2 [&_h2]:mt-4 [&_h2]:text-sm [&_h2]:font-semibold [&_h3]:mb-2 [&_h3]:mt-3 [&_h3]:text-sm [&_h3]:font-semibold [&_p]:mb-2 [&_ul]:mb-3 [&_ul]:list-disc [&_ul]:pl-5 [&_ol]:mb-3 [&_ol]:list-decimal [&_ol]:pl-5 [&_li]:mb-1 [&_strong]:font-semibold [&_strong]:text-slate-800">
                        {task.content ? (
                          <ReactMarkdown>
                            {task.content.replace(/\*\*Subtasks:\*\*/gi, "").replace(/\bSubtasks:\s*/gi, "").trim()}
                          </ReactMarkdown>
                        ) : (
                          <p>Details were not provided for this task.</p>
                        )}
                      </div>
                    </article>
                  ))}
                </div>
              ) : (
                <p className="rounded-xl bg-amber-50 p-4 text-sm text-amber-800">The Planner Agent did not return individually numbered tasks. Please check that the Research Tasks section uses headings such as “Task 1: …”, followed by its description and subtasks.</p>
              )}
            </section>

            {reportText ? (
              <div className="overflow-hidden rounded-3xl border border-violet-100 bg-white shadow-sm">
                <div className="flex flex-col justify-between gap-3 border-b border-slate-100 p-5 sm:flex-row sm:items-center md:p-6">
                  <div>
                    <div className="flex items-center gap-2 text-sm font-bold text-slate-900"><FileText size={18} className="text-violet-600" /> Final Research Report</div>
                    <p className="mt-1 text-xs text-slate-500">Your complete report is saved in the Research Reports workspace.</p>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      onClick={() => setPreviewOpen((open) => !open)}
                      aria-expanded={previewOpen}
                      className="inline-flex items-center justify-center gap-2 rounded-xl border border-slate-200 px-4 py-2.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                    >
                      <Eye size={15} /> {previewOpen ? "Close Preview" : "Preview Report"}
                    </button>
                    <button type="button" onClick={() => printReportAsPdf(reportTitle, reportText, researchTasksSection?.content || "")} className="inline-flex items-center justify-center gap-2 rounded-xl bg-violet-600 px-4 py-2.5 text-xs font-semibold text-white hover:bg-violet-700"><Download size={15} /> Save as PDF</button>
                    <button type="button" onClick={() => navigate(savedReportId ? `/reports?reportId=${encodeURIComponent(savedReportId)}` : "/reports")} className="inline-flex items-center justify-center gap-2 rounded-xl border border-slate-200 px-4 py-2.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"><ExternalLink size={15} /> Open in Reports</button>
                  </div>
                </div>
                
                  {previewOpen && (
                    <div className="mt-5">
                      <div className="mb-3 flex items-center gap-2 text-xs font-semibold text-slate-500"><Eye size={15} /> REPORT PREVIEW</div>
                      <article className="max-h-[680px] overflow-y-auto rounded-2xl border border-slate-200 bg-white p-5 md:p-8 [&_h1]:mb-5 [&_h1]:mt-2 [&_h1]:text-2xl [&_h1]:font-bold [&_h1]:text-slate-900 [&_h2]:mb-3 [&_h2]:mt-8 [&_h2]:border-b [&_h2]:border-slate-100 [&_h2]:pb-2 [&_h2]:text-lg [&_h2]:font-bold [&_h2]:text-slate-900 [&_h3]:mb-2 [&_h3]:mt-6 [&_h3]:text-base [&_h3]:font-semibold [&_h3]:text-violet-800 [&_p]:mb-4 [&_p]:text-sm [&_p]:leading-7 [&_p]:text-slate-600 [&_ul]:mb-5 [&_ul]:list-disc [&_ul]:pl-6 [&_ol]:mb-5 [&_ol]:list-decimal [&_ol]:pl-6 [&_li]:mb-2 [&_li]:text-sm [&_li]:leading-7 [&_li]:text-slate-600 [&_strong]:font-semibold [&_strong]:text-slate-900 [&_blockquote]:my-5 [&_blockquote]:border-l-4 [#_blockquote]:border-violet-300 [#_blockquote]:pl-4 [#_table]:w-full [#_table]:border-collapse [#_th]:border [#_th]:border-slate-200 [#_th]:bg-slate-50 [#_th]:p-3 [#_td]:border [#_td]:border-slate-200 [#_td]:p-3 [#_a]:text-violet-700 [#_a]:underline">
                        <ReactMarkdown components={{ a: ({ href, children }) => <a href={href} target="_blank" rel="noreferrer">{children}</a>, table: ({ children }) => <div className="my-5 overflow-x-auto"><table>{children}</table></div> }}>{reportText}</ReactMarkdown>
                      </article>
                    </div>
                  )}
                </div>
              
            ) : (
              <div className="rounded-2xl border border-amber-200 bg-amber-50 p-5 text-sm text-amber-800">The preparation is complete, but the Writer Agent did not return a final report. Check the Writer Agent response in the backend logs.</div>
            )}

            <div className="flex justify-end">
              <button type="button" onClick={() => { setResearchResult(null); setSavedReportId(null); setError(""); window.scrollTo({ top: 0, behavior: "smooth" }); }} className="text-xs font-semibold text-violet-700 hover:text-violet-900">Start another research</button>
            </div>
          </motion.section>
        );
      })()}
    </div>
  );
}