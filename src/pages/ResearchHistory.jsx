import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  Search,
  History,
  CalendarDays,
  Clock3,
  CheckCircle2,
  AlertCircle,
  LoaderCircle,
  FileText,
  BookOpen,
  ArrowUpRight,
  RotateCcw,
  Trash2,
  ChevronDown,
  ChevronUp,
  Sparkles,
  Filter,
} from "lucide-react";

const STORAGE_KEY = "researchforge_reports";

function unwrapRun(value) {
  let current = value;
  for (let i = 0; i < 4; i += 1) {
    if (!current || typeof current !== "object" || Array.isArray(current)) break;
    const nested = current.result || current.response || current.data;
    if (!nested || nested === current) break;
    current = nested;
  }
  return current;
}

function readSavedRuns() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    const list = Array.isArray(parsed)
      ? parsed
      : parsed?.reports || parsed?.history || parsed?.items || [];
    return Array.isArray(list) ? list : [];
  } catch (error) {
    console.error("Could not read ResearchForge history:", error);
    return [];
  }
}

function asText(value) {
  if (typeof value === "string") return value.trim();
  if (typeof value === "number") return String(value);
  return "";
}

function normalizeFindings(run) {
  const candidates = [
    run?.findings,
    run?.researcher?.findings,
    run?.report?.findings,
    run?.report?.key_findings,
    run?.critic?.findings,
  ];
  const found = candidates.find(Array.isArray) || [];
  return found
    .map((item) => {
      if (typeof item === "string") return item.trim();
      return asText(item?.claim || item?.finding || item?.text || item?.statement);
    })
    .filter(Boolean)
    .slice(0, 8);
}

function formatDate(value) {
  if (!value) return "Date unavailable";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Date unavailable";
  return date.toLocaleDateString(undefined, {
    year: "numeric",
    month: "long",
    day: "2-digit",
  });
}

function formatTime(value) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString(undefined, {
    hour: "2-digit",
    minute: "2-digit",
  });
}

function normalizeRun(raw, index) {
  const run = unwrapRun(raw);
  const reportObject = run?.report && typeof run.report === "object"
    ? run.report
    : {};
  const timestamp =
    run?.created_at ||
    run?.timestamp ||
    run?.completed_at ||
    run?.started_at ||
    raw?.created_at ||
    raw?.timestamp ||
    null;

  const workflow = run?.workflow || {};
  const failed = String(run?.status || "").toLowerCase() === "failed";
  const running = String(run?.status || "").toLowerCase() === "running";
  const status = failed
    ? "Failed"
    : running
      ? "Running"
      : run?.status || (workflow?.completed_agents >= 5 ? "Completed" : "Completed");

  const sourceList = Array.isArray(run?.sources)
    ? run.sources
    : Array.isArray(run?.researcher?.sources)
      ? run.researcher.sources
      : [];
  const durationSeconds =
    workflow?.execution_time_seconds ??
    run?.execution_time_seconds ??
    run?.duration_seconds;

  const summary =
    asText(reportObject?.executive_summary) ||
    asText(reportObject?.summary) ||
    asText(run?.summary) ||
    asText(run?.researcher?.summary) ||
    "A saved ResearchForge AI research session. Open Reports to view the complete generated report.";

  const title =
    asText(run?.topic) ||
    asText(run?.title) ||
    asText(raw?.topic) ||
    `Research session ${index + 1}`;

  const id =
    run?.id ??
    run?.run_id ??
    raw?.id ??
    raw?.run_id ??
    `${title}-${timestamp || index}`;

  return {
    id: String(id),
    title,
    category: asText(run?.category) || asText(run?.domain) || "Research",
    date: formatDate(timestamp),
    time: formatTime(timestamp),
    status: ["Completed", "Running", "Failed"].includes(status) ? status : "Completed",
    sources: sourceList.length || Number(run?.source_count) || 0,
    duration:
      typeof durationSeconds === "number"
        ? `${Math.round(durationSeconds)} sec`
        : asText(run?.duration) || "Not available",
    mode: asText(run?.depth) || asText(run?.mode) || "Research",
    summary,
    findings: normalizeFindings(run),
    topic: title,
  };
}

function StatusBadge({ status }) {
  const styles = {
    Completed: "bg-emerald-50 text-emerald-700",
    Running: "bg-blue-50 text-blue-700",
    Failed: "bg-amber-50 text-amber-700",
  };
  const icons = {
    Completed: CheckCircle2,
    Running: LoaderCircle,
    Failed: AlertCircle,
  };
  const Icon = icons[status] || AlertCircle;

  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-semibold ${styles[status] || "bg-slate-100 text-slate-600"}`}>
      <Icon size={13} className={status === "Running" ? "animate-spin" : ""} />
      {status}
    </span>
  );
}

export default function ResearchHistory() {
  const navigate = useNavigate();
  const [history, setHistory] = useState(() =>
    readSavedRuns().map(normalizeRun)
  );
  const [search, setSearch] = useState("");
  const [activeStatus, setActiveStatus] = useState("All");
  const [expandedId, setExpandedId] = useState(null);

  useEffect(() => {
    const refreshHistory = () => {
      setHistory(readSavedRuns().map(normalizeRun));
    };
    window.addEventListener("storage", refreshHistory);
    window.addEventListener("researchforge:report-saved", refreshHistory);
    return () => {
      window.removeEventListener("storage", refreshHistory);
      window.removeEventListener("researchforge:report-saved", refreshHistory);
    };
  }, []);

  const completedCount = history.filter((item) => item.status === "Completed").length;
  const runningCount = history.filter((item) => item.status === "Running").length;
  const failedCount = history.filter((item) => item.status === "Failed").length;

  const filteredHistory = useMemo(() => {
    return history.filter((item) => {
      const query = search.toLowerCase();
      const matchesSearch =
        item.title.toLowerCase().includes(query) ||
        item.category.toLowerCase().includes(query);
      const matchesStatus = activeStatus === "All" || item.status === activeStatus;
      return matchesSearch && matchesStatus;
    });
  }, [history, search, activeStatus]);

  const handleDelete = (id) => {
    if (!window.confirm("Delete this research history entry?")) return;

    const remaining = readSavedRuns().filter((raw, index) => {
      const item = normalizeRun(raw, index);
      return item.id !== id;
    });

    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(remaining));
      setHistory(remaining.map(normalizeRun));
      if (expandedId === id) setExpandedId(null);
    } catch (error) {
      console.error("Could not update ResearchForge history:", error);
      window.alert("Could not delete this entry from local storage.");
    }
  };

  const handleReopen = (item) => {
    navigate("/new-research", { state: { topic: item.topic } });
  };

  return (
    <div className="w-full min-w-0">
      <div className="mb-6 flex flex-col justify-between gap-4 lg:flex-row lg:items-center">
        <div>
          <div className="mb-2 flex items-center gap-2 text-sm font-semibold text-violet-600">
            <History size={16} />
            ACTIVITY CENTER
          </div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 md:text-3xl">
            Research History
          </h1>
          <p className="mt-1.5 text-sm text-slate-500">
            Your saved ResearchForge AI sessions.
          </p>
        </div>
        <button
          onClick={() => navigate("/new-research")}
          className="flex w-fit items-center gap-2 rounded-xl bg-violet-600 px-4 py-3 text-sm font-semibold text-white shadow-md shadow-violet-100 transition hover:bg-violet-700"
        >
          <Sparkles size={16} />
          New Research
        </button>
      </div>

      <div className="mb-6 grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {[
          { label: "Total Sessions", value: history.length, note: "Saved research runs", icon: History, iconClass: "bg-violet-50 text-violet-600" },
          { label: "Completed", value: completedCount, note: "Successful sessions", icon: CheckCircle2, iconClass: "bg-emerald-50 text-emerald-600" },
          { label: "Running", value: runningCount, note: "In progress", icon: LoaderCircle, iconClass: "bg-blue-50 text-blue-600" },
          { label: "Failed", value: failedCount, note: "Incomplete sessions", icon: AlertCircle, iconClass: "bg-amber-50 text-amber-600" },
        ].map((stat) => {
          const Icon = stat.icon;
          return (
            <div key={stat.label} className="rounded-2xl border border-slate-100 bg-white p-5 shadow-sm">
              <div className="flex items-center justify-between">
                <p className="text-sm font-medium text-slate-500">{stat.label}</p>
                <div className={`rounded-xl p-2.5 ${stat.iconClass}`}>
                  <Icon size={19} />
                </div>
              </div>
              <h2 className="mt-3 text-3xl font-bold text-slate-900">{stat.value}</h2>
              <p className="mt-1 text-xs text-slate-400">{stat.note}</p>
            </div>
          );
        })}
      </div>

      <section className="overflow-hidden rounded-2xl border border-slate-100 bg-white shadow-sm">
        <div className="flex flex-col justify-between gap-4 border-b border-slate-100 p-5 lg:flex-row lg:items-center">
          <div>
            <h2 className="font-bold text-slate-900">Previous Research Sessions</h2>
            <p className="mt-1 text-xs text-slate-400">
              {filteredHistory.length} saved sessions displayed
            </p>
          </div>
          <div className="flex flex-col gap-3 sm:flex-row">
            <div className="relative min-w-0 sm:w-64">
              <Search size={17} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-400" />
              <input
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Search research..."
                className="w-full rounded-xl border border-slate-200 bg-slate-50 py-3 pl-10 pr-3 text-sm outline-none focus:border-violet-400 focus:bg-white"
              />
            </div>
            <div className="relative">
              <Filter size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
              <select
                value={activeStatus}
                onChange={(event) => setActiveStatus(event.target.value)}
                className="w-full appearance-none rounded-xl border border-slate-200 bg-white py-3 pl-9 pr-9 text-sm text-slate-600 outline-none focus:border-violet-400 sm:w-44"
              >
                <option value="All">All Statuses</option>
                <option value="Completed">Completed</option>
                <option value="Running">Running</option>
                <option value="Failed">Failed</option>
              </select>
            </div>
          </div>
        </div>

        <div className="divide-y divide-slate-100">
          {filteredHistory.length > 0 ? (
            filteredHistory.map((item) => {
              const isExpanded = expandedId === item.id;
              return (
                <div key={item.id}>
                  <div className="flex flex-col gap-4 p-5 transition hover:bg-violet-50/30 lg:flex-row lg:items-center lg:justify-between">
                    <div className="flex min-w-0 items-start gap-4">
                      <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-violet-50 text-violet-600">
                        <FileText size={20} />
                      </div>
                      <div className="min-w-0 flex-1">
                        <h3 className="font-semibold leading-6 text-slate-800">{item.title}</h3>
                        <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-slate-400">
                          <span className="rounded-md bg-slate-100 px-2.5 py-1 font-medium text-slate-600">{item.category}</span>
                          <span className="flex items-center gap-1"><CalendarDays size={13} />{item.date}</span>
                          {item.time && <span className="flex items-center gap-1"><Clock3 size={13} />{item.time}</span>}
                        </div>
                      </div>
                    </div>
                    <div className="flex flex-wrap items-center gap-3 lg:justify-end">
                      <StatusBadge status={item.status} />
                      <span className="flex items-center gap-1.5 text-xs text-slate-500">
                        <BookOpen size={14} />{item.sources} sources
                      </span>
                      <button
                        onClick={() => setExpandedId(isExpanded ? null : item.id)}
                        className="flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-600 transition hover:border-violet-200 hover:bg-violet-50 hover:text-violet-700"
                      >
                        {isExpanded ? "Close" : "Details"}
                        {isExpanded ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                      </button>
                      <button
                        onClick={() => handleDelete(item.id)}
                        title="Delete history entry"
                        className="flex h-9 w-9 items-center justify-center rounded-lg border border-slate-200 text-slate-400 transition hover:border-amber-200 hover:bg-amber-50 hover:text-amber-700"
                      >
                        <Trash2 size={15} />
                      </button>
                    </div>
                  </div>

                  {isExpanded && (
                    <div className="border-t border-violet-100 bg-violet-50/30 px-5 py-6 md:px-10">
                      <div className="grid gap-6 lg:grid-cols-2">
                        <div>
                          <h4 className="mb-3 flex items-center gap-2 text-sm font-bold text-slate-800">
                            <FileText size={16} className="text-violet-600" />Research Summary
                          </h4>
                          <p className="text-sm leading-7 text-slate-600">{item.summary}</p>
                          <div className="mt-5 grid grid-cols-2 gap-3">
                            <div className="rounded-xl border border-slate-100 bg-white p-3">
                              <p className="text-xs text-slate-400">Research Mode</p>
                              <p className="mt-1 text-sm font-semibold text-slate-700">{item.mode}</p>
                            </div>
                            <div className="rounded-xl border border-slate-100 bg-white p-3">
                              <p className="text-xs text-slate-400">Duration</p>
                              <p className="mt-1 text-sm font-semibold text-slate-700">{item.duration}</p>
                            </div>
                          </div>
                        </div>
                        <div>
                          <h4 className="mb-3 flex items-center gap-2 text-sm font-bold text-slate-800">
                            <Sparkles size={16} className="text-violet-600" />Key Findings
                          </h4>
                          {item.findings.length > 0 ? (
                            <div className="space-y-3">
                              {item.findings.map((finding, index) => (
                                <div key={`${item.id}-finding-${index}`} className="flex gap-3">
                                  <CheckCircle2 size={16} className="mt-0.5 shrink-0 text-violet-600" />
                                  <p className="text-sm leading-6 text-slate-600">{finding}</p>
                                </div>
                              ))}
                            </div>
                          ) : (
                            <p className="text-sm text-slate-500">The saved run does not contain separately structured findings.</p>
                          )}
                        </div>
                      </div>
                      <div className="mt-5 flex flex-wrap gap-3 border-t border-violet-100 pt-5">
                        <button
                          onClick={() => handleReopen(item)}
                          className="flex items-center gap-2 rounded-xl bg-violet-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-violet-700"
                        >
                          <RotateCcw size={15} />Start Similar Research
                        </button>
                        <button
                          onClick={() => navigate("/reports")}
                          className="flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-semibold text-slate-600 transition hover:border-violet-200 hover:text-violet-700"
                        >
                          <ArrowUpRight size={15} />Open Reports
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              );
            })
          ) : (
            <div className="px-5 py-16 text-center">
              <History size={30} className="mx-auto text-slate-300" />
              <h3 className="mt-3 font-semibold text-slate-700">
                {history.length === 0 ? "No saved research sessions yet" : "No research history found"}
              </h3>
              <p className="mt-1 text-sm text-slate-400">
                {history.length === 0
                  ? "Completed research runs will appear here when they are saved."
                  : "Try another search term or status filter."}
              </p>
              {history.length === 0 ? (
                <button
                  onClick={() => navigate("/new-research")}
                  className="mt-4 rounded-xl bg-violet-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-violet-700"
                >
                  Start your first research
                </button>
              ) : (
                <button
                  onClick={() => { setSearch(""); setActiveStatus("All"); }}
                  className="mt-4 text-sm font-semibold text-violet-600"
                >
                  Clear filters
                </button>
              )}
            </div>
          )}
        </div>
      </section>

      <div className="mt-6 flex items-center gap-3 rounded-2xl border border-violet-100 bg-violet-50/60 p-4">
        <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-white text-violet-600">
          <Sparkles size={19} />
        </div>
        <div>
          <p className="text-sm font-semibold text-slate-800">Research Activity Archive</p>
          <p className="mt-1 text-xs leading-5 text-slate-500">
            This page reads saved sessions from this browser's local storage. It does not display invented sample sessions.
          </p>
        </div>
      </div>
    </div>
  );
}