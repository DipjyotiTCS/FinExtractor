import React, { useState, useEffect, useCallback, useRef } from 'react';
import { Link } from 'react-router-dom';
import { fetchJobs, createJob } from '../utils/api';

function StatusBadge({ status }) {
  const cls = {
    Complete: 'badge-complete',
    Processing: 'badge-processing',
    Pending: 'badge-pending',
    Failed: 'badge-failed',
  }[status] || 'badge-pending';
  return <span className={`badge ${cls}`}>{status}</span>;
}

function JobTypeBadge({ jobType }) {
  if (jobType === 'insolvency') {
    return <span className="badge badge-insolvency">Insolvency</span>;
  }
  return null;
}

/**
 * Progress bar that animates from 0% to 100% over DURATION_MS for Processing jobs.
 * Turns green instantly when job is Complete.
 */
const PROGRESS_DURATION_MS = 120000; // 2 minutes

function ProgressBar({ status, createdAt }) {
  const [progress, setProgress] = useState(0);

  useEffect(() => {
    if (status === 'Complete') {
      setProgress(100);
      return;
    }
    if (status === 'Failed') {
      setProgress(0);
      return;
    }
    if (status !== 'Processing' && status !== 'Pending') {
      setProgress(0);
      return;
    }

    // Calculate initial progress based on elapsed time since creation
    const startTime = createdAt ? new Date(createdAt + 'Z').getTime() : Date.now();
    const elapsed = Date.now() - startTime;
    const initialProgress = Math.min(95, (elapsed / PROGRESS_DURATION_MS) * 100);
    setProgress(initialProgress);

    const interval = setInterval(() => {
      setProgress(prev => {
        const now = Date.now();
        const el = now - startTime;
        const p = Math.min(95, (el / PROGRESS_DURATION_MS) * 100);
        return p;
      });
    }, 500);

    return () => clearInterval(interval);
  }, [status, createdAt]);

  if (status !== 'Processing' && status !== 'Pending' && status !== 'Complete') return null;

  const isComplete = status === 'Complete';
  const barColor = isComplete ? 'var(--c-success)' : 'var(--c-accent)';

  return (
    <div className="progress-bar-container">
      <div
        className="progress-bar-fill"
        style={{
          width: `${progress}%`,
          backgroundColor: barColor,
          transition: isComplete ? 'width 0.3s ease' : 'width 0.5s linear',
        }}
      />
    </div>
  );
}

export default function JobList() {
  const [jobs, setJobs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [isInsolvency, setIsInsolvency] = useState(false);
  const fileRef = useRef(null);

  const loadJobs = useCallback(async () => {
    try {
      const data = await fetchJobs();
      setJobs(data);
    } catch (e) {
      console.error('Failed to load jobs', e);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadJobs();
    const interval = setInterval(loadJobs, 4000);
    return () => clearInterval(interval);
  }, [loadJobs]);

  const handleUpload = async (file) => {
    if (!file || !file.name.toLowerCase().endsWith('.pdf')) {
      alert('Please upload a PDF file.');
      return;
    }
    setUploading(true);
    try {
      await createJob(file, isInsolvency);
      await loadJobs();
    } catch (e) {
      alert('Upload failed: ' + e.message);
    } finally {
      setUploading(false);
    }
  };

  const onDrop = (e) => {
    e.preventDefault();
    setDragging(false);
    const file = e.dataTransfer?.files?.[0];
    if (file) handleUpload(file);
  };

  return (
    <div className="job-list-page">
      <h1 className="page-title">Documents</h1>

      <div
        className={`upload-zone ${dragging ? 'dragging' : ''}`}
        onClick={(e) => {
          // Don't trigger file dialog when clicking the checkbox area
          if (e.target.type === 'checkbox' || e.target.closest('.insolvency-check')) return;
          fileRef.current?.click();
        }}
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
      >
        <input
          ref={fileRef}
          type="file"
          accept=".pdf"
          onChange={(e) => { if (e.target.files?.[0]) handleUpload(e.target.files[0]); }}
        />
        <div className="upload-label">
          {uploading
            ? 'Uploading...'
            : <>Drop a PDF here or <strong>click to browse</strong></>
          }
        </div>
        <label className="insolvency-check" onClick={(e) => e.stopPropagation()}>
          <input
            type="checkbox"
            checked={isInsolvency}
            onChange={(e) => setIsInsolvency(e.target.checked)}
          />
          <span>Is Insolvency document</span>
        </label>
      </div>

      {loading ? (
        <div className="loading-container">
          <div className="spinner" /> Loading...
        </div>
      ) : jobs.length === 0 ? (
        <div className="empty-state">No documents yet. Upload a PDF to get started.</div>
      ) : (
        jobs.map((job) => (
          <Link key={job.id} to={`/job/${job.id}`} className="job-card">
            <div className="job-card-left">
              <div className="job-card-name">
                {job.pdf_filename}
                <JobTypeBadge jobType={job.job_type} />
              </div>
              <div className="job-card-meta">Job #{job.id} · {job.created_at}</div>
              <ProgressBar status={job.status} createdAt={job.created_at} />
            </div>
            <StatusBadge status={job.status} />
          </Link>
        ))
      )}
    </div>
  );
}
