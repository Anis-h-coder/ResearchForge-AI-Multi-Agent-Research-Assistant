
import { Bell, Search, Command } from "lucide-react";
import { useLocation } from "react-router-dom";

export default function Topbar() {
  const location = useLocation();

  const pageNames = {
    "/": "Overview",
    "/new-research": "New Research",
    "/workflow": "Agent Workflow",
    "/sources": "Source Explorer",
    "/reports": "Research Reports",
    "/history": "Research History",
  };

  const currentPage = pageNames[location.pathname] || "Overview";

  return (
    <header className="h-[82px] bg-white/90 backdrop-blur-md border-b border-slate-100 flex items-center justify-between px-5 md:px-9 sticky top-0 z-20">

      {/* Dynamic Breadcrumb */}
      <div className="flex items-center gap-2 text-xs text-slate-400">
        <span>Workspace</span>
        <span>/</span>
        <span className="font-semibold text-slate-700">
          {currentPage}
        </span>
      </div>

      {/* Right Actions */}
      <div className="flex items-center gap-3">

        {/* Search */}
        <div className="hidden md:flex items-center gap-2 bg-slate-50 border border-slate-100 rounded-xl px-3 py-2.5 w-56">
          <Search size={15} className="text-slate-400" />
          <span className="text-xs text-slate-400 flex-1">
            Quick search...
          </span>
          <Command size={12} className="text-slate-400" />
          <span className="text-[10px] text-slate-400">K</span>
        </div>

        {/* Notifications */}
        <button className="relative w-10 h-10 rounded-xl border border-slate-100 flex items-center justify-center text-slate-500 hover:bg-violet-50 hover:text-violet-600 transition">
          <Bell size={18} />
          <span className="absolute top-2 right-2 w-2 h-2 bg-violet-500 rounded-full border-2 border-white" />
        </button>

        {/* Profile */}
        <div className="w-10 h-10 rounded-xl bg-violet-50 flex items-center justify-center text-violet-700 font-bold text-sm">
          A
        </div>

      </div>
    </header>
  );
}
