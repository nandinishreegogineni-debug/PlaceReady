import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Link, Navigate, Route, Routes, useParams } from "react-router-dom";
import "./index.css";
import { Layout } from "./components/Layout";
import Analysis from "./pages/Analysis";
import Home from "./pages/Home";
import Interview from "./pages/Interview";
import Report from "./pages/Report";

function SessionIndex() {
  const { id } = useParams();
  return <Navigate to={`/session/${id}/analysis`} replace />;
}

function NotFound() {
  return (
    <Layout step="setup">
      <div className="mx-auto max-w-3xl px-5 pt-24">
        <h1 className="text-[2rem] font-semibold tracking-[-0.03em]">This page doesn't exist</h1>
        <p className="mt-3 text-ink-soft">
          The link may be from an older session. <Link to="/" className="link">Start a new analysis</Link>.
        </p>
      </div>
    </Layout>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/session/:id" element={<SessionIndex />} />
        <Route path="/session/:id/analysis" element={<Analysis />} />
        <Route path="/session/:id/interview" element={<Interview />} />
        <Route path="/session/:id/report" element={<Report />} />
        <Route path="*" element={<NotFound />} />
      </Routes>
    </BrowserRouter>
  </StrictMode>,
);
