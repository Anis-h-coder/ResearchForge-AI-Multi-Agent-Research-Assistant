import { useEffect, useMemo, useState } from "react";
import {
  Search, BookOpen, CalendarDays, Clock3, ChevronRight, Sparkles,
  FileText, Printer, RefreshCw, ExternalLink, FileCheck2, Trash2
} from "lucide-react";
import { getResearchHistory, getResearchHistoryDetail, deleteResearchHistory } from "../services/api";

function getReportText(report) {
  // Supports both a saved Writer result and the complete /api/research/run
  // response, where the Writer result is nested at response.report.report.
  const candidates = [
    report?.report,
    report?.report?.report,
    report?.writer?.report,
    report?.result?.report?.report,
    report?.result?.report,
    report?.result?.writer?.report,
    report?.data?.report?.report,
    report?.data?.report,
    report?.data?.writer?.report,
  ];

  return candidates.find((value) => typeof value === "string" && value.trim()) || "";
}

function getTitle(report) {
  return report?.topic || report?.title || "Untitled research";
}

function getSourceCount(report) {
  const declared = Number(
    report?.sources_count ??
    report?.retrieved_sources_count ??
    report?.agent_metrics?.researcher?.sources_retrieved ??
    0
  );
  const sourceArrayCount = Math.max(
    Array.isArray(report?.researcher?.sources) ? report.researcher.sources.length : 0,
    Array.isArray(report?.sources) ? report.sources.length : 0,
    Array.isArray(report?.retrieved_sources) ? report.retrieved_sources.length : 0
  );
  return Math.max(Number.isFinite(declared) ? declared : 0, sourceArrayCount);
}

function renderInline(text) {
  const parts = [];
  const pattern = /(\[[^\]]+\]\(https?:\/\/[^)]+\)|\*\*[^*]+\*\*|\[(S\d+)\])/g;
  let last = 0;
  let match;
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > last) parts.push(text.slice(last, match.index));
    const token = match[0];
    if (token.startsWith("[") && token.includes("](")) {
      const parsed = token.match(/^\[([^\]]+)\]\((https?:\/\/[^)]+)\)$/);
      if (parsed) parts.push(<a key={`${match.index}-a`} href={parsed[2]} target="_blank" rel="noreferrer" className="font-medium text-violet-700 hover:underline">{parsed[1]} <ExternalLink className="inline" size={12} /></a>);
    } else if (token.startsWith("**")) {
      parts.push(<strong key={`${match.index}-b`} className="font-semibold text-slate-800">{token.slice(2, -2)}</strong>);
    } else {
      parts.push(<span key={`${match.index}-s`} className="rounded bg-violet-50 px-1 text-xs font-semibold text-violet-700">{token}</span>);
    }
    last = pattern.lastIndex;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}


function normalizeMarkdownLayout(markdown) {
  // Some Writer outputs place several Markdown headings on one physical line.
  return String(markdown || "")
    .replace(/\s+(?=#{1,6}\s+)/g, "\n")
    .replace(/\r\n?/g, "\n")
    .trim();
}

function extractMarkdownSection(markdown, sectionName) {
  const lines = normalizeMarkdownLayout(markdown).split("\n");
  const target = sectionName.toLowerCase();
  const start = lines.findIndex((line) => {
    const heading = line.trim().match(/^#{1,4}\s+(.+?)\s*#*$/);
    return heading && heading[1].replace(/[*_]/g, "").trim().toLowerCase() === target;
  });
  if (start < 0) return "";
  const startLevel = (lines[start].trim().match(/^#+/) || ["##"])[0].length;
  let end = lines.length;
  for (let i = start + 1; i < lines.length; i++) {
    const heading = lines[i].trim().match(/^(#{1,4})\s+/);
    if (heading && heading[1].length <= startLevel) {
      end = i;
      break;
    }
  }
  return lines.slice(start + 1, end).join("\n").trim();
}

function removeMarkdownSections(markdown, sectionNames) {
  const lines = normalizeMarkdownLayout(markdown).split("\n");
  const targets = new Set(sectionNames.map((name) => name.toLowerCase()));
  const kept = [];
  let skippingLevel = null;
  for (const line of lines) {
    const heading = line.trim().match(/^(#{1,4})\s+(.+?)\s*#*$/);
    if (heading) {
      const level = heading[1].length;
      const name = heading[2].replace(/[*_]/g, "").trim().toLowerCase();
      if (skippingLevel !== null && level <= skippingLevel) skippingLevel = null;
      if (targets.has(name)) {
        skippingLevel = level;
        continue;
      }
    }
    if (skippingLevel === null) kept.push(line);
  }
  return kept.join("\n").replace(/\n{3,}/g, "\n\n").trim();
}

function cleanFindingText(item) {
  let value = String(item || "").replace(/\r\n?/g, " ").trim();

  // Structured findings sometimes already contain their own list number.
  // Remove any combination of bullets, numeric prefixes and bold numeric
  // prefixes before the UI applies its own numbering.
  let previous;
  do {
    previous = value;
    value = value
      .replace(/^\s*(?:[-*•]\s*)+/, "")
      .replace(/^\s*\*\*\s*\d{1,3}\s*\*\*\s*[-.):]?\s*/, "")
      .replace(/^\s*\d{1,3}\s*[.)]\s*/, "")
      .replace(/^\s*[-–—]\s*/, "")
      .trim();
  } while (value !== previous);

  // Remove stray Markdown heading markers and emphasis wrappers around
  // a leading number, without altering the actual finding or its citations.
  value = value
    .replace(/^#{1,6}\s*/, "")
    .replace(/^\*\*(\d{1,3})\*\*\s*/, "")
    .replace(/\s{2,}/g, " ")
    .trim();

  return value;
}

function isResearchFinding(item) {
  const value = cleanFindingText(item);
  if (!value || /^#{1,6}\s+/.test(value)) return false;
  if (/^(?:and\s+)?(?:risks|challenges|benefits|applications|research findings|software development applications|key findings)\s*$/i.test(value)) return false;
  if (value.length < 45) return false;
  return !/^(?:findings are grouped|findings are selected excerpts|distinct evidence statements|sources contributing evidence|planner subtasks|coverage status|evidence found:|insufficient evidence:|each statement is shown|task\s+\d+\s*:|no sufficiently relevant retrieved evidence|category assignment|citation matching|search results may not|evidence located|the verifier did not|the findings are limited|retrieval and subtask|limitations\b|research gaps\b|evidence coverage\b)/i.test(value);
}

function normalizeFindingItems(value) {
  let items = [];
  if (Array.isArray(value)) {
    items = value.map((item) => {
      if (typeof item === "string") return cleanFindingText(item);
      if (item && typeof item === "object") {
        return cleanFindingText(item.finding || item.text || item.statement || item.description || "");
      }
      return "";
    });
  } else if (typeof value === "string" && value.trim()) {
    const normalized = normalizeMarkdownLayout(value)
      .split("\n")
      .filter((line) => !/^\s*#{1,6}\s+/.test(line))
      .join("\n")
      .replace(/\s+-\s+(?=[A-Z])/g, "\n")
      .replace(/\s+(?=\d{1,3}[.)]\s+)/g, "\n");
    items = normalized.split(/\r?\n/).map(cleanFindingText);
  }
  return [...new Set(items.filter(isResearchFinding))];
}

function getStructuredKeyFindings(report) {
  const candidates = [
    report?.key_findings,
    report?.keyFindings,
    report?.findings,
    report?.report?.key_findings,
    report?.report?.keyFindings,
    report?.report?.findings,
    report?.writer?.key_findings,
    report?.writer?.findings,
    report?.result?.key_findings,
    report?.result?.report?.key_findings,
    report?.result?.writer?.key_findings,
    report?.data?.key_findings,
    report?.data?.report?.key_findings,
  ];
  for (const candidate of candidates) {
    const items = normalizeFindingItems(candidate);
    if (items.length) return items;
  }
  return [];
}

function KeyFindingsPanel({ findings }) {
  if (!findings.length) return null;
  return (
    <section className="mb-6 rounded-2xl border border-violet-100 bg-violet-50/60 p-4 md:p-5">
      <div className="mb-3 flex items-center gap-2">
        <span className="rounded-lg bg-white p-2 text-violet-600"><Sparkles size={16} /></span>
        <div>
          <h3 className="text-sm font-bold text-slate-900">Key Findings</h3>
          <p className="text-xs text-slate-500">{findings.length} research insights</p>
        </div>
      </div>
      <ol className="space-y-2.5">
        {findings.map((finding, index) => (
          <li key={`${index}-${finding.slice(0, 24)}`} className="flex gap-3 text-sm leading-6 text-slate-700">
            <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-white text-[11px] font-bold text-violet-700">{index + 1}</span>
            <span>{renderInline(finding)}</span>
          </li>
        ))}
      </ol>
    </section>
  );
}

function parseEvidenceCoverage(content) {
  const lines = String(content || "").split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  const sourceLine = lines.find((line) => /Sources contributing evidence:/i.test(line)) || "";
  const subtaskLine = lines.find((line) => /Planner subtasks with traceable topical evidence:/i.test(line)) || "";
  const sourceMatch = sourceLine.match(/(\d+)\s+of\s+(\d+)/i);
  const subtaskMatch = subtaskLine.match(/(\d+)\s+of\s+(\d+)/i);
  const taskMap = new Map();

  for (const rawLine of lines) {
    const line = rawLine.replace(/^[-*]\s+/, "");
    const match = line.match(/^(Evidence found|Insufficient evidence):\s*Task\s*(\d+):\s*(.*?)\s*[—-]\s*Subtask\s*\d+:\s*(.*?)(?:\s*\(sources:\s*([^;)]*);\s*statements:\s*(\d+)\s*\))?\.?$/i);
    if (!match) continue;
    const [, status, taskNumber, taskTitle, subtaskText, sourceText = "", statementCount = "0"] = match;
    if (!taskMap.has(taskNumber)) taskMap.set(taskNumber, { number: taskNumber, title: taskTitle, subtasks: [] });
    const shortText = subtaskText.replace(/^Subtask\s*\d+(?:\.\d+)?\s*:\s*/i, "").replace(/[.]+$/, "");
    taskMap.get(taskNumber).subtasks.push({
      status: status.toLowerCase() === "evidence found" ? "covered" : "missing",
      text: shortText,
      sources: sourceText.trim() || "—",
      statements: Number(statementCount) || 0,
    });
  }

  return {
    sources: sourceMatch ? { found: Number(sourceMatch[1]), total: Number(sourceMatch[2]) } : null,
    subtasks: subtaskMatch ? { found: Number(subtaskMatch[1]), total: Number(subtaskMatch[2]) } : null,
    tasks: Array.from(taskMap.values()),
    note: lines.find((line) => /counts below describe retrieval/i.test(line)) || "",
  };
}

function EvidenceCoveragePanel({ content }) {
  if (!content) return null;
  const data = parseEvidenceCoverage(content);
  const percentage = data.subtasks?.total
    ? Math.round((data.subtasks.found / data.subtasks.total) * 100)
    : null;

  return (
    <section className="mb-6 overflow-hidden rounded-2xl border border-slate-200 bg-white">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-4 py-4 md:px-5">
        <div className="flex items-center gap-2">
          <span className="rounded-lg bg-violet-50 p-2 text-violet-600"><FileCheck2 size={16} /></span>
          <div>
            <h3 className="text-sm font-bold text-slate-900">Evidence Coverage</h3>
            <p className="text-xs text-slate-500">Retrieval and subtask traceability</p>
          </div>
        </div>
        {percentage !== null && (
          <span className={`rounded-full px-3 py-1 text-xs font-semibold ${percentage >= 80 ? "bg-emerald-50 text-emerald-700" : percentage >= 50 ? "bg-amber-50 text-amber-700" : "bg-rose-50 text-rose-700"}`}>
            {percentage}% covered
          </span>
        )}
      </div>

      <div className="grid grid-cols-2 gap-3 p-4 md:grid-cols-2 md:p-5">
        <div className="rounded-xl bg-slate-50 p-3">
          <p className="text-xs font-medium text-slate-500">Sources contributing</p>
          <p className="mt-1 text-2xl font-bold tracking-tight text-slate-900">
            {data.sources ? `${data.sources.found}/${data.sources.total}` : "—"}
          </p>
        </div>
        <div className="rounded-xl bg-slate-50 p-3">
          <p className="text-xs font-medium text-slate-500">Subtasks with evidence</p>
          <p className="mt-1 text-2xl font-bold tracking-tight text-slate-900">
            {data.subtasks ? `${data.subtasks.found}/${data.subtasks.total}` : "—"}
          </p>
        </div>
      </div>

      {data.tasks.length > 0 && (
        <div className="px-4 pb-4 md:px-5 md:pb-5">
          <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400">Task breakdown</p>
          <div className="space-y-2">
            {data.tasks.map((task) => {
              const covered = task.subtasks.filter((item) => item.status === "covered").length;
              return (
                <details key={task.number} className="group rounded-xl border border-slate-200">
                  <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-3.5 py-3">
                    <span className="min-w-0">
                      <span className="block text-sm font-semibold text-slate-800">Task {task.number}: {task.title}</span>
                      <span className="mt-0.5 block text-xs text-slate-500">{covered} of {task.subtasks.length} subtasks covered</span>
                    </span>
                    <span className={`shrink-0 rounded-full px-2.5 py-1 text-[11px] font-semibold ${covered === task.subtasks.length ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-700"}`}>
                      {covered}/{task.subtasks.length}
                    </span>
                  </summary>
                  <div className="space-y-2 border-t border-slate-100 bg-slate-50/60 p-3">
                    {task.subtasks.map((item, index) => (
                      <div key={index} className="flex gap-2.5 rounded-lg bg-white p-3">
                        <span className={`mt-0.5 h-2 w-2 shrink-0 rounded-full ${item.status === "covered" ? "bg-emerald-500" : "bg-amber-500"}`} />
                        <div className="min-w-0">
                          <p className="text-sm leading-5 text-slate-700">{item.text}</p>
                          <p className="mt-1 text-[11px] text-slate-400">
                            {item.status === "covered" ? `Sources ${item.sources} · ${item.statements} statements` : "No traceable evidence found"}
                          </p>
                        </div>
                      </div>
                    ))}
                  </div>
                </details>
              );
            })}
          </div>
        </div>
      )}
      <div className="border-t border-slate-100 px-4 py-3 md:px-5">
        <p className="text-xs leading-5 text-slate-500">
          Coverage is a screening signal based on topical traceability, not confirmation of evidence quality or factual accuracy.
        </p>
      </div>
    </section>
  );
}

function ReportBody({ markdown }) {
  const lines = normalizeMarkdownLayout(markdown).split("\n");
  const blocks = [];
  let list = [];
  let ordered = false;

  const flush = () => {
    if (!list.length) return;
    const ListTag = ordered ? "ol" : "ul";
    blocks.push(
      <ListTag key={`list-${blocks.length}`} className={`${ordered ? "list-decimal" : "list-disc"} ml-5 my-3 space-y-2 text-sm leading-7 text-slate-600`}>
        {list.map((item, i) => <li key={i}>{renderInline(item)}</li>)}
      </ListTag>
    );
    list = [];
  };

  lines.forEach((raw, index) => {
    const line = raw.trim();
    if (!line) { flush(); return; }
    const heading = line.match(/^(#{1,3})\s+(.+)$/);
    if (heading) {
      flush();
      const level = heading[1].length;
      const Tag = level === 1 ? "h1" : level === 2 ? "h2" : "h3";
      blocks.push(<Tag key={index} className={level === 1 ? "mb-5 text-2xl font-bold tracking-tight text-slate-900 md:text-3xl" : level === 2 ? "mb-3 mt-8 border-b border-slate-100 pb-2 text-lg font-bold text-slate-900" : "mb-2 mt-5 text-sm font-bold text-slate-800"}>{heading[2]}</Tag>);
      return;
    }
    const bullet = line.match(/^[-*]\s+(.+)$/);
    const number = line.match(/^\d+[.)]\s+(.+)$/);
    if (bullet || number) {
      const isOrdered = Boolean(number);
      if (list.length && ordered !== isOrdered) flush();
      ordered = isOrdered;
      list.push((bullet || number)[1]);
      return;
    }
    flush();
    if (/^\*\*[^*]+\*\*$/.test(line)) {
      blocks.push(<p key={index} className="mt-4 text-sm font-semibold text-slate-800">{renderInline(line)}</p>);
    } else {
      blocks.push(<p key={index} className="my-2 text-sm leading-7 text-slate-600">{renderInline(line)}</p>);
    }
  });
  flush();
  return <div className="report-content">{blocks}</div>;
}

export default function ResearchReports() {
  const [reports, setReports] = useState([]);
  const [search, setSearch] = useState("");
  const [selectedId, setSelectedId] = useState(null);
  const [selectedDetail, setSelectedDetail] = useState(null);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [historyError, setHistoryError] = useState("");
  const [deleteLoading, setDeleteLoading] = useState(false);

  const reportKey = (report, index = 0) =>
    report?.run_id || report?.id || `${getTitle(report)}-${report?.started_at || report?.created_at || index}`;

  const refreshReports = async () => {
    setLoadingHistory(true);
    setHistoryError("");
    try {
      const response = await getResearchHistory({ limit: 100, offset: 0 });
      const items = Array.isArray(response?.items) ? response.items : [];
      setReports(items);
      setSelectedId((current) =>
        items.some((item, index) => reportKey(item, index) === current)
          ? current
          : items.length ? reportKey(items[0], 0) : null
      );
    } catch (error) {
      console.error("Could not load research history:", error);
      setHistoryError(error.message || "Unable to load research history.");
      setReports([]);
      setSelectedId(null);
    } finally {
      setLoadingHistory(false);
    }
  };

  useEffect(() => {
    refreshReports();
  }, []);

  useEffect(() => {
    if (!selectedId) {
      setSelectedDetail(null);
      return;
    }
    let cancelled = false;
    setLoadingDetail(true);
    setSelectedDetail(null);
    getResearchHistoryDetail(selectedId)
      .then((detail) => { if (!cancelled) setSelectedDetail(detail); })
      .catch((error) => {
        console.error("Could not load report details:", error);
        if (!cancelled) setHistoryError(error.message || "Unable to load report details.");
      })
      .finally(() => { if (!cancelled) setLoadingDetail(false); });
    return () => { cancelled = true; };
  }, [selectedId]);

  const deleteSelectedReport = async () => {
    if (!selectedReport?.run_id || deleteLoading) return;
    const title = getTitle(selectedReport);
    const confirmed = window.confirm(
      `Delete "${title}" from your saved research reports? This cannot be undone.`
    );
    if (!confirmed) return;

    setDeleteLoading(true);
    try {
      await deleteResearchHistory(selectedReport.run_id);
      const remaining = reports.filter((item) => item.run_id !== selectedReport.run_id);
      setReports(remaining);
      setSelectedDetail(null);
      setSelectedId(remaining.length ? reportKey(remaining[0], 0) : null);
      setHistoryError("");
    } catch (error) {
      console.error("Could not delete saved research report:", error);
      window.alert(error.message || "Unable to delete this report.");
    } finally {
      setDeleteLoading(false);
    }
  };

  const filteredReports = useMemo(
    () =>
      reports.filter((item) =>
        getTitle(item).toLowerCase().includes(search.toLowerCase())
      ),
    [reports, search]
  );

  const selectedSummary =
    filteredReports.find((item, index) => reportKey(item, reports.indexOf(item)) === selectedId) || filteredReports[0] || null;
  const selectedReport = selectedDetail && selectedDetail.run_id === selectedSummary?.run_id
    ? { ...selectedSummary, ...selectedDetail }
    : selectedSummary;

  const rawMarkdown = getReportText(selectedReport);
  const markdownKeyFindings = extractMarkdownSection(rawMarkdown, "Key Findings");
  const evidenceCoverage = extractMarkdownSection(rawMarkdown, "Evidence Coverage");
  // Display the exact Key Findings selected by Writer in its saved report.
  // Do not prefer raw Researcher findings from the history metadata.
  const keyFindings = normalizeFindingItems(markdownKeyFindings);
  const markdown = removeMarkdownSections(rawMarkdown, ["Key Findings", "Evidence Coverage"]);
  const sourceCount = getSourceCount(selectedReport);
  const created =
    selectedReport?.createdAt ||
    selectedReport?.created_at ||
    selectedReport?.date ||
    selectedReport?.started_at ||
    selectedReport?.finished_at;
  const parsedDate = created ? new Date(created) : null;
  const dateLabel =
    parsedDate && !Number.isNaN(parsedDate.getTime())
      ? parsedDate.toLocaleDateString(undefined, {
          year: "numeric",
          month: "short",
          day: "numeric",
        })
      : "Date unavailable";

  const totalSources = reports.reduce((sum, report) => sum + getSourceCount(report), 0);

  const completedCount = reports.filter((report) => {
    const status = String(report.status || "").toLowerCase();
    return (
      !status ||
      status === "success" ||
      status === "completed" ||
      Number(report.workflow?.completed_agents || 0) >= 5
    );
  }).length;

  return (
    <div className="w-full min-w-0 space-y-6">
      {/* Page heading */}
      <div className="flex flex-col justify-between gap-4 lg:flex-row lg:items-end">
        <div>
          <div className="mb-2 inline-flex items-center gap-2 rounded-full border border-violet-100 bg-violet-50 px-3 py-1 text-[11px] font-bold tracking-[0.14em] text-violet-700">
            <BookOpen size={13} /> RESEARCH LIBRARY
          </div>
          <h1 className="text-3xl font-bold tracking-tight text-slate-900">
            Research Reports
          </h1>
          <p className="mt-2 max-w-xl text-sm leading-6 text-slate-500">
            Explore completed research, review key findings, and open the supporting evidence when you need it.
          </p>
        </div>
        <button
          onClick={refreshReports}
          className="inline-flex w-fit items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-semibold text-slate-600 shadow-sm transition hover:border-violet-200 hover:bg-violet-50 hover:text-violet-700"
        >
          <RefreshCw size={15} /> Refresh library
        </button>
      </div>

      {/* Summary cards */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        {[
          {
            label: "Saved reports",
            value: reports.length,
            icon: FileText,
            note: "Research sessions",
          },
          {
            label: "Completed",
            value: completedCount,
            icon: FileCheck2,
            note: "Available in your library",
          },
          {
            label: "Sources collected",
            value: totalSources,
            icon: BookOpen,
            note: "Across saved reports",
          },
        ].map(({ label, value, icon: Icon, note }) => (
          <div
            key={label}
            className="rounded-2xl border border-slate-200/80 bg-white p-4 shadow-[0_2px_12px_rgba(15,23,42,0.03)]"
          >
            <div className="flex items-center justify-between">
              <span className="text-sm font-medium text-slate-500">{label}</span>
              <span className="rounded-xl bg-violet-50 p-2 text-violet-600">
                <Icon size={17} />
              </span>
            </div>
            <div className="mt-3 text-3xl font-bold tracking-tight text-slate-900">
              {value}
            </div>
            <p className="mt-1 text-xs text-slate-400">{note}</p>
          </div>
        ))}
      </div>

      {/* Library and report preview */}
      <div className="grid min-w-0 grid-cols-1 items-stretch gap-5 xl:grid-cols-[330px_minmax(0,1fr)]">
        <aside className="flex h-[560px] min-h-[560px] flex-col overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-[0_2px_12px_rgba(15,23,42,0.03)]">
          <div className="border-b border-slate-100 p-4">
            <div className="flex items-center justify-between gap-3">
              <div>
                <h2 className="font-bold text-slate-900">Your library</h2>
                <p className="mt-0.5 text-xs text-slate-400">
                  {filteredReports.length} of {reports.length} reports
                </p>
              </div>
              <span className="rounded-lg bg-slate-100 px-2.5 py-1 text-xs font-semibold text-slate-500">
                {reports.length}
              </span>
            </div>
            <div className="relative mt-4">
              <Search
                size={16}
                className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400"
              />
              <input
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Search research topics..."
                className="w-full rounded-xl border border-slate-200 bg-slate-50 py-2.5 pl-9 pr-3 text-sm outline-none transition placeholder:text-slate-400 focus:border-violet-400 focus:bg-white"
              />
            </div>
          </div>

          {historyError && <div className="mx-3 mb-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">{historyError}</div>}
          {loadingHistory ? (
            <div className="px-6 py-12 text-center text-sm text-slate-500">Loading research history...</div>
          ) : filteredReports.length ? (
            <div className="min-h-0 flex-1 space-y-1 overflow-y-auto p-2">
              {filteredReports.map((report) => {
                const originalIndex = reports.indexOf(report);
                const key = reportKey(report, originalIndex);
                const active = selectedReport === report;
                const reportSources = getSourceCount(report);
                const reportDate = report.createdAt || report.created_at || report.date || report.started_at || report.finished_at;
                const date = reportDate ? new Date(reportDate) : null;

                return (
                  <button
                    key={key}
                    onClick={() => setSelectedId(key)}
                    className={`group w-full rounded-xl border p-3.5 text-left transition ${
                      active
                        ? "border-violet-200 bg-violet-50/80 shadow-sm"
                        : "border-transparent hover:border-slate-200 hover:bg-slate-50"
                    }`}
                  >
                    <div className="flex items-start gap-3">
                      <span
                        className={`mt-0.5 rounded-lg p-2 ${
                          active
                            ? "bg-white text-violet-600"
                            : "bg-slate-100 text-slate-500 group-hover:bg-white"
                        }`}
                      >
                        <FileText size={16} />
                      </span>
                      <div className="min-w-0 flex-1">
                        <p className="line-clamp-2 text-sm font-semibold leading-5 text-slate-800">
                          {getTitle(report)}
                        </p>
                        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-400">
                          <span className="inline-flex items-center gap-1">
                            <CalendarDays size={11} />
                            {date && !Number.isNaN(date.getTime())
                              ? date.toLocaleDateString()
                              : "Date unavailable"}
                          </span>
                          <span className="inline-flex items-center gap-1">
                            <BookOpen size={11} /> {reportSources} sources
                          </span>
                        </div>
                      </div>
                      <ChevronRight
                        size={15}
                        className={`mt-1 shrink-0 ${
                          active ? "text-violet-600" : "text-slate-300"
                        }`}
                      />
                    </div>
                  </button>
                );
              })}
            </div>
          ) : (
            <div className="px-6 py-12 text-center">
              <span className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-slate-100 text-slate-400">
                <FileText size={22} />
              </span>
              <p className="mt-3 text-sm font-semibold text-slate-700">
                {reports.length ? "No matching reports" : "Your library is empty"}
              </p>
              <p className="mt-1 text-xs leading-5 text-slate-400">
                {reports.length
                  ? "Try a different topic or search term."
                  : "Complete a research run and its report will appear here."}
              </p>
            </div>
          )}
        </aside>

        <section className="flex h-[560px] min-h-[560px] min-w-0 flex-col overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-[0_2px_12px_rgba(15,23,42,0.03)]">
          {selectedReport ? (
            <>
              <div className="border-b border-slate-100 bg-gradient-to-r from-violet-50/80 via-white to-white px-5 py-5 md:px-7">
                <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-start">
                  <div className="min-w-0">
                    <div className="mb-2 inline-flex items-center gap-1.5 text-xs font-semibold text-violet-700">
                      <Sparkles size={14} /> GENERATED RESEARCH
                    </div>
                    <h2 className="max-w-3xl text-xl font-bold leading-7 tracking-tight text-slate-900 md:text-2xl">
                      {getTitle(selectedReport)}
                    </h2>
                    <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-slate-500">
                      <span className="inline-flex items-center gap-1.5">
                        <CalendarDays size={13} /> {dateLabel}
                      </span>
                      <span className="inline-flex items-center gap-1.5">
                        <BookOpen size={13} /> {sourceCount} sources
                      </span>
                      {(selectedReport.execution_time_seconds ??
                        selectedReport.workflow?.execution_time_seconds) && (
                        <span className="inline-flex items-center gap-1.5">
                          <Clock3 size={13} />
                          {Math.round(
                            selectedReport.execution_time_seconds ??
                              selectedReport.workflow.execution_time_seconds
                          )} sec
                        </span>
                      )}
                    </div>
                  </div>
                  <div className="flex shrink-0 flex-wrap items-center gap-2">
                    <button
                      onClick={deleteSelectedReport}
                      disabled={deleteLoading}
                      title="Delete this report"
                      aria-label={`Delete report: ${getTitle(selectedReport)}`}
                      className="inline-flex items-center justify-center gap-2 rounded-xl border border-rose-200 bg-white px-3.5 py-2.5 text-sm font-semibold text-rose-600 transition hover:bg-rose-50"
                    >
                      <Trash2 size={15} /> {deleteLoading ? "Deleting..." : "Delete"}
                    </button>
                    <button
                      onClick={() => window.print()}
                      className="inline-flex items-center justify-center gap-2 rounded-xl bg-violet-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-violet-700"
                    >
                      <Printer size={15} /> Export PDF
                    </button>
                  </div>
                </div>
              </div>

              <article className="report-print min-h-0 flex-1 overflow-y-auto overscroll-contain p-5 md:p-7">
                {loadingDetail ? (
                  <div className="py-10 text-center text-sm text-slate-500">Loading saved report...</div>
                ) : (<>
                <KeyFindingsPanel findings={keyFindings} />
                <EvidenceCoveragePanel content={evidenceCoverage} />
                {markdown ? (
                  <ReportBody markdown={markdown} />
                ) : (
                  <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm leading-6 text-amber-800">
                    This saved entry does not contain a report body. The report metadata is available, but the Writer output was not saved with this record.
                  </div>
                )}

                {selectedReport.critic?.verdict && (
                  <div className="mt-6 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3">
                    <div>
                      <p className="text-xs font-semibold uppercase tracking-wide text-slate-400">
                        Quality review
                      </p>
                      <p className="mt-1 text-sm font-semibold text-slate-700">
                        {selectedReport.critic.verdict}
                      </p>
                    </div>
                    {selectedReport.critic.quality_score != null && (
                      <span className="rounded-lg bg-white px-3 py-1.5 text-sm font-bold text-slate-700 shadow-sm">
                        Score {selectedReport.critic.quality_score}
                      </span>
                    )}
                  </div>
                )}
                </>)}
              </article>
            </>
          ) : (
            <div className="flex min-h-[480px] flex-col items-center justify-center px-8 py-14 text-center">
              <span className="flex h-16 w-16 items-center justify-center rounded-2xl bg-violet-50 text-violet-600">
                <BookOpen size={28} />
              </span>
              <h2 className="mt-5 text-lg font-bold text-slate-900">
                Select a research report
              </h2>
              <p className="mt-2 max-w-sm text-sm leading-6 text-slate-500">
                Choose a saved report from your library to review its summary, findings, analysis and references.
              </p>
            </div>
          )}
        </section>
      </div>

      <style>{`
        @media print {
          body * { visibility: hidden !important; }
          .report-print, .report-print * { visibility: visible !important; }
          .report-print {
            position: absolute;
            inset: 0;
            width: 100%;
            max-height: none !important;
            min-height: 0 !important;
            overflow: visible !important;
            padding: 24px !important;
            background: white !important;
          }
          .report-print details { display: block !important; }
          .report-print details > summary { display: none !important; }
          .report-print details > div { display: block !important; border-top: 0 !important; }
        }
      `}</style>
    </div>
  );
}