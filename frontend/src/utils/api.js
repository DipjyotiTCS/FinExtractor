const BASE = '/api';

export async function fetchJobs() {
  const res = await fetch(`${BASE}/jobs`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

export async function createJob(file, isInsolvency = false) {
  const form = new FormData();
  form.append('file', file);
  form.append('is_insolvency', isInsolvency ? 'true' : 'false');
  const res = await fetch(`${BASE}/jobs`, { method: 'POST', body: form });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

export async function fetchJob(jobId) {
  const res = await fetch(`${BASE}/jobs/${jobId}`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

export function pageImageUrl(jobId, pageNumber) {
  return `${BASE}/jobs/${jobId}/pages/${pageNumber}/png`;
}

export async function fetchPageExtracted(jobId, pageNumber) {
  const res = await fetch(`${BASE}/jobs/${jobId}/pages/${pageNumber}/extracted`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

export async function fetchPageOcr(jobId, pageNumber) {
  const res = await fetch(`${BASE}/jobs/${jobId}/pages/${pageNumber}/ocr`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

export async function updatePageItem(jobId, pageNumber, payload) {
  const res = await fetch(`${BASE}/jobs/${jobId}/pages/${pageNumber}/item`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}
