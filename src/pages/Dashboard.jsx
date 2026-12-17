import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { useNavigate } from "react-router-dom";
import {
  Search, FileText, Globe, Zap, ArrowUpRight, ArrowRight,
  Sparkles, CheckCircle2, Clock3, Bot, Plus, RefreshCw, AlertCircle
} from "lucide-react";
import {
  AreaChart, Area, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer
} from "recharts";
import { checkBackendHealth } from "../services/api";

const STORAGE_KEY = "researchforge_reports";

function unwrapRuns(value) {
  if (!value) return [];
  if (Array.isArray(value)) return value.flatMap(unwrapRuns);
  if (typeof value !== "object") return [];
  if (value.result && typeof value.result === "object") return unwrapRuns(value.result);
  if (value.response && typeof value.response === "object") return unwrapRuns(value.response);
  if (value.data && typeof value.data === "object" && !value.topic && !value.report) return unwrapRuns(value.data);
  if (value.topic || value.report || value.research_plan || value.workflow) return [value];
  return [];
}

function readSavedRuns() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    return raw ? unwrapRuns(JSON.parse(raw)) : [];
  } catch (error) {
    console.error("Could not read saved ResearchForge runs:", error);
    return [];
  }
}

function getRunDate(run) {
  // NewResearch originally stored createdAt (camelCase); also support
  // snake_case and timestamp fields from older/newer saved record formats.
  const raw =
    run.createdAt ||
    run.created_at ||
    run.timestamp ||
    run.completedAt ||
    run.completed_at ||
    run.date ||
    run.result?.createdAt ||
    run.result?.created_at ||
    run.result?.timestamp;

  if (!raw) return null;
  const date = new Date(raw);
  return Number.isNaN(date.getTime()) ? null : date;
}

function getSources(run) {
  if (Array.isArray(run.sources)) return run.sources.length;
  if (Array.isArray(run.researcher?.sources)) return run.researcher.sources.length;
  if (Array.isArray(run.findings?.sources)) return run.findings.sources.length;
  return Number(run.source_count || run.sources_count || run.researcher?.source_count || 0);
}

function getTitle(run) {
  return run.topic || run.title || run.research_plan?.topic || "Untitled research";
}

function getAgentState(run, name) {
  const metric = run.agent_metrics?.[name];
  if (metric?.status) return metric.status.toLowerCase();
  const workflow = run.workflow || {};
  const completed = Number(workflow.completed_agents || 0);
  const names = ["planner", "researcher", "verifier", "writer", "critic"];
  const index = names.indexOf(name);
  if (workflow.status === "completed" || completed >= 5) return "completed";
  if (index >= 0 && index < completed) return "completed";
  return "not recorded";
}

const agentDefinitions = [
  { key: "planner", name: "Planner Agent", task: "Creates the research plan", icon: "🧠" },
  { key: "researcher", name: "Researcher Agent", task: "Collects information and sources", icon: "🔎" },
  { key: "verifier", name: "Verifier Agent", task: "Checks evidence traceability", icon: "✓" },
  { key: "writer", name: "Writer Agent", task: "Assembles the research report", icon: "✍️" },
  { key: "critic", name: "Critic Agent", task: "Reviews report quality", icon: "⚡" },
];

const colors = {
  violet: "bg-violet-50 text-violet-600",
  blue: "bg-blue-50 text-blue-600",
  cyan: "bg-cyan-50 text-cyan-600",
  amber: "bg-amber-50 text-amber-600",
};

function formatDate(date) {
  if (!date) return "Date unavailable";
  return date.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

export default function Dashboard() {
  const navigate = useNavigate();
  const [backendStatus, setBackendStatus] = useState("checking");
  const [runs, setRuns] = useState(() => readSavedRuns());

  useEffect(() => {
    let mounted = true;
    const verifyBackend = async () => {
      try {
        await checkBackendHealth();
        if (mounted) setBackendStatus("connected");
      } catch {
        if (mounted) setBackendStatus("disconnected");
      }
    };
    verifyBackend();
    return () => { mounted = false; };
  }, []);

  useEffect(() => {
    const refresh = () => setRuns(readSavedRuns());
    window.addEventListener("storage", refresh);
    window.addEventListener("researchforge:report-saved", refresh);
    window.addEventListener("focus", refresh);
    return () => {
      window.removeEventListener("storage", refresh);
      window.removeEventListener("researchforge:report-saved", refresh);
      window.removeEventListener("focus", refresh);
    };
  }, []);

  const totalSources = runs.reduce((sum, run) => sum + getSources(run), 0);
  const completedRuns = runs.filter((run) =>
    run.status === "completed" ||
    run.workflow?.status === "completed" ||
    Number(run.workflow?.completed_agents || 0) >= 5
  ).length;
  const totalAgentTasks = runs.reduce((sum, run) =>
    sum + Number(run.workflow?.completed_agents || 0), 0);

  const latestRun = runs[0] || null;
  const latestAgents = agentDefinitions.map((agent) => ({
    ...agent,
    status: latestRun ? getAgentState(latestRun, agent.key) : "no run saved",
  }));

  // Static illustrative values for the dashboard chart's visual design.
  // These are deliberately not presented as live research analytics.
  const chartData = [
    { day: "Wed", research: 1, reports: 0 },
    { day: "Thu", research: 2, reports: 1 },
    { day: "Fri", research: 1, reports: 1 },
    { day: "Sat", research: 3, reports: 2 },
    { day: "Sun", research: 2, reports: 1 },
    { day: "Mon", research: 4, reports: 3 },
    { day: "Tue", research: 5, reports: 4 },
  ];

  const statusStyles = {
    connected: "bg-emerald-50 text-emerald-700 border-emerald-100",
    disconnected: "bg-rose-50 text-rose-600 border-rose-100",
    checking: "bg-amber-50 text-amber-700 border-amber-100",
  };
  const statusLabels = {
    connected: "Backend Connected",
    disconnected: "Backend Offline",
    checking: "Checking Backend...",
  };

  const stats = [
    { title: "Saved Research", value: runs.length, icon: Search, color: "violet" },
    { title: "Completed Reports", value: completedRuns, icon: FileText, color: "blue" },
    { title: "Sources Collected", value: totalSources, icon: Globe, color: "cyan" },
    { title: "Agent Tasks Completed", value: totalAgentTasks, icon: Zap, color: "amber" },
  ];

  return (
    <div className="mx-auto w-full max-w-[1500px] space-y-8">
      <motion.section
        initial={{ opacity: 0, y: 15 }}
        animate={{ opacity: 1, y: 0 }}
        className="relative overflow-hidden rounded-[26px] border border-violet-100 bg-gradient-to-r from-[#f0ebff] via-[#f5f2ff] to-[#eaf3ff] p-7 md:p-9"
      >
        <div className="absolute -right-10 -top-24 h-72 w-72 rounded-full bg-violet-200/40 blur-3xl" />
        <div className="relative z-10 max-w-2xl">
          <div className="mb-5 inline-flex items-center gap-2 rounded-full border border-violet-100 bg-white/80 px-3 py-1.5 text-[11px] font-semibold text-violet-700">
            <Sparkles size={13} /> AI-powered research intelligence
          </div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-800 md:text-[32px]">
            Welcome to your research workspace.
          </h1>
          <p className="mt-3 max-w-xl text-sm leading-relaxed text-slate-500">
            Run multi-agent research, review collected evidence and explore your saved reports.
          </p>
          <div className="mt-7 flex flex-wrap gap-3">
            <button type="button" onClick={() => navigate("/new-research")} className="flex items-center gap-2 rounded-xl bg-violet-600 px-5 py-3 text-xs font-semibold text-white shadow-lg shadow-violet-200 transition hover:bg-violet-700">
              <Plus size={16} /> Start New Research
            </button>
            <button type="button" onClick={() => navigate("/reports")} className="flex items-center gap-2 rounded-xl border border-white bg-white px-5 py-3 text-xs font-semibold text-slate-700 transition hover:bg-slate-50">
              View Reports <ArrowRight size={15} />
            </button>
          </div>
        </div>
        <div className="absolute right-12 top-1/2 hidden h-44 w-44 -translate-y-1/2 items-center justify-center rounded-full border border-white/80 bg-white/50 lg:flex">
          <div className="flex h-32 w-32 items-center justify-center rounded-full bg-gradient-to-br from-violet-500 to-blue-500 shadow-xl shadow-violet-200">
            <Bot size={65} className="text-white" />
          </div>
        </div>
      </motion.section>

      <section className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-100 bg-white px-5 py-4">
        <div>
          <h2 className="text-sm font-bold text-slate-800">System Status</h2>
          <p className="mt-1 text-xs text-slate-400">FastAPI backend connection</p>
        </div>
        <div className="flex items-center gap-3">
          <span className={`inline-flex items-center gap-2 rounded-full border px-3 py-2 text-[11px] font-semibold ${statusStyles[backendStatus]}`}>
            <span className={`h-2 w-2 rounded-full ${backendStatus === "connected" ? "bg-emerald-500" : backendStatus === "disconnected" ? "bg-rose-500" : "animate-pulse bg-amber-500"}`} />
            {statusLabels[backendStatus]}
          </span>
          <button type="button" onClick={async () => {
            setBackendStatus("checking");
            try { await checkBackendHealth(); setBackendStatus("connected"); }
            catch { setBackendStatus("disconnected"); }
          }} className="rounded-lg border border-slate-100 p-2 text-slate-500 transition hover:bg-slate-50" title="Refresh connection">
            <RefreshCw size={15} />
          </button>
        </div>
      </section>

      <section>
        <div className="mb-4">
          <h2 className="text-base font-bold text-slate-800">Workspace overview</h2>
          <p className="mt-1 text-xs text-slate-400">Calculated from research sessions saved in this browser</p>
        </div>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {stats.map((item, index) => {
            const Icon = item.icon;
            return (
              <motion.div key={item.title} initial={{ opacity: 0, y: 15 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: index * 0.06 }} className="rounded-2xl border border-slate-100 bg-white p-5 transition-all hover:shadow-lg hover:shadow-slate-100">
                <div className={`flex h-11 w-11 items-center justify-center rounded-xl ${colors[item.color]}`}><Icon size={21} /></div>
                <p className="mt-5 text-[12px] text-slate-400">{item.title}</p>
                <h3 className="mt-1 text-[28px] font-bold tracking-tight text-slate-800">{item.value.toLocaleString()}</h3>
              </motion.div>
            );
          })}
        </div>
      </section>

      <section className="grid grid-cols-1 gap-5 xl:grid-cols-5">
        <div className="rounded-2xl border border-slate-100 bg-white p-5 md:p-6 xl:col-span-3">
          <div className="mb-6">
            <h2 className="text-sm font-bold text-slate-800">Research activity</h2>
            <p className="mt-1 text-xs text-slate-400">Illustrative weekly activity · visual preview, not live data</p>
          </div>
          <div className="h-[260px] w-full min-w-0">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={chartData} margin={{ top: 8, right: 12, left: -18, bottom: 0 }}>
                <defs>
                  <linearGradient id="researchGradient" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="#8b5cf6" stopOpacity={0.2} />
                    <stop offset="95%" stopColor="#8b5cf6" stopOpacity={0} />
                  </linearGradient>
                  <linearGradient id="reportGradient" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="#60a5fa" stopOpacity={0.2} />
                    <stop offset="95%" stopColor="#60a5fa" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid stroke="#f1f5f9" vertical={false} />
                <XAxis dataKey="day" axisLine={false} tickLine={false} tick={{ fontSize: 11, fill: "#94a3b8" }} dy={10} />
                <YAxis allowDecimals={false} domain={[0, "auto"]} axisLine={false} tickLine={false} tick={{ fontSize: 11, fill: "#94a3b8" }} />
                <Tooltip contentStyle={{ borderRadius: 12, border: "1px solid #f1f5f9", fontSize: 12 }} />
                <Area type="monotone" dataKey="research" name="Research sessions" stroke="#8b5cf6" strokeWidth={2.5} fill="url(#researchGradient)" />
                <Area type="monotone" dataKey="reports" name="Completed reports" stroke="#60a5fa" strokeWidth={2.5} fill="url(#reportGradient)" />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="rounded-2xl border border-slate-100 bg-white p-5 md:p-6 xl:col-span-2">
          <div className="mb-5 flex items-center justify-between">
            <div>
              <h2 className="text-sm font-bold text-slate-800">AI Agent Team</h2>
              <p className="mt-1 text-xs text-slate-400">Latest saved workflow execution</p>
            </div>
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-violet-50 text-violet-600"><Bot size={19} /></div>
          </div>
          <div className="space-y-4">
            {latestAgents.map((agent) => (
              <div key={agent.key} className="flex items-center gap-3">
                <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-slate-50 text-base">{agent.icon}</div>
                <div className="min-w-0 flex-1">
                  <p className="text-xs font-semibold text-slate-700">{agent.name}</p>
                  <p className="mt-1 truncate text-[10px] text-slate-400">{agent.task}</p>
                </div>
                <span className={`rounded-full px-2 py-1 text-[9px] font-semibold ${agent.status === "completed" ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-500"}`}>
                  {agent.status}
                </span>
              </div>
            ))}
          </div>
          <div className="mt-5 flex items-center justify-between border-t border-slate-100 pt-4">
            <span className="text-[10px] text-slate-400">{latestRun ? getTitle(latestRun) : "No workflow saved yet"}</span>
            <button type="button" onClick={() => navigate("/workflow")} className="flex items-center gap-1 text-[11px] font-semibold text-violet-600">
              View workflow <ArrowRight size={13} />
            </button>
          </div>
        </div>
      </section>

      <section className="rounded-2xl border border-slate-100 bg-white p-5 md:p-6">
        <div className="mb-5 flex items-center justify-between">
          <div>
            <h2 className="text-sm font-bold text-slate-800">Recent research</h2>
            <p className="mt-1 text-xs text-slate-400">Your latest saved research sessions</p>
          </div>
          <button type="button" onClick={() => navigate("/history")} className="flex items-center gap-1 text-xs font-semibold text-violet-600">
            View all <ArrowRight size={14} />
          </button>
        </div>
        {runs.length ? (
          <div className="space-y-2">
            {runs.slice(0, 5).map((run, index) => {
              const isComplete = run.status === "completed" || run.workflow?.status === "completed" || Number(run.workflow?.completed_agents || 0) >= 5;
              return (
                <div key={`${getTitle(run)}-${index}`} className="flex flex-col gap-3 rounded-xl p-3 transition hover:bg-slate-50 sm:flex-row sm:items-center">
                  <div className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${index % 2 ? colors.blue : colors.violet}`}><FileText size={19} /></div>
                  <div className="min-w-0 flex-1">
                    <h3 className="truncate text-xs font-semibold text-slate-700">{getTitle(run)}</h3>
                    <p className="mt-1 text-[10px] text-slate-400">{formatDate(getRunDate(run))}</p>
                  </div>
                  <div className="flex items-center gap-5 sm:justify-end">
                    <span className="text-[10px] text-slate-400">{getSources(run)} sources</span>
                    <span className={`rounded-full px-2.5 py-1.5 text-[10px] font-semibold ${isComplete ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-500"}`}>
                      {isComplete ? <><CheckCircle2 size={11} className="mr-1 inline" />Completed</> : <><Clock3 size={11} className="mr-1 inline" />Saved</>}
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <div className="py-12 text-center">
            <FileText size={28} className="mx-auto text-slate-300" />
            <p className="mt-3 text-sm font-semibold text-slate-600">No research sessions saved</p>
            <p className="mt-1 text-xs text-slate-400">Your real research runs will appear here after they are saved.</p>
            <button type="button" onClick={() => navigate("/new-research")} className="mt-4 rounded-xl bg-violet-600 px-4 py-2.5 text-xs font-semibold text-white hover:bg-violet-700">
              Start research
            </button>
          </div>
        )}
      </section>

      <p className="pb-2 text-center text-[10px] text-slate-400">ResearchForge AI · Autonomous Research Intelligence Platform</p>
    </div>
  );
}
