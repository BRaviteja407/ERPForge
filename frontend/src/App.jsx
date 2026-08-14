import React from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import Sidebar from "./components/Layout/Sidebar.jsx";
import TopBar from "./components/Layout/TopBar.jsx";
import GeneratePage from "./pages/GeneratePage.jsx";
import RunsPage from "./pages/RunsPage.jsx";
import RunDetailPage from "./pages/RunDetailPage.jsx";
import SchemaPage from "./pages/SchemaPage.jsx";
import ERDPage from "./pages/ERDPage.jsx";
import RegistryPage from "./pages/RegistryPage.jsx";
import SettingsPage from "./pages/SettingsPage.jsx";
import AboutPage from "./pages/AboutPage.jsx";

// Error boundary — catches any crash in a page and shows a fallback
// instead of blanking the whole app
class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, error: null };
  }
  static getDerivedStateFromError(error) {
    return { hasError: true, error };
  }
  componentDidCatch(error, info) {
    console.error("ERPForge page error:", error, info);
  }
  render() {
    if (this.state.hasError) {
      return (
        <div className="p-6 max-w-2xl">
          <div className="bg-red-50 border border-red-200 rounded-lg p-4">
            <div className="font-semibold text-red-800 mb-2">Page error</div>
            <pre className="text-xs text-red-700 whitespace-pre-wrap font-mono bg-red-100 p-2 rounded">
              {this.state.error?.message || String(this.state.error)}
            </pre>
            <button
              onClick={() => this.setState({ hasError: false, error: null })}
              className="mt-3 px-3 py-1.5 text-sm bg-red-600 text-white rounded hover:bg-red-700"
            >
              Try again
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

export default function App() {
  return (
    <div className="flex h-screen">
      <Sidebar />
      <div className="flex-1 flex flex-col overflow-hidden">
        <TopBar />
        <main className="flex-1 overflow-y-auto p-6">
          <ErrorBoundary>
            <Routes>
              <Route path="/" element={<Navigate to="/generate" replace />} />
              <Route path="/generate" element={<GeneratePage />} />
              <Route path="/runs" element={<RunsPage />} />
              <Route path="/runs/:id" element={<RunDetailPage />} />
              <Route path="/schema" element={<SchemaPage />} />
              <Route path="/erd" element={<ERDPage />} />
              <Route path="/registry" element={<RegistryPage />} />
              <Route path="/settings" element={<SettingsPage />} />
              <Route path="/about" element={<AboutPage />} />
            </Routes>
          </ErrorBoundary>
        </main>
      </div>
    </div>
  );
}
