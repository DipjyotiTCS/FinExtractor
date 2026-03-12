import React from 'react';
import { BrowserRouter, Routes, Route } from 'react-router-dom';
import JobList from './components/JobList';
import JobViewerRouter from './components/JobViewerRouter';
import './App.css';

export default function App() {
  return (
    <BrowserRouter>
      <div className="app-shell">
        <header className="app-header">
          <div className="header-brand">
            <span className="brand-icon">◈</span>
            <span className="brand-name">FinExtract</span>
          </div>
          <span className="header-sub">Financial Statement Analyzer</span>
        </header>
        <main className="app-main">
          <Routes>
            <Route path="/" element={<JobList />} />
            <Route path="/job/:jobId" element={<JobViewerRouter />} />
          </Routes>
        </main>
      </div>
    </BrowserRouter>
  );
}
