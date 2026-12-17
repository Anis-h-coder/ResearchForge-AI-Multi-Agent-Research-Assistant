
import {
  BrowserRouter,
  Routes,
  Route,
  Navigate,
} from "react-router-dom";

import MainLayout from "./layouts/MainLayout";

import Dashboard from "./pages/Dashboard";
import NewResearch from "./pages/NewResearch";
import AgentWorkflow from "./pages/AgentWorkflow";
import Sources from "./pages/Sources";
import ResearchReports from "./pages/ResearchReports";
import ResearchHistory from "./pages/ResearchHistory";

function App() {
  return (
    <BrowserRouter>
      <Routes>

        {/* Dashboard */}
        <Route
          path="/"
          element={
            <MainLayout>
              <Dashboard />
            </MainLayout>
          }
        />

        {/* New Research */}
        <Route
          path="/new-research"
          element={
            <MainLayout>
              <NewResearch />
            </MainLayout>
          }
        />

        {/* Agent Workflow */}
        <Route
          path="/workflow"
          element={
            <MainLayout>
              <AgentWorkflow />
            </MainLayout>
          }
        />

        {/* Source Explorer */}
        <Route
          path="/sources"
          element={
            <MainLayout>
              <Sources />
            </MainLayout>
          }
        />

        {/* Research Reports */}
        <Route
          path="/reports"
          element={
            <MainLayout>
              <ResearchReports />
            </MainLayout>
          }
        />

        {/* Research History */}
        <Route
          path="/history"
          element={
            <MainLayout>
              <ResearchHistory />
            </MainLayout>
          }
        />

        {/* Redirect Unknown Routes */}
        <Route
          path="*"
          element={<Navigate to="/" replace />}
        />

      </Routes>
    </BrowserRouter>
  );
}

export default App;
