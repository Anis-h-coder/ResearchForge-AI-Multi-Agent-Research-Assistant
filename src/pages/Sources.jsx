
import { useEffect, useMemo, useState } from "react";
import {
  Search,
  ExternalLink,
  Copy,
  Download,
  BookOpen,
  FileText,
  GraduationCap,
  ShieldCheck,
} from "lucide-react";

const STORAGE_KEY = "researchforge_reports";

function readReports() {
  try {
    const value = JSON.parse(localStorage.getItem(STORAGE_KEY) || "[]");
    return Array.isArray(value) ? value : [];
  } catch {
    return [];
  }
}

const clean = (value) =>
  String(value || "")
    .replace(/<[^>]+>|!\[[^\]]*\]\([^)]*\)/g, " ")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/[#*`_|]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();

function getPaperType(source) {
  const type = [
    source.publication_type,
    source.type,
    source.source_type,
    source.publication,
    source.journal,
    source.venue,
  ].join(" ").toLowerCase();

  if (
    /conference|proceedings|symposium|workshop|icml|neurips|iclr|acl|cvpr|iccv|eccv|aaai|ijcai|acm international|ieee international/i.test(type)
  ) {
    return "Conference Paper";
  }

  if (
    source.pmid ||
    source.pmcid ||
    (source.doi && (
      source.publication ||
      source.journal ||
      source.venue
    ))
  ) {
    return "Journal Paper";
  }

  return null;
}

// Strict academic-source validation.
// A website URL or domain alone is never sufficient.
function isAcademicPaper(source) {
  const title = clean(source.title);
  const paperType = getPaperType(source);

  if (!title || title.length < 12 || !paperType) return false;

  const hasIdentifier = Boolean(
    source.doi || source.pmid || source.pmcid
  );

  const hasVenue = Boolean(
    source.publication ||
    source.journal ||
    source.venue
  );

  const hasAcademicType = Boolean(
    source.publication_type ||
    source.type ||
    source.source_type
  );

  return hasIdentifier && hasVenue && (
    paperType === "Journal Paper" ||
    paperType === "Conference Paper"
  );
}

function citedFindings(report, id) {
  const text = [
    report.report,
    report.report?.report,
    report.result?.report?.report,
  ].find((v) => typeof v === "string") || "";

  const section =
    text.split(/^## Key Findings\s*$/m)[1]?.split(/^## /m)[0] || "";

  return section
    .split("\n")
    .filter((line) => id && line.includes(`[${id}]`))
    .map((line) =>
      clean(line.replace(/^\s*\d+[.)]\s*/, "").replace(/\[S\d+\]/g, ""))
    );
}

function collectSources(reports) {
  const byKey = new Map();

  reports.forEach((report) => {
    const list = report.sources || report.result?.sources || [];

    list.forEach((s) => {
      // Reject non-academic web sources.
      if (!isAcademicPaper(s)) return;

      const url = s.url || "";
      const doi = String(s.doi || "").replace(/^https?:\/\/doi\.org\//i, "");
      const key = doi || s.pmid || s.pmcid || url;

      if (!key) return;

      let item = byKey.get(key);

      if (!item) {
        item = {
          key,
          url,
          doi,
          pmid: s.pmid || "",
          pmcid: s.pmcid || "",
          title: clean(s.title),
          authors: clean(s.authors),
          journal: clean(
            s.journal || s.publication || s.venue
          ),
          publisher: clean(s.publisher),
          year: String(s.year || "").match(/(19|20)\d{2}/)?.[0] || "",
          type: getPaperType(s),
          abstract: clean(s.abstract || s.snippet || s.content),
          topics: new Set(),
          tasks: new Set(),
          findings: new Set(),
          sourceQuality: clean(s.source_quality),
        };

        byKey.set(key, item);
      }

      item.topics.add(report.topic || report.title || "Untitled research");

      (s.tasks?.length ? s.tasks : [s.task])
        .filter(Boolean)
        .forEach((t) => item.tasks.add(clean(t)));

      citedFindings(report, s.id).forEach((f) =>
        item.findings.add(f)
      );

      if (!item.abstract) {
        item.abstract = clean(s.abstract || s.snippet || s.content);
      }
    });
  });

  return [...byKey.values()];
}

const citation = (s) =>
  [
    s.authors,
    s.year && `(${s.year})`,
    s.title,
    s.journal,
    s.doi && `https://doi.org/${s.doi}`,
  ]
    .filter(Boolean)
    .join(". ");

function exportCsv(rows) {
  const head = [
    "title",
    "authors",
    "year",
    "type",
    "journal",
    "publisher",
    "doi",
    "url",
    "abstract",
  ];

  const cell = (v) => {
    const value = String(v ?? "");
    const safe = /^[=+\-@]/.test(value) ? "'" + value : value;
    return `"${safe.replace(/"/g, '""')}"`;
  };

  const csv = [
    head,
    ...rows.map((r) => head.map((h) => r[h])),
  ]
    .map((r) => r.map(cell).join(","))
    .join("\n");

  const link = document.createElement("a");
  link.href = URL.createObjectURL(
    new Blob(["\ufeff" + csv], { type: "text/csv" })
  );
  link.download = "researchforge-academic-papers.csv";
  link.click();
  URL.revokeObjectURL(link.href);
}

function Block({ title, children }) {
  return (
    <div className="mt-5">
      <h4 className="mb-2 text-sm font-bold text-slate-800">
        {title}
      </h4>
      <div className="text-sm leading-7 text-slate-600">
        {children}
      </div>
    </div>
  );
}

const button =
  "inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-sm font-semibold text-slate-600 hover:bg-violet-50 disabled:opacity-40";

const field =
  "rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm text-slate-600";

export default function Sources() {
  const [reports, setReports] = useState(readReports);
  const [search, setSearch] = useState("");
  const [topic, setTopic] = useState("");
  const [type, setType] = useState("all");
  const [sort, setSort] = useState("recent");
  const [selected, setSelected] = useState("");
  const [copied, setCopied] = useState("");

  useEffect(() => {
    const refresh = () => setReports(readReports());

    window.addEventListener("storage", refresh);
    window.addEventListener("researchforge:report-saved", refresh);

    return () => {
      window.removeEventListener("storage", refresh);
      window.removeEventListener("researchforge:report-saved", refresh);
    };
  }, []);

  const sources = useMemo(
    () => collectSources(reports),
    [reports]
  );

  const topics = [
    ...new Set(sources.flatMap((s) => [...s.topics])),
  ];

  const visible = useMemo(() => {
    const result = sources.filter((s) => {
      const matchesTopic = !topic || s.topics.has(topic);
      const matchesType = type === "all" || s.type === type;

      const text = [
        s.title,
        s.authors,
        s.journal,
        s.publisher,
        s.doi,
        s.abstract,
      ]
        .join(" ")
        .toLowerCase();

      return (
        matchesTopic &&
        matchesType &&
        text.includes(search.trim().toLowerCase())
      );
    });

    if (sort === "year") {
      result.sort((a, b) => (b.year || 0) - (a.year || 0));
    } else if (sort === "title") {
      result.sort((a, b) => a.title.localeCompare(b.title));
    }

    return result;
  }, [sources, topic, type, search, sort]);

  const current =
    visible.find((s) => s.key === selected) || visible[0];

  const journalCount = sources.filter(
    (s) => s.type === "Journal Paper"
  ).length;

  const conferenceCount = sources.filter(
    (s) => s.type === "Conference Paper"
  ).length;

  const copy = async (source) => {
    try {
      await navigator.clipboard.writeText(citation(source));
      setCopied(source.key);
    } catch {
      window.prompt("Copy this citation:", citation(source));
    }
  };

  return (
    <div className="w-full min-w-0 space-y-6">

      {/* Header */}
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="mb-2 flex items-center gap-2 text-sm font-semibold text-violet-700">
            <GraduationCap size={17} />
            Academic Research Library
          </div>

          <h1 className="text-3xl font-bold tracking-tight text-slate-900">
            Research Papers
          </h1>

          <p className="mt-1 text-sm text-slate-500">
            Verified academic metadata from your research reports.
          </p>
        </div>

        <button
          className={button}
          onClick={() => exportCsv(visible)}
          disabled={!visible.length}
        >
          <Download size={15} />
          Export Papers
        </button>
      </div>

      {/* Statistics */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">

        <div className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="flex items-center gap-2 text-sm text-slate-500">
            <BookOpen size={17} />
            Total Academic Papers
          </div>
          <div className="mt-2 text-2xl font-bold text-slate-900">
            {sources.length}
          </div>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="flex items-center gap-2 text-sm text-slate-500">
            <FileText size={17} />
            Journal Papers
          </div>
          <div className="mt-2 text-2xl font-bold text-slate-900">
            {journalCount}
          </div>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="flex items-center gap-2 text-sm text-slate-500">
            <GraduationCap size={17} />
            Conference Papers
          </div>
          <div className="mt-2 text-2xl font-bold text-slate-900">
            {conferenceCount}
          </div>
        </div>
      </div>

      {/* Academic verification notice */}
      <div className="flex items-start gap-3 rounded-2xl border border-violet-100 bg-violet-50 p-4">
        <ShieldCheck className="mt-0.5 shrink-0 text-violet-700" size={20} />
        <div>
          <p className="text-sm font-semibold text-slate-800">
            Academic source filtering enabled
          </p>
          <p className="mt-1 text-xs leading-6 text-slate-600">
            Only sources with academic publication metadata and
            identifiers are displayed. Ordinary websites and blogs
            are excluded. Metadata validation does not independently
            certify peer review.
          </p>
        </div>
      </div>

      {/* Search and filters */}
      <div className="flex flex-wrap gap-2">

        <label className={`${field} flex min-w-[220px] flex-1 items-center gap-2`}>
          <Search size={16} />

          <input
            className="w-full outline-none"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search paper, author, DOI, journal..."
          />
        </label>

        <select
          aria-label="Research topic"
          className={field}
          value={topic}
          onChange={(e) => setTopic(e.target.value)}
        >
          <option value="">All Research Topics</option>
          {topics.map((t) => (
            <option key={t} value={t}>{t}</option>
          ))}
        </select>

        <select
          aria-label="Paper type"
          className={field}
          value={type}
          onChange={(e) => setType(e.target.value)}
        >
          <option value="all">All Paper Types</option>
          <option value="Journal Paper">Journal Papers</option>
          <option value="Conference Paper">Conference Papers</option>
        </select>

        <select
          aria-label="Sort papers"
          className={field}
          value={sort}
          onChange={(e) => setSort(e.target.value)}
        >
          <option value="recent">Latest Added</option>
          <option value="year">Newest Publication</option>
          <option value="title">Title A-Z</option>
        </select>
      </div>

      {/* Results */}
      <div className="text-sm text-slate-500">
        Showing <strong className="text-slate-800">{visible.length}</strong>
        {" "}of {sources.length} academic papers
      </div>

      {!current ? (
        <div className="rounded-2xl border border-slate-200 bg-white p-12 text-center">
          <BookOpen className="mx-auto mb-3 text-slate-300" size={34} />

          <h3 className="font-semibold text-slate-800">
            No academic papers found
          </h3>

          <p className="mt-2 text-sm text-slate-500">
            {sources.length
              ? "Try changing your search or filters."
              : "Run a research workflow to collect journal and conference papers."}
          </p>
        </div>
      ) : (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">

          {/* Paper list */}
          <ul className="max-h-[680px] divide-y divide-slate-100 overflow-y-auto rounded-2xl border border-slate-200 bg-white">

            {visible.map((s) => (
              <li key={s.key}>
                <button
                  onClick={() => setSelected(s.key)}
                  className={`w-full p-4 text-left ${
                    s.key === current.key
                      ? "bg-violet-50"
                      : "hover:bg-slate-50"
                  }`}
                >
                  <span className="block break-words font-semibold leading-6 text-slate-800">
                    {s.title}
                  </span>

                  <span className="mt-2 block text-xs text-slate-500">
                    {s.authors || "Author metadata unavailable"}
                  </span>

                  <span className="mt-2 block text-xs text-slate-500">
                    {s.journal}
                    {s.year && ` • ${s.year}`}
                  </span>

                  <span className="mt-3 inline-flex rounded-lg bg-violet-100 px-2.5 py-1 text-xs font-semibold text-violet-700">
                    {s.type}
                  </span>
                </button>
              </li>
            ))}
          </ul>

          {/* Paper details */}
          <article className="max-h-[680px] min-w-0 overflow-y-auto break-words rounded-2xl border border-slate-200 bg-white p-6">

            <span className="inline-flex rounded-lg bg-violet-100 px-2.5 py-1 text-xs font-semibold text-violet-700">
              {current.type}
            </span>

            <h2 className="mt-3 text-xl font-bold leading-7 text-slate-900">
              {current.title}
            </h2>

            <p className="mt-3 text-sm text-slate-500">
              {current.authors || "Authors unavailable"}
            </p>

            <div className="mt-2 text-sm text-slate-500">
              {current.journal}
              {current.year && ` • ${current.year}`}
            </div>

            <div className="mt-4 flex flex-wrap gap-2">

              {current.doi && (
                <a
                  className={button}
                  href={`https://doi.org/${current.doi}`}
                  target="_blank"
                  rel="noreferrer"
                >
                  <ExternalLink size={15} />
                  Open DOI
                </a>
              )}

              {current.pmcid && (
                <a
                  className={button}
                  href={`https://europepmc.org/articles/${current.pmcid}`}
                  target="_blank"
                  rel="noreferrer"
                >
                  <BookOpen size={15} />
                  Free Full Text
                </a>
              )}

              {!current.doi && current.url?.startsWith("http") && (
                <a
                  className={button}
                  href={current.url}
                  target="_blank"
                  rel="noreferrer"
                >
                  <ExternalLink size={15} />
                  Open Paper
                </a>
              )}

              <button
                className={button}
                onClick={() => copy(current)}
              >
                <Copy size={15} />
                {copied === current.key ? "Copied" : "Copy Citation"}
              </button>
            </div>

            {current.abstract && (
              <Block title="Abstract / Research Excerpt">
                {current.abstract}
              </Block>
            )}

            {current.findings.size > 0 && (
              <Block title="Used in Key Findings">
                <ul className="list-disc space-y-1 pl-5">
                  {[...current.findings].map((f) => (
                    <li key={f}>{f}</li>
                  ))}
                </ul>
              </Block>
            )}

            {current.tasks.size > 0 && (
              <Block title="Related Research Questions">
                <ul className="list-disc space-y-1 pl-5">
                  {[...current.tasks].map((t) => (
                    <li key={t}>{t}</li>
                  ))}
                </ul>
              </Block>
            )}

            <Block title="Publication Details">
              <p><strong>Paper Type:</strong> {current.type}</p>
              <p><strong>Journal / Conference:</strong> {current.journal || "Unavailable"}</p>
              <p><strong>Publisher:</strong> {current.publisher || "Unavailable"}</p>
              <p><strong>Publication Year:</strong> {current.year || "Unavailable"}</p>
            </Block>

            <Block title="Research Topics">
              {[...current.topics].join("; ")}
            </Block>

          </article>
        </div>
      )}
    </div>
  );
}
