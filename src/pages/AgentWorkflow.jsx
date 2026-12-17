import { useEffect, useMemo, useState } from "react";
import { getResearchHistory, getResearchHistoryDetail } from "../services/api";
import { motion, AnimatePresence } from "framer-motion";
import {
  BrainCircuit, Search, ShieldCheck, FilePenLine, ClipboardCheck,
  Workflow, Clock3, CircleCheck, AlertCircle, ChevronDown,
  ChevronRight, FileText, Activity, Database, Info
} from "lucide-react";

const STORAGE_KEY = "researchforge_reports";

const agents = [
  { key: "planner", id: "01", name: "Planner Agent", role: "Research Strategist", icon: BrainCircuit, tone: "violet", description: "Breaks the research topic into structured tasks and creates the research plan.", fallbackInput: "User research query", fallbackOutput: "Structured research plan" },
  { key: "researcher", id: "02", name: "Researcher Agent", role: "Information Explorer", icon: Search, tone: "blue", description: "Searches for relevant academic sources and extracts supporting evidence.", fallbackInput: "Research plan", fallbackOutput: "Research findings and sources" },
  { key: "verifier", id: "03", name: "Verifier Agent", role: "Evidence Analyst", icon: ShieldCheck, tone: "cyan", description: "Checks claims against retrieved source content and flags evidence limitations.", fallbackInput: "Research findings and sources", fallbackOutput: "Verification results" },
  { key: "writer", id: "04", name: "Writer Agent", role: "Research Report Author", icon: FilePenLine, tone: "amber", description: "Builds a structured research report from the available evidence.", fallbackInput: "Verified findings", fallbackOutput: "Research report" },
  { key: "critic", id: "05", name: "Critic Agent", role: "Quality Evaluator", icon: ClipboardCheck, tone: "emerald", description: "Reviews the report and identifies quality issues and required revisions.", fallbackInput: "Research report", fallbackOutput: "Quality assessment" },
];

const tone = {
  violet: { icon: "bg-violet-100 text-violet-700", active: "border-violet-400 bg-violet-50", text: "text-violet-700", line: "bg-violet-500" },
  blue: { icon: "bg-blue-100 text-blue-700", active: "border-blue-400 bg-blue-50", text: "text-blue-700", line: "bg-blue-500" },
  cyan: { icon: "bg-cyan-100 text-cyan-700", active: "border-cyan-400 bg-cyan-50", text: "text-cyan-700", line: "bg-cyan-500" },
  amber: { icon: "bg-amber-100 text-amber-700", active: "border-amber-400 bg-amber-50", text: "text-amber-700", line: "bg-amber-500" },
  emerald: { icon: "bg-emerald-100 text-emerald-700", active: "border-emerald-400 bg-emerald-50", text: "text-emerald-700", line: "bg-emerald-500" },
};

function unwrapRun(item) {
  if (!item || typeof item !== "object") return {};
  return item.result || item.response || item.data || item;
}

function getTitle(item, index) {
  const run = unwrapRun(item);
  return run.topic || item?.topic || `Research run ${index + 1}`;
}

function getDate(item, run) {
  const raw = item?.createdAt || item?.date || run?.started_at || run?.created_at;
  if (!raw) return "Date not recorded";
  const date = new Date(raw);
  return Number.isNaN(date.getTime()) ? String(raw) : date.toLocaleString();
}

function duration(value) {
  if (value == null || !Number.isFinite(Number(value))) return "Not recorded";
  const n = Number(value);
  return n >= 60 ? `${Math.floor(n / 60)}m ${Math.round(n % 60)}s` : `${Math.round(n)}s`;
}

function statusFor(run, agent) {
  const metric = run?.agent_metrics?.[agent.key];
  const record = run?.agent_execution?.find?.((entry) => entry?.key === agent.key);
  const completedValue = run?.workflow?.agents || run?.workflow?.completed_agents_list || [];
  const completed = Array.isArray(completedValue) ? completedValue : [];
  if (metric?.status === "partial" || record?.status === "partial") return "Partial";
  if (metric?.status === "failed" || record?.status === "failed" || metric?.status === "error" || record?.status === "error") return "Failed";
  if (metric?.status === "success" || record?.status === "success" || completed.includes(agent.name)) return "Completed";
  const count = Number(run?.workflow?.completed_agents || 0);
  if (run?.status === "success" && count >= 5) return "Completed";
  return "Not run";
}

function executionFor(run, key) {
  return Array.isArray(run?.agent_execution) ? run.agent_execution.find((entry) => entry?.key === key) || null : null;
}

function payloadFor(run, key) {
  if (!run) return null;
  const aliases = {
    planner: ["planner", "research_plan", "plan"],
    researcher: ["researcher", "research_results"],
    verifier: ["verifier", "verification", "verification_result"],
    writer: ["writer", "report", "final_report"],
    critic: ["critic", "critique", "quality_review"],
  };
  const containers = [run, run.result, run.response, run.data].filter(Boolean);
  for (const container of containers) {
    for (const name of aliases[key] || [key]) {
      const value = container?.[name];
      if (value != null && value !== "") return value;
    }
  }
  // The final report is also a useful Writer output when only the report text was saved.
  if (key === "writer" && typeof run.report === "string" && run.report.trim()) return run.report;
  return null;
}

function displayValue(value) {
  if (value == null || value === "") return "No detailed data was saved for this section.";
  if (typeof value === "string") return value;
  try { return JSON.stringify(value, null, 2); } catch { return String(value); }
}

function Status({ value }) {
  const cls = value === "Completed" ? "bg-emerald-50 text-emerald-700" : value === "Partial" ? "bg-amber-50 text-amber-700" : value === "Failed" ? "bg-rose-50 text-rose-700" : "bg-slate-100 text-slate-500";
  const Icon = value === "Completed" ? CircleCheck : AlertCircle;
  return <span className={`inline-flex items-center gap-1 rounded-full px-2 py-1 text-xs font-semibold ${cls}`}><Icon size={11} />{value}</span>;
}

export default function AgentWorkflow() {
  const [savedReports, setSavedReports] = useState([]);
  const [selectedHistoryIndex, setSelectedHistoryIndex] = useState(0);
  const [selectedAgent, setSelectedAgent] = useState(0);
  const [selectedRun, setSelectedRun] = useState(null);
  const [selectedRunId, setSelectedRunId] = useState(null);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [historyError, setHistoryError] = useState("");

  const refreshHistory = async () => {
    setHistoryLoading(true);
    setHistoryError("");
    try {
      const response = await getResearchHistory({ limit: 100, offset: 0 });
      const items = Array.isArray(response?.items) ? response.items : [];
      setSavedReports(items);
      setSelectedHistoryIndex((current) => Math.min(current, Math.max(items.length - 1, 0)));
    } catch (error) {
      setHistoryError(error.message || "Unable to load research history from the backend.");
      setSavedReports([]);
    } finally {
      setHistoryLoading(false);
    }
  };

  useEffect(() => {
    refreshHistory();
    // Refresh when a new research run completes in another page of this app.
    window.addEventListener("researchforge:report-saved", refreshHistory);
    return () => window.removeEventListener("researchforge:report-saved", refreshHistory);
  }, []);

  const selectedItem = savedReports[selectedHistoryIndex] || null;

  useEffect(() => {
    let cancelled = false;
    const loadDetails = async () => {
      if (!selectedItem?.run_id) {
        setSelectedRun(null);
        setSelectedRunId(null);
        return;
      }
      setSelectedRun(null);
      setSelectedRunId(null);
      setDetailLoading(true);
      setHistoryError("");
      try {
        const detail = await getResearchHistoryDetail(selectedItem.run_id);
        if (!cancelled) {
          setSelectedRun(detail);
          setSelectedRunId(selectedItem.run_id);
        }
      } catch (error) {
        if (!cancelled) {
          setSelectedRun(null);
          setHistoryError(error.message || "Unable to load this research run's agent details.");
        }
      } finally {
        if (!cancelled) setDetailLoading(false);
      }
    };
    loadDetails();
    return () => { cancelled = true; };
  }, [selectedItem?.run_id]);

  const run = useMemo(
    () => selectedRun && selectedRunId === selectedItem?.run_id ? unwrapRun(selectedRun) : null,
    [selectedRun, selectedRunId, selectedItem?.run_id]
  );
  const agent = agents[selectedAgent];
  const AgentIcon = agent.icon;
  const execution = executionFor(run, agent.key);
  const metric = run?.agent_metrics?.[agent.key] || {};
  const payload = payloadFor(run, agent.key);
  const agentStatus = statusFor(run, agent);
  const completedCount = agents.filter((item) => ["Completed", "Partial"].includes(statusFor(run, item))).length;
  const progress = Math.round((completedCount / agents.length) * 100);
  const input = execution?.input_summary ?? metric?.input_summary ?? agent.fallbackInput;
  const output = execution?.output_summary ?? metric?.output_summary ?? metric;

  return (
    <div className="mx-auto max-w-[1500px] space-y-4 pb-6">
      <header className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="mb-1 flex items-center gap-2 text-xs font-bold tracking-[0.14em] text-violet-600"><Workflow size={14} /> AGENT EXECUTION HISTORY</div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Agent Workflow</h1>
          <p className="mt-1 text-xs text-slate-500">Choose a research run and inspect what each agent actually did.</p>
        </div>
        <div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-600">
          <Database size={14} className="text-violet-600" /> {savedReports.length} saved {savedReports.length === 1 ? "run" : "runs"}
        </div>
      </header>

      <section className="rounded-xl border border-slate-200 bg-white p-3 sm:p-4">
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <div className="min-w-0">
            <h2 className="text-sm font-bold text-slate-800">Research history</h2>
            <p className="mt-0.5 truncate text-sm text-slate-500">{run ? getTitle(selectedItem, selectedHistoryIndex) : "No saved research run selected"}</p>
          </div>
          {savedReports.length > 0 && (
            <div className="relative min-w-0 sm:w-[360px]">
              <select value={selectedHistoryIndex} onChange={(event) => { setSelectedHistoryIndex(Number(event.target.value)); setSelectedAgent(0); }} className="w-full appearance-none rounded-lg border border-slate-200 bg-slate-50 py-2 pl-3 pr-9 text-xs text-slate-700 outline-none transition focus:border-violet-400 focus:ring-2 focus:ring-violet-100">
                {savedReports.map((item, index) => <option key={unwrapRun(item).run_id || item.id || index} value={index}>{getTitle(item, index)} · {getDate(item, unwrapRun(item))}</option>)}
              </select>
              <ChevronDown size={14} className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-slate-400" />
            </div>
          )}
        </div>
        {run && <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-slate-100 pt-3 text-xs text-slate-500"><span><strong className="font-semibold text-slate-700">Date:</strong> {getDate(selectedItem, run)}</span><span><strong className="font-semibold text-slate-700">Run ID:</strong> {run.run_id || "Not recorded"}</span><span><strong className="font-semibold text-slate-700">Agents:</strong> {completedCount}/5 completed</span></div>}
        {historyLoading && <p className="mt-3 rounded-lg bg-slate-50 p-3 text-xs text-slate-500">Loading research history from the database...</p>}
        {!historyLoading && historyError && <div className="mt-3 rounded-lg bg-rose-50 p-3 text-xs text-rose-700">{historyError}</div>}
        {!historyLoading && !historyError && !selectedItem && <p className="mt-3 rounded-lg bg-slate-50 p-3 text-xs text-slate-500">No research runs found in the database yet. Complete a research run first.</p>}
        {selectedItem && detailLoading && <p className="mt-3 rounded-lg bg-violet-50 p-3 text-xs text-violet-700">Loading complete agent execution details...</p>}
      </section>

      {run && <section className="rounded-xl border border-slate-200 bg-white p-3 sm:p-4">
        <div className="mb-3 flex items-center justify-between gap-3">
          <div><h2 className="text-sm font-bold text-slate-800">Execution pipeline</h2><p className="mt-0.5 text-xs text-slate-500">Select an agent to view its execution record.</p></div>
          <span className="text-xs font-semibold text-violet-700">{progress}% complete</span>
        </div>
        <div className="mb-3 h-1.5 overflow-hidden rounded-full bg-slate-100"><div className="h-full rounded-full bg-violet-500 transition-all" style={{ width: `${progress}%` }} /></div>
        <div className="grid grid-cols-2 gap-2 md:grid-cols-5">
          {agents.map((item, index) => {
            const Icon = item.icon;
            const active = selectedAgent === index;
            const state = statusFor(run, item);
            return (
              <button key={item.key} type="button" onClick={() => setSelectedAgent(index)} className={`min-w-0 rounded-lg border p-2.5 text-left transition ${active ? tone[item.tone].active : "border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50"}`}>
                <div className="flex items-center justify-between gap-1"><span className={`flex h-7 w-7 items-center justify-center rounded-md ${tone[item.tone].icon}`}><Icon size={15} /></span><ChevronRight size={13} className={active ? tone[item.tone].text : "text-slate-300"} /></div>
                <p className="mt-2 truncate text-sm font-bold text-slate-800">{item.name}</p>
                <div className="mt-1"><Status value={state} /></div>
              </button>
            );
          })}
        </div>
      </section>}

      {run && <AnimatePresence mode="wait">
        <motion.section key={`${run?.run_id || selectedHistoryIndex}-${agent.key}`} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -4 }} transition={{ duration: 0.16 }} className="overflow-hidden rounded-xl border border-slate-200 bg-white">
          <div className="flex flex-col gap-3 border-b border-slate-100 p-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex min-w-0 items-center gap-3">
              <div className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${tone[agent.tone].icon}`}><AgentIcon size={20} /></div>
              <div className="min-w-0"><div className="flex flex-wrap items-center gap-2"><h2 className="text-base font-bold text-slate-900">{agent.name}</h2><Status value={agentStatus} /></div><p className="mt-0.5 text-sm text-slate-500">{agent.role} · Stage {agent.id}</p></div>
            </div>
            <div className="flex flex-wrap gap-2 text-xs">
              <span className="rounded-lg bg-slate-50 px-3 py-2 text-slate-600"><span className="text-slate-400">Duration </span><strong>{duration(execution?.duration_seconds ?? metric.execution_time_seconds)}</strong></span>
              <span className="rounded-lg bg-slate-50 px-3 py-2 text-slate-600"><span className="text-slate-400">Result </span><strong>{execution?.status || metric.status || "Not recorded"}</strong></span>
            </div>
          </div>

          <div className="p-4">
            <p className="mb-3 text-xs leading-relaxed text-slate-600">{agent.description}</p>
            <div className="grid gap-3 lg:grid-cols-2">
              <div className="min-w-0 rounded-lg border border-slate-200 p-3">
                <div className="mb-2 text-xs font-bold uppercase tracking-wide text-slate-500">Input received</div>
                <pre className="max-h-56 overflow-auto whitespace-pre-wrap break-words font-sans text-sm leading-relaxed text-slate-700">{displayValue(input)}</pre>
              </div>
              <div className="min-w-0 rounded-lg border border-violet-100 bg-violet-50/40 p-3">
                <div className="mb-2 text-xs font-bold uppercase tracking-wide text-violet-700">Output summary</div>
                <pre className="max-h-56 overflow-auto whitespace-pre-wrap break-words font-sans text-sm leading-relaxed text-slate-700">{displayValue(output)}</pre>
              </div>
            </div>

            {payload != null ? (
              <details className="mt-3 overflow-hidden rounded-lg border border-slate-200">
                <summary className="flex cursor-pointer items-center justify-between px-3 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50"><span className="flex items-center gap-2"><FileText size={14} className="text-violet-600" /> View full agent output</span><ChevronDown size={14} className="text-slate-400" /></summary>
                <pre className="max-h-[520px] overflow-auto border-t border-slate-200 bg-slate-950 p-3 text-xs leading-relaxed text-slate-100 whitespace-pre-wrap break-words">{displayValue(payload)}</pre>
              </details>
            ) : (
              <div className="mt-3 flex items-start gap-2 rounded-lg bg-amber-50 px-3 py-2.5 text-xs leading-relaxed text-amber-800"><Info size={13} className="mt-0.5 shrink-0" />This older saved run contains only execution metadata for this agent. Detailed agent output was not retained when the run was first saved.</div>
            )}
          </div>
        </motion.section>
      </AnimatePresence>}

      <p className="flex items-center justify-center gap-2 text-xs text-slate-400"><Activity size={12} /> Showing saved execution records from the ResearchForge database · Live streaming is not enabled</p>
    </div>
  );
}
