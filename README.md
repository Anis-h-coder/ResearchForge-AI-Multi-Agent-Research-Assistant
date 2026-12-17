# ResearchForge AI – Multi-Agent Research Assistant

ResearchForge AI is an autonomous multi-agent research platform designed to streamline academic research. It uses a coordinated team of specialized AI agents to plan research tasks, discover scholarly publications, verify evidence, generate structured reports, and critically evaluate research findings.

Instead of relying on generic web content, ResearchForge focuses on academic sources such as journal articles and conference papers, helping users produce evidence-based research reports.

## Key Features

- **Multi-Agent Research Workflow:** Five specialized agents collaborate to complete the research process.
- **Intelligent Research Planning:** Breaks a research topic into structured research questions and tasks.
- **Academic Paper Discovery:** Searches scholarly publications using Crossref and OpenAlex, with Europe PMC for relevant biomedical research.
- **Evidence Verification:** Evaluates retrieved research content and its relevance to research objectives.
- **AI-Powered Report Generation:** Produces structured reports with findings, citations, references, and critical analysis.
- **Research Coverage Analysis:** Identifies which research objectives are supported by collected evidence and highlights coverage gaps.
- **Configurable Source Collection:** Allows users to control the maximum number of scholarly records collected.
- **Research Library:** Organizes generated research reports for later access.

## Five-Agent Architecture

| Agent | Responsibility |
|---|---|
| Planner Agent | Breaks the research topic into research questions and tasks. |
| Researcher Agent | Discovers relevant academic journal articles and conference papers. |
| Verifier Agent | Evaluates evidence and checks its relevance to research objectives. |
| Writer Agent | Generates structured research reports with citations and references. |
| Critic Agent | Reviews report quality, identifies weaknesses, and provides feedback. |

### Research Workflow

Research Topic → Planner → Researcher → Verifier → Writer → Critic → Final Research Report

## Academic Research Sources

ResearchForge integrates scholarly research APIs:

- **Crossref** – Academic publication metadata, including journal articles and conference proceedings.
- **OpenAlex** – Scholarly works, authors, publication venues, and research metadata.
- **Europe PMC** – Biomedical and life-science research publications.

The platform prioritizes scholarly records and does not treat ordinary websites or blogs as academic papers. Publication type and peer-review status are not assumed to be equivalent; source quality should be interpreted using the available publication metadata.

## Technology Stack

**Frontend**
- React
- Vite
- Tailwind CSS
- JavaScript

**Backend**
- Python
- FastAPI

**AI and Language Models**
- Ollama
- Qwen 2.5
- Multi-agent orchestration

**Research and Data**
- Crossref API
- OpenAlex API
- Europe PMC API

## Project Structure

```text
ResearchForge-AI/
│
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   ├── pages/
│   │   └── ...
│   └── package.json
│
├── backend/
│   ├── agents/
│   │   ├── planner.py
│   │   ├── researcher.py
│   │   ├── verifier.py
│   │   ├── writer.py
│   │   └── critic.py
│   │
│   ├── main.py
│   └── ...
│
└── README.md
```

## Installation and Setup

### 1. Clone the repository

```bash
git clone https://github.com/Anis-h-coder/ResearchForge-AI.git
cd ResearchForge-AI
```

### 2. Backend setup

```bash
cd backend
python -m venv venv
```

Activate the virtual environment.

**Windows:**
```powershell
venv\Scripts\activate
```

Install dependencies:

```bash
pip install -r requirements.txt
```

Start the backend:

```bash
uvicorn main:app --reload
```

Backend API:
`http://127.0.0.1:8000`

API documentation:
`http://127.0.0.1:8000/docs`

### 3. Frontend setup

Open another terminal:

```bash
cd frontend
npm install
npm run dev
```

Frontend:
`http://localhost:5173`

### 4. Local AI setup

Install [Ollama](https://ollama.com/) and download a supported model:

```bash
ollama pull qwen2.5:3b
```

Make sure Ollama is running before starting a research workflow.

## Generated Research Report

ResearchForge AI is designed to generate structured reports containing:

- Research Overview
- Research Tasks
- References and Source Strategy
- Critical Evaluation
- Research Methodology
- Expected Outcome
- Research Findings and supporting citations

## Project Goals

- Automate the academic research workflow using multiple AI agents.
- Improve the relevance of scholarly paper discovery.
- Connect research findings to specific research objectives.
- Encourage evidence-based analysis and transparent source attribution.
- Reduce the manual effort involved in preparing structured research reports.

## Future Enhancements

- Improved conference-paper discovery and filtering.
- Stronger full-text academic paper retrieval.
- Enhanced evidence verification and citation validation.
- Advanced research comparison and synthesis.
- Export options for academic report formats.

## Disclaimer

ResearchForge AI is an AI-assisted research tool. Generated findings and citations should be checked against the original publications before academic or professional use. Inclusion in a scholarly index does not independently establish peer-review status.

## Author

**Anish Fathima**

B.Tech – Artificial Intelligence and Data Science

---

*ResearchForge AI – Transforming research questions into structured, evidence-based insights.*
