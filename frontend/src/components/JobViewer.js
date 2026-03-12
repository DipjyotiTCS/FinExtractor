import React, { useState, useEffect, useCallback, useRef } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { fetchJob, fetchPageExtracted, fetchPageOcr, pageImageUrl, updatePageItem } from '../utils/api';
import { findHighlightBoxes } from '../utils/highlight';

function ConfDot({ value }) {
  const n = typeof value === 'number' ? value : parseFloat(value) || 0;
  const cls = n >= 0.7 ? 'conf-high' : n >= 0.4 ? 'conf-med' : 'conf-low';
  return (
    <span>
      <span className={`conf-dot ${cls}`} />
      {Math.round(n * 100)}%
    </span>
  );
}

/**
 * A single table row that supports view mode and inline edit mode.
 */
function DataRow({ rowKey, data, years, isHeader, isTotal, isHighlighted, onHover, onSave }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState({});
  const [saving, setSaving] = useState(false);

  const startEdit = (e) => {
    e.stopPropagation();
    // Initialize draft with current values
    const d = { value_en: data.value_en || '', note: data.note || '' };
    years.forEach(y => { d[y] = data[y] || ''; });
    setDraft(d);
    setEditing(true);
  };

  const cancelEdit = () => {
    setEditing(false);
    setDraft({});
  };

  const handleSave = async (e) => {
    e.stopPropagation();
    setSaving(true);
    try {
      await onSave(rowKey, draft);
      setEditing(false);
      setDraft({});
    } catch (err) {
      alert('Failed to save: ' + err.message);
    } finally {
      setSaving(false);
    }
  };

  const updateDraft = (field, value) => {
    setDraft(prev => ({ ...prev, [field]: value }));
  };

  const rowClass = [
    isHighlighted ? 'row-highlighted' : '',
    isHeader ? 'row-header' : '',
    isTotal ? 'row-total' : '',
  ].filter(Boolean).join(' ');

  if (editing) {
    return (
      <tr className={`${rowClass} row-editing`} onMouseEnter={() => onHover(rowKey, data)}>
        <td>{rowKey}</td>
        <td>
          <input
            className="edit-input"
            value={draft.value_en}
            onChange={(e) => updateDraft('value_en', e.target.value)}
          />
        </td>
        {years.map(y => (
          <td key={y} className="col-num">
            <input
              className="edit-input edit-input-num"
              value={draft[y]}
              onChange={(e) => updateDraft(y, e.target.value)}
            />
          </td>
        ))}
        <td className="col-note">
          <input
            className="edit-input edit-input-sm"
            value={draft.note}
            onChange={(e) => updateDraft('note', e.target.value)}
          />
        </td>
        <td className="col-conf">
          {data.confidence != null && <ConfDot value={data.confidence} />}
        </td>
        <td className="col-action">
          <button className="btn-save" onClick={handleSave} disabled={saving}>
            {saving ? '...' : 'Save'}
          </button>
          <button className="btn-cancel" onClick={cancelEdit} disabled={saving}>
            ✕
          </button>
        </td>
      </tr>
    );
  }

  return (
    <tr className={rowClass} onMouseEnter={() => onHover(rowKey, data)}>
      <td>{rowKey}</td>
      <td style={{ fontSize: 11, color: '#6b7280' }}>{data.value_en || ''}</td>
      {years.map(y => (
        <td key={y} className="col-num">{data[y] || ''}</td>
      ))}
      <td className="col-note">{data.note || ''}</td>
      <td className="col-conf">
        {data.confidence != null && <ConfDot value={data.confidence} />}
      </td>
      <td className="col-action">
        <button className="btn-edit" onClick={startEdit}>Edit</button>
      </td>
    </tr>
  );
}

export default function JobViewer() {
  const { jobId } = useParams();
  const navigate = useNavigate();

  const [job, setJob] = useState(null);
  const [pages, setPages] = useState([]);
  const [meta, setMeta] = useState(null);
  const [activePage, setActivePage] = useState(null);
  const [extracted, setExtracted] = useState(null);
  const [ocrData, setOcrData] = useState({ words: [], image: null });
  const [highlightBoxes, setHighlightBoxes] = useState([]);
  const [highlightedRow, setHighlightedRow] = useState(null);
  const [loading, setLoading] = useState(true);
  const [modalOpen, setModalOpen] = useState(false);

  const imgRef = useRef(null);
  const overlayRef = useRef(null);

  // Load job data
  useEffect(() => {
    let polling = null;
    const load = async () => {
      try {
        const data = await fetchJob(jobId);
        setJob(data.job);
        setPages(data.pages || []);
        setMeta(data.meta);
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

  // Load page data when active page changes
  const loadPageData = useCallback(async () => {
    if (!activePage) return;
    try {
      const [ext, ocr] = await Promise.all([
        fetchPageExtracted(jobId, activePage),
        fetchPageOcr(jobId, activePage),
      ]);
      setExtracted(ext);
      setOcrData({ words: ocr.words || [], image: ocr.image || null });
      setHighlightBoxes([]);
      setHighlightedRow(null);
    } catch (e) {
      console.error('Failed to load page data', e);
    }
  }, [jobId, activePage]);

  useEffect(() => {
    loadPageData();
  }, [loadPageData]);

  // Handle saving an edited row
  const handleSaveRow = useCallback(async (rowKey, updatedFields) => {
    await updatePageItem(jobId, activePage, {
      item: rowKey,
      ...updatedFields,
    });
    // Reload page data to get the persisted values
    await loadPageData();
  }, [jobId, activePage, loadPageData]);

  // Compute highlight boxes for a row
  const handleRowHover = useCallback((rowKey, rowData) => {
    if (!rowKey) {
      setHighlightBoxes([]);
      setHighlightedRow(null);
      return;
    }

    const candidates = [
      rowData?.ocr_text,
      rowKey,
      rowData?.value_en,
    ].filter(Boolean);

    let boxes = [];
    for (const text of candidates) {
      boxes = findHighlightBoxes(text, ocrData.words, ocrData.image);
      if (boxes.length > 0) break;
    }

    setHighlightBoxes(boxes);
    setHighlightedRow(rowKey);
  }, [ocrData]);

  // Render highlight overlay
  const renderOverlay = useCallback(() => {
    if (!highlightBoxes.length || !imgRef.current || !overlayRef.current) return null;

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

  const years = extracted?.years || [];
  const rows = extracted?.rows || {};
  const pageTitle = extracted?.page_title || '';

  const isHeaderRow = (key, data) => {
    return years.every(y => !data[y] || data[y].toString().trim() === '');
  };

  const isTotalRow = (key) => {
    const lower = (key || '').toLowerCase();
    return lower.includes('total') || lower.includes('í alt') || lower.includes('til samans');
  };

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

  return (
    <div className="viewer-page">
      {/* Top bar */}
      <div className="viewer-topbar">
        <button className="back-btn" onClick={() => navigate('/')}>← Back</button>
        <span className="viewer-title">{job.pdf_filename}</span>
        {meta?.company_name && (
          <span style={{ fontSize: 12, color: '#6b7280' }}>
            {meta.company_name} · {meta.report_year || ''}
          </span>
        )}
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
              <div className="thumb-label">
                Page {p.page_number}
                {p.has_table === 1 && <span className="thumb-table-badge" title="Has tabular data">⊞</span>}
                {p.has_table === 0 && <span className="thumb-skip-badge" title="No tabular data">—</span>}
              </div>
            </div>
          ))}
        </div>

        {/* Content panels */}
        <div className="viewer-content">
          {/* Original page panel */}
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

          {/* Extracted data panel */}
          <div className="panel panel-extracted">
            <div className="panel-header">
              <span>Extracted Data</span>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <span>Page {activePage || '-'}</span>
                <button className="btn-expand" onClick={() => setModalOpen(true)} title="Expand">⛶</button>
              </div>
            </div>
            <div className="panel-body">
              {pageTitle && <div className="extracted-title">{pageTitle}</div>}

              {Object.keys(rows).length === 0 ? (
                <div className="empty-state">
                  {job.status === 'Processing'
                    ? 'Processing...'
                    : (() => {
                        const pg = pages.find(p => p.page_number === activePage);
                        if (pg && pg.has_table === 0) {
                          return 'This page does not contain tabular data — skipped.';
                        }
                        return 'No data extracted for this page.';
                      })()
                  }
                </div>
              ) : (
                <table className="data-table">
                  <thead>
                    <tr>
                      <th style={{ minWidth: 200 }}>Item (Native)</th>
                      <th style={{ minWidth: 120 }}>Item (EN)</th>
                      {years.map(y => (
                        <th key={y} className="col-num">{y}</th>
                      ))}
                      <th style={{ width: 50, textAlign: 'center' }}>Note</th>
                      <th style={{ width: 80, textAlign: 'center' }}>Conf.</th>
                      <th style={{ width: 90, textAlign: 'center' }}>Action</th>
                    </tr>
                  </thead>
                  <tbody
                    onMouseLeave={() => handleRowHover(null, null)}
                  >
                    {Object.entries(rows).map(([key, data]) => (
                      <DataRow
                        key={key}
                        rowKey={key}
                        data={data}
                        years={years}
                        isHeader={isHeaderRow(key, data)}
                        isTotal={isTotalRow(key)}
                        isHighlighted={highlightedRow === key}
                        onHover={handleRowHover}
                        onSave={handleSaveRow}
                      />
                    ))}
                  </tbody>
                </table>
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
              <span className="modal-title">{pageTitle || 'Extracted Data'} — Page {activePage}</span>
              <button className="modal-close" onClick={() => setModalOpen(false)}>✕</button>
            </div>
            <div className="modal-body">
              {Object.keys(rows).length > 0 && (
                <table className="data-table">
                  <thead>
                    <tr>
                      <th style={{ minWidth: 200 }}>Item (Native)</th>
                      <th style={{ minWidth: 120 }}>Item (EN)</th>
                      {years.map(y => (
                        <th key={y} className="col-num">{y}</th>
                      ))}
                      <th style={{ width: 50, textAlign: 'center' }}>Note</th>
                      <th style={{ width: 80, textAlign: 'center' }}>Conf.</th>
                      <th style={{ width: 90, textAlign: 'center' }}>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(rows).map(([key, data]) => (
                      <DataRow
                        key={key}
                        rowKey={key}
                        data={data}
                        years={years}
                        isHeader={isHeaderRow(key, data)}
                        isTotal={isTotalRow(key)}
                        isHighlighted={false}
                        onHover={() => {}}
                        onSave={handleSaveRow}
                      />
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
