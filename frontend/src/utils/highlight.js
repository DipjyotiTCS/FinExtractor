/**
 * Highlighting utilities.
 *
 * Matches extracted row labels against OCR word bounding boxes
 * to produce overlay rectangles on the original PDF page image.
 *
 * Key behaviors:
 * - STARTS WITH match — "Liabilities" matches lines starting with "Liabilities",
 *   but not "Non-current liabilities" or "Financial liabilities".
 * - Highlights span the FULL DOCUMENT WIDTH (x=0, width=imageWidth) with y/height
 *   from the matched line. This gives a clean horizontal band highlight.
 */

function stripDiacritics(s) {
  try {
    return String(s).normalize('NFKD').replace(/[\u0300-\u036f]/g, '');
  } catch (_) {
    return String(s);
  }
}

function normalizeText(s) {
  if (!s) return '';
  return stripDiacritics(String(s))
    .toLowerCase()
    .replace(/[^a-z0-9\s]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

function tokenize(s) {
  const n = normalizeText(s);
  return n ? n.split(' ').filter(Boolean) : [];
}

function unionBox(boxes) {
  if (!boxes.length) return null;
  const x1 = Math.min(...boxes.map(b => b.x));
  const y1 = Math.min(...boxes.map(b => b.y));
  const x2 = Math.max(...boxes.map(b => b.x + b.width));
  const y2 = Math.max(...boxes.map(b => b.y + b.height));
  return { x: x1, y: y1, width: x2 - x1, height: y2 - y1 };
}

/**
 * Normalize OCR word to have x, y, width, height from bbox array.
 */
export function normalizeWord(w) {
  if (!w) return w;
  if (Array.isArray(w.bbox) && w.bbox.length === 4) {
    const [x1, y1, x2, y2] = w.bbox.map(Number);
    return { ...w, x: x1, y: y1, width: Math.max(0, x2 - x1), height: Math.max(0, y2 - y1) };
  }
  return w;
}

/**
 * Group OCR words into lines based on vertical proximity.
 */
function groupWordsIntoLines(words) {
  if (!words.length) return [];
  const sorted = [...words].sort(
    (a, b) => (a.y + a.height / 2) - (b.y + b.height / 2) || a.x - b.x
  );

  const lines = [];
  const yTol = 10;

  for (const w of sorted) {
    const cy = w.y + w.height / 2;
    let best = null;
    for (const ln of lines) {
      const tol = Math.max(yTol, ln.avgH * 0.9);
      if (Math.abs(cy - ln.cy) <= tol) { best = ln; break; }
    }
    if (!best) {
      best = { words: [], cy, avgH: w.height || 10 };
      lines.push(best);
    }
    best.words.push(w);
    const n = best.words.length;
    best.cy = (best.cy * (n - 1) + cy) / n;
    best.avgH = (best.avgH * (n - 1) + (w.height || best.avgH)) / n;
  }

  return lines.map(ln => {
    const ws = ln.words.sort((a, b) => a.x - b.x);
    const boxes = ws.map(w => ({ x: w.x, y: w.y, width: w.width, height: w.height }));
    const bbox = unionBox(boxes);
    return {
      bbox,
      text: ws.map(w => w.text || '').join(' '),
      cy: ln.cy,
      words: ws,
    };
  });
}

/**
 * Create a full-width highlight band from a line bbox.
 * x is set to 0, width is set to imageWidth, y and height come from the line.
 */
function makeFullWidthBand(lineBbox, imageWidth) {
  if (!lineBbox) return null;
  const pad = Math.max(2, lineBbox.height * 0.15);
  return {
    x: 0,
    y: lineBbox.y - pad,
    width: imageWidth,
    height: lineBbox.height + pad * 2,
  };
}

/**
 * Find bounding boxes for a text phrase in OCR words.
 * Returns array of full-width bbox objects — one for EACH matching line.
 *
 * Matching uses STARTS WITH:
 * - The OCR line must START WITH the target phrase (followed by space/number/end).
 * - "Liabilities" matches "Liabilities" or "Liabilities 10,857 9,026"
 *   but NOT "Non-current liabilities" or "Financial liabilities".
 * - For duplicate items (same label appearing twice), all matching lines are returned.
 */
export function findHighlightBoxes(phrase, ocrWords, ocrImageSize) {
  const words = (ocrWords || []).map(normalizeWord).filter(w => w && w.text);
  if (!phrase || !words.length) return [];

  // Strip "(2)", "(3)" duplicate suffix before matching
  const cleanPhrase = phrase.replace(/\s*\(\d+\)\s*$/, '').trim();
  if (!cleanPhrase) return [];

  const targetNorm = normalizeText(cleanPhrase);
  if (!targetNorm) return [];

  const imageWidth = ocrImageSize?.width || Math.max(...words.map(w => (w.x || 0) + (w.width || 0)), 0);
  const lines = groupWordsIntoLines(words);
  const matches = [];

  // STARTS WITH match: line text must start with the target phrase
  for (const ln of lines) {
    const lnNorm = normalizeText(ln.text);
    if (!lnNorm) continue;

    if (lnNorm === targetNorm || lnNorm.startsWith(targetNorm + ' ')) {
      const band = makeFullWidthBand(ln.bbox, imageWidth);
      if (band) matches.push(band);
    }
  }

  return matches;
}
