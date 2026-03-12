import React, { useState, useEffect } from 'react';
import { useParams } from 'react-router-dom';
import { fetchJob } from '../utils/api';
import JobViewer from './JobViewer';
import InsolvencyViewer from './InsolvencyViewer';

/**
 * Router component that loads the job and renders the appropriate viewer
 * based on job_type (financial vs insolvency).
 */
export default function JobViewerRouter() {
  const { jobId } = useParams();
  const [jobType, setJobType] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const load = async () => {
      try {
        const data = await fetchJob(jobId);
        setJobType(data.job?.job_type || 'financial');
      } catch (e) {
        console.error('Failed to load job type', e);
        setJobType('financial'); // fallback
      } finally {
        setLoading(false);
      }
    };
    load();
  }, [jobId]);

  if (loading) {
    return (
      <div className="viewer-page">
        <div className="loading-container"><div className="spinner" /> Loading...</div>
      </div>
    );
  }

  if (jobType === 'insolvency') {
    return <InsolvencyViewer />;
  }

  return <JobViewer />;
}
