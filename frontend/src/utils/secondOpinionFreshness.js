function sourceToString(src) {
  if (Array.isArray(src)) return src.join('');
  return String(src || '');
}

/**
 * Deterministic FNV-1a 32-bit fingerprint matching backend _compute_notebook_signature.
 */
export function computeNotebookSignature(cells = []) {
  const safe = Array.isArray(cells) ? cells.filter((c) => c && typeof c === 'object') : [];
  let h = 0x811c9dc5;
  for (const c of safe) {
    const cid = String(c.id || '').trim();
    const ctype = c.cell_type === 'code' ? 'code' : 'markdown';
    const src = sourceToString(c.source).trim();
    const chunk = `${cid}|${ctype}|${src}\n`;
    for (let i = 0; i < chunk.length; i += 1) {
      h ^= chunk.charCodeAt(i);
      h = Math.imul(h, 0x01000193) >>> 0;
    }
  }
  return `${safe.length}:${h.toString(16).padStart(8, '0')}`;
}

export function evaluateAuditFreshness(report, currentCells = []) {
  const liveCells = Array.isArray(currentCells) ? currentCells.filter((c) => c && typeof c === 'object') : [];
  const liveCellIdSet = new Set(liveCells.map((c) => String(c.id || '').trim()).filter(Boolean));

  if (!report || liveCells.length === 0) {
    return { isStale: false, reason: '', missingCellIds: [], liveCellIdSet };
  }

  const referencedIds = new Set();
  for (const iss of Array.isArray(report.issues) ? report.issues : []) {
    if (iss?.cell_id) referencedIds.add(String(iss.cell_id).trim());
  }
  for (const chk of Array.isArray(report.rubric_checklist) ? report.rubric_checklist : []) {
    if (chk?.cell_id) referencedIds.add(String(chk.cell_id).trim());
  }
  const missingCellIds = [...referencedIds].filter((id) => liveCellIdSet.size > 0 && !liveCellIdSet.has(id));

  if (report.notebook_signature) {
    const liveSig = computeNotebookSignature(liveCells);
    if (report.notebook_signature !== liveSig) {
      const prevCount = typeof report.cell_count === 'number' ? report.cell_count : null;
      const reason = prevCount !== null && prevCount !== liveCells.length
        ? `Notebook changed since v${report.version ?? '?'} (${liveCells.length} cells now vs ${prevCount} when audited).`
        : `Notebook cells were edited since v${report.version ?? '?'}.`;
      return { isStale: true, reason, missingCellIds, liveCellIdSet };
    }
    return { isStale: false, reason: '', missingCellIds, liveCellIdSet };
  }

  // Legacy audits saved before notebook_signature existed
  if (typeof report.cell_count === 'number' && report.cell_count !== liveCells.length) {
    return {
      isStale: true,
      reason: `Notebook changed since v${report.version ?? '?'} (${liveCells.length} cells now vs ${report.cell_count} when audited).`,
      missingCellIds,
      liveCellIdSet,
    };
  }
  if (missingCellIds.length > 0) {
    return {
      isStale: true,
      reason: `${missingCellIds.length} cell(s) referenced in this audit no longer exist in the notebook.`,
      missingCellIds,
      liveCellIdSet,
    };
  }
  return { isStale: false, reason: '', missingCellIds: [], liveCellIdSet };
}
