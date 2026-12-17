
import { useState } from "react";
import { NavLink, useLocation } from "react-router-dom";

import {
  LayoutDashboard,
  Search,
  Workflow,
  BookOpen,
  FileText,
  History,
  Settings,
  Sparkles,
  ChevronLeft,
  ChevronRight,
  CircleHelp,
  ArrowUpRight,
} from "lucide-react";

const menuItems = [
  {
    label: "Overview",
    path: "/",
    icon: LayoutDashboard,
  },
  {
    label: "New Research",
    path: "/new-research",
    icon: Search,
    badge: "AI",
  },
  {
    label: "Agent Workflow",
    path: "/workflow",
    icon: Workflow,
  },
  {
    label: "Source Explorer",
    path: "/sources",
    icon: BookOpen,
  },
  {
    label: "Research Reports",
    path: "/reports",
    icon: FileText,
  },
  {
    label: "Research History",
    path: "/history",
    icon: History,
  },
];

export default function Sidebar() {
  // Always start with the sidebar expanded.
  const [collapsed, setCollapsed] = useState(false);
  const location = useLocation();
  const hideSidebarToggle = location.pathname === "/new-research";

  return (
    <aside
      className={`
        ${collapsed ? "w-[90px]" : "w-[300px]"}
        bg-white
        border-r border-slate-100
        h-screen sticky top-0
        flex flex-col shrink-0
        overflow-y-auto scrollbar-hide
        transition-all duration-300 ease-in-out
      `}
    >

      
    {/* BRAND HEADER */}
    <div
    className={`
        h-[82px] min-h-[82px]
        border-b border-slate-100
        flex items-center
        ${collapsed ? (hideSidebarToggle ? "px-3 justify-center" : "px-3 justify-between gap-12") : "px-5 gap-2"}
    `}
    >
    {/* Logo and Brand */}
    <NavLink
        to="/"
        className={`flex items-center min-w-0 ${
        collapsed ? "justify-start" : "gap-3 flex-1"
        }`}
    >
        <div className={`
        ${collapsed ? "w-11 h-11" : "w-12 h-12"}
        rounded-xl
        bg-gradient-to-br from-violet-600 to-blue-500
        flex items-center justify-center
        shrink-0 shadow-lg shadow-violet-200
        `}>
        <Sparkles size={21} className="text-white" />
        </div>

        {!collapsed && (
        <div className="flex-1 min-w-0 overflow-hidden">
            <h1 className="text-[17px] font-extrabold tracking-tight text-slate-900 leading-tight whitespace-nowrap">
            ResearchForge
            </h1>

            <p className="text-[8px] font-bold tracking-[1.2px] text-violet-600 uppercase mt-1 whitespace-nowrap">
            Autonomous AI
            </p>
        </div>
        )}
    </NavLink>


    {/* Sidebar Toggle: hidden on New Research page */}
    {!hideSidebarToggle && <button
    type="button"
    onClick={() => setCollapsed(!collapsed)}
    title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
    className={`
        w-7 h-7 shrink-0
        flex items-center justify-center
        rounded-lg
        border border-slate-200
        bg-white
        text-slate-400
        hover:text-violet-600
        hover:bg-violet-50
        hover:border-violet-200
        transition-all duration-200
        shadow-sm
        ${collapsed ? "mt-2" : ""}
    `}
    >
    {collapsed ? (
        <ChevronRight size={16} />
    ) : (
        <ChevronLeft size={16} />
    )}
    </button>}

    </div>


      {/* NAVIGATION */}
      <div className="px-4 pt-7">

        {!collapsed && (
          <p className="text-[10px] font-bold tracking-[1.8px] text-slate-400 uppercase px-3 mb-4">
            Workspace
          </p>
        )}

        <nav className="space-y-1">
          {menuItems.map(({ label, path, icon: Icon, badge }) => (
            <NavLink
              key={path}
              to={path}
              end={path === "/"}
              title={collapsed ? label : undefined}
              className={({ isActive }) => `
                flex items-center gap-3
                ${collapsed ? "justify-center px-2" : "px-3"}
                py-3 rounded-xl
                text-[13px] font-medium
                transition-all duration-200
                ${
                  isActive
                    ? "bg-violet-50 text-violet-700 shadow-sm border border-violet-100"
                    : "text-slate-500 hover:bg-slate-50 hover:text-slate-800 border border-transparent"
                }
              `}
            >
              <Icon size={19} className="shrink-0" />

              {!collapsed && (
                <>
                  <span className="flex-1 whitespace-nowrap">
                    {label}
                  </span>

                  {badge && (
                    <span className="text-[9px] font-bold bg-violet-100 text-violet-600 px-2 py-1 rounded-md">
                      {badge}
                    </span>
                  )}
                </>
              )}
            </NavLink>
          ))}
        </nav>
      </div>

      {/* BOTTOM SECTION */}
      <div className="mt-6 p-4 space-y-3">

        {/* HELP CARD */}
        <div
          className={`
            rounded-2xl
            bg-gradient-to-br from-violet-50 to-blue-50
            border border-violet-100
            ${collapsed ? "p-2 flex justify-center" : "p-4"}
          `}
        >
          {collapsed ? (
            <button
              type="button"
              title="Need help?"
              className="w-9 h-9 bg-white rounded-xl flex items-center justify-center shadow-sm text-violet-600"
            >
              <CircleHelp size={19} />
            </button>
          ) : (
            <>
              <div className="w-9 h-9 bg-white rounded-xl flex items-center justify-center shadow-sm mb-3">
                <CircleHelp size={19} className="text-violet-600" />
              </div>

              <p className="text-sm font-semibold text-slate-800">
                Need help?
              </p>

              <p className="text-[11px] text-slate-500 mt-1 leading-relaxed">
                Explore your AI research workspace.
              </p>

              <button
                type="button"
                className="mt-3 flex items-center gap-1 text-xs font-semibold text-violet-700 hover:text-violet-900 transition"
              >
                View documentation
                <ArrowUpRight size={13} />
              </button>
            </>
          )}
        </div>

        {/* SETTINGS */}
        <button
          type="button"
          title={collapsed ? "Settings" : undefined}
          className={`
            w-full flex items-center gap-3
            ${collapsed ? "justify-center px-2" : "px-3"}
            py-3 rounded-xl
            text-sm text-slate-500
            hover:bg-slate-50 hover:text-violet-600
            transition
          `}
        >
          <Settings size={19} className="shrink-0" />

          {!collapsed && (
            <span>Settings</span>
          )}
        </button>

        {/* PROFILE */}
        <div
          className={`
            border-t border-slate-100 pt-4
            flex items-center gap-3
            ${collapsed ? "justify-center px-0" : "px-2"}
          `}
        >
          <div className="w-9 h-9 rounded-full bg-gradient-to-br from-violet-400 to-blue-400 flex items-center justify-center text-white text-sm font-bold shrink-0">
            A
          </div>

          {!collapsed && (
            <div className="min-w-0">
              <p className="text-xs font-semibold text-slate-800">
                Researcher
              </p>

              <p className="text-[10px] text-slate-400">
                Free workspace
              </p>
            </div>
          )}
        </div>
      </div>
    </aside>
  );
}
