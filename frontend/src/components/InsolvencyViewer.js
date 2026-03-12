import React, { useState, useEffect, useCallback, useRef } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { fetchJob, fetchPageOcr, pageImageUrl } from '../utils/api';
import { findHighlightBoxes } from '../utils/highlight';

/**
 * Recursively render a JSON value as a table-friendly display.
 * onHoverValue is called when hovering over a leaf value (for highlighting).
 */
function RenderValue({ value, onHoverValue }) {
  if (value === null || value === undefined) {
    return <span className="insolvency-null">—</span>;
  }
  if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') {
    const text = String(value);
    return (
      <span
        className="insolvency-hoverable"
        onMouseEnter={() => onHoverValue(text)}
        onMouseLeave={() => onHoverValue(null)}
      >
        {text}
      </span>
    );
  }
  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="insolvency-null">—</span>;
    if (typeof value[0] === 'object' && value[0] !== null) {
      const keys = [...new Set(value.flatMap(item => Object.keys(item || {})))];
      return (
        <table className="insolvency-subtable">
          <thead>
            <tr>
              {keys.map(k => <th key={k}>{formatLabel(k)}</th>)}
            </tr>
          </thead>
          <tbody>
            {value.map((item, i) => (
              <tr key={i}>
                {keys.map(k => (
                  <td key={k}><RenderValue value={item?.[k]} onHoverValue={onHoverValue} /></td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      );
    }
    return <span>{value.map((v, i) => (
      <span key={i}>
        {i > 0 && ', '}
        <RenderValue value={v} onHoverValue={onHoverValue} />
      </span>
    ))}</span>;
  }
  if (typeof value === 'object') {
    return (
      <table className="insolvency-subtable">
        <tbody>
          {Object.entries(value).map(([k, v]) => (
            <tr key={k}>
              <td className="insolvency-sublabel">{formatLabel(k)}</td>
              <td><RenderValue value={v} onHoverValue={onHoverValue} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    );
  }
  return <span>{String(value)}</span>;
}

function formatLabel(key) {
  return key
    .replace(/_/g, ' ')
    .replace(/([a-z])([A-Z])/g, '$1 $2')
    .replace(/^./, s => s.toUpperCase());
}

function InsolvencySection({ label, value, onHoverValue }) {
  if (value === null || value === undefined) return null;
  if (Array.isArray(value) && value.length === 0) return null;
  if (typeof value === 'object' && !Array.isArray(value) && Object.keys(value).length === 0) return null;

  return (
    <div className="insolvency-section">
      <div className="insolvency-section-title">{formatLabel(label)}</div>
      <div className="insolvency-section-body">
        <RenderValue value={value} onHoverValue={onHoverValue} />
      </div>
    </div>
  );
}

export default function InsolvencyViewer() {
  const { jobId } = useParams();
  const navigate = useNavigate();

  const [job, setJob] = useState(null);
  const [pages, setPages] = useState([]);
  const [meta, setMeta] = useState(null);
  const [insolvencyData, setInsolvencyData] = useState(null);
  const [activePage, setActivePage] = useState(null);
  const [loading, setLoading] = useState(true);
  const [modalOpen, setModalOpen] = useState(false);

  // Highlighting state
  const [ocrData, setOcrData] = useState({ words: [], image: null });
  const [highlightBoxes, setHighlightBoxes] = useState([]);
  const imgRef = useRef(null);
  const overlayRef = useRef(null);

  useEffect(() => {
    let polling = null;
    const load = async () => {
      try {
        const data = await fetchJob(jobId);
        setJob(data.job);
        setPages(data.pages || []);
        setMeta(data.meta);
        if (data.insolvency_data) {
          setInsolvencyData(data.insolvency_data);
        }
        if (data.job?.status === 'Processing' || data.job?.status === 'Pending') {
          polling = setTimeout(load, 3000);
        }
        if (!activePage && data.pages?.length > 0) {
          setActivePage(data.pages[0].page_number);
        }
      } catch (e) {
        console.error('Failed to load job', e);
      } finally {
        setLoading(false);
      }
    };
    load();
    return () => { if (polling) clearTimeout(polling); };
  }, [jobId]); // eslint-disable-line

  // Load OCR data when active page changes
  useEffect(() => {
    if (!activePage) return;
    let cancelled = false;
    const loadOcr = async () => {
      try {
        const ocr = await fetchPageOcr(jobId, activePage);
        if (!cancelled) {
          setOcrData({ words: ocr.words || [], image: ocr.image || null });
          setHighlightBoxes([]);
        }
      } catch (e) {
        console.error('Failed to load OCR data', e);
      }
    };
    loadOcr();
    return () => { cancelled = true; };
  }, [jobId, activePage]);

  // Handle hover on a value — find matching OCR lines across current page
  const handleHoverValue = useCallback((text) => {
    if (!text) {
      setHighlightBoxes([]);
      return;
    }
    const boxes = findHighlightBoxes(text, ocrData.words, ocrData.image);
    setHighlightBoxes(boxes);
  }, [ocrData]);

  // Render highlight overlay on the page image
  const renderOverlay = useCallback(() => {
    if (!highlightBoxes.length || !imgRef.current) return null;

    const img = imgRef.current;
    const dispW = img.clientWidth;
    const dispH = img.clientHeight;
    const srcW = ocrData.image?.width || img.naturalWidth || 1;
    const srcH = ocrData.image?.height || img.naturalHeight || 1;
    const scaleX = dispW / srcW;
    const scaleY = dispH / srcH;

    return highlightBoxes.map((box, i) => {
      if (!box) return null;
      const x = box.x * scaleX;
      const y = box.y * scaleY;
      const w = box.width * scaleX;
      const h = box.height * scaleY;
      return (
        <div
          key={i}
          className="hl-box"
          style={{ left: `${x}px`, top: `${y}px`, width: `${w}px`, height: `${h}px` }}
        />
      );
    });
  }, [highlightBoxes, ocrData.image]);

  if (loading) {
    return (
      <div className="viewer-page">
        <div className="loading-container"><div className="spinner" /> Loading...</div>
      </div>
    );
  }

  if (!job) {
    return (
      <div className="viewer-page">
        <div className="empty-state">Job not found.</div>
      </div>
    );
  }

  const sectionOrder = [
    'ConsumerDetails', 'IncomeAndBenfit', 'Expenditure',
    'Asset', 'ConsumerAccounts', 'Arrangements',
  ];

  const dataEntries = insolvencyData
    ? sectionOrder
        .filter(k => insolvencyData[k] !== undefined && insolvencyData[k] !== null)
        .map(k => [k, insolvencyData[k]])
        .concat(
          Object.entries(insolvencyData).filter(([k]) => !sectionOrder.includes(k) && k !== 'error')
        )
    : [];

  return (
    <div className="viewer-page">
      {/* Top bar */}
      <div className="viewer-topbar">
        <button className="back-btn" onClick={() => navigate('/')}>← Back</button>
        <span className="viewer-title">{job.pdf_filename}</span>
        <span className="badge badge-insolvency" style={{ marginLeft: 8 }}>Insolvency</span>
        <div className="viewer-status">
          <span className={`badge badge-${job.status?.toLowerCase()}`}>{job.status}</span>
        </div>
      </div>

      {/* Main body */}
      <div className="viewer-body">
        {/* Thumbnails */}
        <div className="thumb-sidebar">
          <div className="thumb-sidebar-title">Pages</div>
          {pages.map((p) => (
            <div
              key={p.page_number}
              className={`thumb-item ${activePage === p.page_number ? 'active' : ''}`}
              onClick={() => setActivePage(p.page_number)}
            >
              <img
                src={pageImageUrl(jobId, p.page_number)}
                alt={`Page ${p.page_number}`}
                loading="lazy"
              />
              <div className="thumb-label">Page {p.page_number}</div>
            </div>
          ))}
        </div>

        {/* Content panels */}
        <div className="viewer-content">
          {/* Original page panel with highlight overlay */}
          <div className="panel panel-original">
            <div className="panel-header">
              <span>Original Page</span>
              <span>Page {activePage || '-'}</span>
            </div>
            <div className="panel-body">
              {activePage && (
                <div className="img-container">
                  <img
                    ref={imgRef}
                    src={pageImageUrl(jobId, activePage)}
                    alt={`Page ${activePage}`}
                    onLoad={() => {
                      if (highlightBoxes.length) {
                        setHighlightBoxes([...highlightBoxes]);
                      }
                    }}
                  />
                  <div className="highlight-overlay" ref={overlayRef}>
                    {renderOverlay()}
                  </div>
                </div>
              )}
            </div>
          </div>

          {/* Extracted insolvency data panel */}
          <div className="panel panel-extracted">
            <div className="panel-header">
              <span>Extracted Insolvency Data</span>
              <button className="btn-expand" onClick={() => setModalOpen(true)} title="Expand">⛶</button>
            </div>
            <div className="panel-body" onMouseLeave={() => handleHoverValue(null)}>
              {job.status === 'Processing' || job.status === 'Pending' ? (
                <div className="loading-container">
                  <div className="spinner" /> Processing document...
                </div>
              ) : !insolvencyData || dataEntries.length === 0 ? (
                <div className="empty-state">No insolvency data extracted.</div>
              ) : (
                <div className="insolvency-data">
                  {dataEntries.map(([key, value]) => (
                    <InsolvencySection key={key} label={key} value={value} onHoverValue={handleHoverValue} />
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* Expand modal */}
      {modalOpen && (
        <div className="modal-overlay" onClick={() => setModalOpen(false)}>
          <div className="modal-shell" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <span className="modal-title">Extracted Insolvency Data</span>
              <button className="modal-close" onClick={() => setModalOpen(false)}>✕</button>
            </div>
            <div className="modal-body">
              {insolvencyData && dataEntries.length > 0 && (
                <div className="insolvency-data">
                  {dataEntries.map(([key, value]) => (
                    <InsolvencySection key={key} label={key} value={value} onHoverValue={handleHoverValue} />
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
