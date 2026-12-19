# **ResearchForge AI — Autonomous Multi-Agent Research Intelligence Platform**

ResearchForge AI is a full-stack research assistant that coordinates five specialized agents to turn a research topic into a structured, evidence-grounded report. It is designed to prioritize scholarly publications, organize research objectives, assess supporting evidence, and review the quality and coverage of the final report.

**Live application:** [https://researchforge-ai-five.vercel.app/](https://researchforge-ai-five.vercel.app/?utm_source=chatgpt.com)\
**API documentation:** [https://researchforge-ai-backend.onrender.com/docs](https://researchforge-ai-backend.onrender.com/docs?utm_source=chatgpt.com)

## **Overview**

A user submits a topic and chooses the research depth, subject domains, source limit, and report preferences. The backend then runs the research pipeline and stores the completed run in a SQLite research history.

### **Five-agent workflow**

| Agent                | Responsibility                                                                                                                         |
| -------------------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| **Planner Agent**    | Converts the topic into a structured research plan, questions, and tasks.                                                              |
| **Researcher Agent** | Finds relevant academic publications, retrieves available abstracts/full text, extracts evidence, and maps findings to research tasks. |
| **Verifier Agent**   | Checks claims against retrieved evidence and validates source/citation metadata.                                                       |
| **Writer Agent**     | Builds an organized report from the findings, verification results, and references.                                                    |
| **Critic Agent**     | Reviews report structure, citation support, objective coverage, evidence quality, and overall report quality.                          |

```
Research Topic
      │
      ▼
 Planner Agent
      │
      ▼
 Researcher Agent
      │
      ▼
 Verifier Agent
      │
      ▼
  Writer Agent
      │
      ▼
  Critic Agent
      │
      ▼
 Final Research Report
```

The backend currently coordinates these agents in a sequential workflow.

## **Key Features**

- **Multi-agent research pipeline** with five specialized agents.
- **Research planning** with topic-specific questions and tasks.
- **Scholarly publication discovery** through Crossref and OpenAlex.
- **Biomedical literature discovery** through Europe PMC when relevant.
- **Academic source checks** using publication type, DOI, venue, and available metadata.
- **Evidence extraction and task coverage analysis** to connect findings to research objectives.
- **Claim and citation verification** against retrieved source material.
- **Structured report generation** with references and critical evaluation.
- **Configurable research depth:** Quick, Standard, and Deep.
- **Configurable source limit:** 5, 10, 15, or 30 records from the research request.
- **Research history** stored in SQLite, with endpoints to list, inspect, and delete previous runs.
- **Research library and source explorer** for reviewing academic sources.
- **PDF export** from the report interface.
- **LLM provider routing:** Gemini as the primary hosted provider with Groq fallback; local Ollama is available for development when hosted API keys are not configured.

> Source indexing and metadata checks do not guarantee that every publication is peer-reviewed. Always inspect the original publication before citing it in formal academic work.

## **Research Sources**

| Source         | Usage                                                                                                     |
| -------------- | --------------------------------------------------------------------------------------------------------- |
| **Crossref**   | Searches publication metadata, including journal articles and conference proceedings.                     |
| **OpenAlex**   | Searches scholarly works and provides publication, venue, DOI, and abstract metadata where available.     |
| **Europe PMC** | Supplements biomedical and life-science literature discovery and provides open full text where available. |
| **Tavily**     | Supports web search for applicable non-academic/contextual research queries.                              |

ResearchForge prioritizes scholarly records for its academic-paper workflow. Crossref and OpenAlex records are checked using available metadata and DOI/venue corroboration. Europe PMC is used as an additional biomedical literature source. Availability of abstracts and full text depends on the publisher and source.

## **Technology Stack**

### **Frontend**

- React 19
- Vite
- Tailwind CSS 4
- React Router
- Framer Motion
- Recharts
- Lucide React
- React Markdown

### **Backend**

- Python
- FastAPI
- Pydantic
- Uvicorn
- SQLite
- HTTPX
- BeautifulSoup

### **AI and LLM Providers**

- **Google Gemini API** (`google-genai`) — primary hosted LLM provider.
- **Groq API** (`groq`) — automatic fallback when a Gemini request fails, such as on quota, rate-limit, or transient service errors.
- **Ollama** — local-development fallback when neither hosted API key is configured.
- Configurable Gemini and Groq model IDs through environment variables.

### **Gemini + Groq API Integration**

ResearchForge AI includes a provider adapter at `backend/llm_client.py`. It preserves the existing `ollama.chat(...)`-style interface, allowing the agent code to use the new providers without rewriting the agents' core prompting and validation logic.

The integration is applied to the **Planner, Verifier, and Critic agents**.

**How the integration works:**

1. The Planner sends its research-plan generation request to Gemini first.
2. The Verifier uses the same provider routing for claim and evidence verification requests, including JSON responses.
3. The Critic uses the provider routing for its final quality-review request, including structured JSON output.
4. If Gemini fails and a Groq key is configured, the adapter retries the request through Groq.
5. If neither hosted key is configured, the adapter attempts local Ollama for development.

The Researcher Agent's scholarly-source retrieval pipeline and the Writer Agent's evidence-grounded report-generation logic remain separate from this LLM provider switch.

**Environment variables**

| Variable         | Purpose                                    |
| ---------------- | ------------------------------------------ |
| `GEMINI_API_KEY` | API key for Gemini.                        |
| `GROQ_API_KEY`   | API key for Groq fallback.                 |
| `GEMINI_MODEL`   | Optional Gemini model override.            |
| `GROQ_MODEL`     | Optional Groq model override.              |
| `OLLAMA_HOST`    | Optional local Ollama host configuration.  |
| `OLLAMA_MODEL`   | Optional local Ollama model configuration. |

The default model IDs are defined in `backend/llm_client.py` and can be overridden with the environment variables above. Check your provider account for currently available model IDs and free-tier quotas.

### **Research APIs**

- Crossref REST API
- OpenAlex API
- Europe PMC REST API
- Tavily Search API

## **Application Pages**

- **Dashboard** — entry point and research workspace overview.
- **New Research** — submit a topic and configure research depth, domains, source count, and report options.
- **Agent Workflow** — inspect the multi-agent research process.
- **Sources** — browse and review academic sources collected by research runs.
- **Research Reports** — open generated reports and export them as PDF.
- **Research History** — revisit or delete previous research runs.

## **Repository Structure**

```
ResearchForge-AI-Multi-Agent-Research-Assistant/
│
├── backend/
│   ├── agents/
│   │   ├── planner.py
│   │   ├── researcher.py
│   │   ├── verifier.py
│   │   ├── writer.py
│   │   └── critic.py
│   ├── data/
│   │   └── researchforge.db
│   ├── .env.example
│   ├── llm_client.py
│   ├── main.py
│   └── requirements.txt
│
├── src/
│   ├── assets/
│   ├── components/
│   ├── layouts/
│   ├── pages/
│   ├── services/
│   ├── App.jsx
│   ├── App.css
│   ├── index.css
│   └── main.jsx
│
├── index.html
├── package.json
├── package-lock.json
├── vite.config.js
└── README.md
```

## **Getting Started Locally**

### **Prerequisites**

- Python 3.10+ (use a version supported by your installed dependencies)
- Node.js and npm
- A Gemini API key and/or Groq API key for hosted LLM inference, **or** Ollama for local development
- A Tavily API key if you use the Tavily-powered web-search functionality

### **1. Clone the Repository**

```
git clone https://github.com/Anis-h-coder/ResearchForge-AI-Multi-Agent-Research-Assistant.git
cd ResearchForge-AI-Multi-Agent-Research-Assistant
```

### **2. Configure the Backend**

```
cd backend
python -m venv venv
```

Activate the environment.

**Windows PowerShell**

```
.\venv\Scripts\Activate.ps1
```

**Windows Command Prompt**

```
venv\Scripts\activate
```

**macOS / Linux**

```
source venv/bin/activate
```

Install Python dependencies:

```
pip install -r requirements.txt
```

Create a `.env` file inside the `backend` directory. Add the provider keys you intend to use:

```
# Hosted LLM providers (Gemini primary, Groq fallback)
GEMINI_API_KEY=your_gemini_api_key
GROQ_API_KEY=your_groq_api_key

# Optional model overrides
# GEMINI_MODEL=your_available_gemini_model
# GROQ_MODEL=your_available_groq_model

# Optional: Tavily-powered web search
TAVILY_API_KEY=your_tavily_api_key

# Optional: local Ollama configuration
# OLLAMA_HOST=http://localhost:11434
# OLLAMA_MODEL=qwen2.5:3b
```

The LLM adapter routes Planner, Verifier, and Critic requests to Gemini first and attempts Groq if the Gemini request fails, provided both keys are configured. If neither hosted LLM key is set, the adapter attempts to use local Ollama for development. Researcher and Writer behavior is not changed by this provider integration.

**Do not commit&#x20;**`.env`**&#x20;or publish API keys.** Keep secrets in your local environment or your deployment provider's environment-variable settings.

Start the backend from the `backend` directory:

```
uvicorn main:app --reload
```

Backend:

- API root: [http://127.0.0.1:8000/](http://127.0.0.1:8000/?utm_source=chatgpt.com)
- Health check: [http://127.0.0.1:8000/api/health](http://127.0.0.1:8000/api/health?utm_source=chatgpt.com)
- Swagger documentation: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs?utm_source=chatgpt.com)

### **3. Configure and Start the Frontend**

Open a second terminal in the repository root (the directory containing `package.json`):

```
npm install
```

Create a `.env` file in the repository root if you want to override the deployed API URL:

```
VITE_API_BASE_URL=http://127.0.0.1:8000
```

Start Vite:

```
npm run dev
```

Frontend:

\- [http://localhost:5173](http://localhost:5173?utm_source=chatgpt.com)

The frontend defaults to the deployed backend URL when `VITE_API_BASE_URL` is not set.

### **4. Optional: Run with Local Ollama**

Install [Ollama](https://ollama.com/?utm_source=chatgpt.com), start the Ollama service, and pull a supported model:

```
ollama pull qwen2.5:3b
```

If using a non-default Ollama host or model, set `OLLAMA_HOST` and `OLLAMA_MODEL` in `backend/.env`. Local Ollama is intended for development on the same machine as the backend; a separately hosted backend cannot access Ollama running only on your personal computer.

## **API Endpoints**

| Method   | Endpoint                         | Purpose                                            |
| -------- | -------------------------------- | -------------------------------------------------- |
| `GET`    | `/`                              | Backend service information.                       |
| `GET`    | `/api/health`                    | Health check and agent status information.         |
| `POST`   | `/api/research/plan`             | Generate a research plan.                          |
| `POST`   | `/api/research/run`              | Execute the complete five-agent research workflow. |
| `GET`    | `/api/research/history`          | List saved research runs.                          |
| `GET`    | `/api/research/history/{run_id}` | Retrieve a saved research run.                     |
| `DELETE` | `/api/research/history/{run_id}` | Delete a saved research run.                       |

## **Research Configuration**

The complete research request supports:

- `topic` — research topic (3–500 characters).
- `depth` — `quick`, `standard`, or `deep`.
- `domains` — selected research domains.
- `source_count` — `5`, `10`, `15`, or `30`.
- `include_references` — include references in the report.
- `include_analysis` — include analysis in the report.
- `report_length` — `short`, `standard`, or `detailed`.

Example request:

```
{
  "topic": "Impact of Generative AI on Software Engineering",
  "depth": "standard",
  "domains": ["Academic", "Technology", "Computer Science", "Artificial Intelligence"],
  "source_count": 10,
  "include_references": true,
  "include_analysis": true,
  "report_length": "standard"
}
```

## **Deployment**

The current public deployment uses:

- **Frontend:** Vercel
- **Backend:** Render

When deploying your own instance:

1. Deploy the frontend from the repository root.
2. Set `VITE_API_BASE_URL` to the public backend URL in the frontend deployment environment.
3. Deploy the FastAPI service with `backend` as its root directory.
4. Use the backend start command:
   ```
   uvicorn main:app --host 0.0.0.0 --port $PORT
   ```
5. Add the required LLM provider keys and any optional Tavily key to the backend environment variables.
6. Configure the backend CORS allow-list to include your frontend's exact deployed origin.

Free hosting plans may sleep or have resource and execution limits. API providers may also enforce free-tier quotas and rate limits.

## **Current Implementation Notes**

- Agent orchestration in the current backend is sequential; this repository does not currently implement LangGraph orchestration.
- The current implementation uses SQLite for research-run history. This is not a vector database or long-term conversational memory system.
- The report writer is evidence-grounded and deterministic; LLM-based review is used by the Critic Agent.
- Full-text access depends on source availability and open-access permissions.
- Model names and free-tier availability can change. Set model overrides to a model currently supported by your provider.

## **Future Improvements**

- Graph-based orchestration and conditional agent routing.
- Embedding-based retrieval and a vector index for a dedicated RAG pipeline.
- Stronger full-text retrieval across publisher repositories.
- Expanded conference-proceedings coverage and source-quality evaluation.
- Automated evaluation datasets for retrieval relevance, citation correctness, and report faithfulness.
- More advanced cross-paper comparison and synthesis.

## **Disclaimer**

ResearchForge AI is an AI-assisted research tool. AI-generated summaries, evidence interpretations, and citations may contain errors. Verify important claims, bibliographic details, and quotations against the original publications before using them in academic, professional, or publication work. Metadata availability or inclusion in an index does not by itself prove peer-review status.

## **Author**

**Anish Fathima**\
B.Tech — Artificial Intelligence and Data Science

*ResearchForge AI — From research questions to structured, evidence-grounded insights.*
