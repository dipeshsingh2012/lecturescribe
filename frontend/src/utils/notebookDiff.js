import { computeLineDiff, summarizeDiffStats } from './lineDiff';

function cellSourceToString(cell) {
  const src = cell?.source;
  if (Array.isArray(src)) return src.join('');
  return String(src || '');
}

function lineSimilarity(a, b) {
  const aLines = new Set(a.split('\n').map((s) => s.trim()).filter(Boolean));
  const bLines = new Set(b.split('\n').map((s) => s.trim()).filter(Boolean));
  if (aLines.size === 0 && bLines.size === 0) return 1;
  if (aLines.size === 0 || bLines.size === 0) return 0;
  let overlap = 0;
  for (const ln of aLines) {
    if (bLines.has(ln)) overlap += 1;
  }
  return overlap / Math.max(aLines.size, bLines.size);
}

/**
 * Compute Git-style cell-level diff between two notebook cell arrays.
 * Matches by stable cell.id first, then falls back to exact source and high-similarity matching
 * so regenerated cell IDs still produce meaningful red/green line diffs.
 */
export function computeNotebookCellDiff(beforeCells = [], afterCells = []) {
  const before = Array.isArray(beforeCells) ? beforeCells : [];
  const after = Array.isArray(afterCells) ? afterCells : [];

  const matchedBeforeIdx = new Set();
  const matchedAfterToBefore = new Map();

  // Pass 1: Match by stable cell.id
  const beforeById = new Map();
  before.forEach((c, idx) => {
    const id = String(c?.id || '').trim();
    if (id && !beforeById.has(id)) beforeById.set(id, idx);
  });
  after.forEach((c, aIdx) => {
    const id = String(c?.id || '').trim();
    if (id && beforeById.has(id)) {
      const bIdx = beforeById.get(id);
      if (!matchedBeforeIdx.has(bIdx)) {
        matchedBeforeIdx.add(bIdx);
        matchedAfterToBefore.set(aIdx, bIdx);
      }
    }
  });

  // Pass 2: Match remaining cells by exact (cell_type + source)
  after.forEach((c, aIdx) => {
    if (matchedAfterToBefore.has(aIdx)) return;
    const aSrc = cellSourceToString(c);
    const aType = c?.cell_type === 'code' ? 'code' : 'markdown';
    for (let bIdx = 0; bIdx < before.length; bIdx += 1) {
      if (matchedBeforeIdx.has(bIdx)) continue;
      const bType = before[bIdx]?.cell_type === 'code' ? 'code' : 'markdown';
      if (bType === aType && cellSourceToString(before[bIdx]) === aSrc) {
        matchedBeforeIdx.add(bIdx);
        matchedAfterToBefore.set(aIdx, bIdx);
        break;
      }
    }
  });

  // Pass 3: Match remaining cells by line similarity (>= 0.45) for edited cells with new IDs
  after.forEach((c, aIdx) => {
    if (matchedAfterToBefore.has(aIdx)) return;
    const aSrc = cellSourceToString(c);
    const aType = c?.cell_type === 'code' ? 'code' : 'markdown';
    let bestIdx = -1;
    let bestScore = 0.45;
    for (let bIdx = 0; bIdx < before.length; bIdx += 1) {
      if (matchedBeforeIdx.has(bIdx)) continue;
      const bType = before[bIdx]?.cell_type === 'code' ? 'code' : 'markdown';
      if (bType !== aType) continue;
      const score = lineSimilarity(cellSourceToString(before[bIdx]), aSrc);
      if (score >= bestScore) {
        bestScore = score;
        bestIdx = bIdx;
      }
    }
    if (bestIdx !== -1) {
      matchedBeforeIdx.add(bestIdx);
      matchedAfterToBefore.set(aIdx, bestIdx);
    }
  });

  const cellChangesById = {};
  let addedCount = 0;
  let modifiedCount = 0;
  let totalAddedLines = 0;
  let totalRemovedLines = 0;

  after.forEach((c, aIdx) => {
    const cid = String(c?.id || `idx_${aIdx}`);
    const newSource = cellSourceToString(c);
    if (!matchedAfterToBefore.has(aIdx)) {
      const stats = summarizeDiffStats(computeLineDiff('', newSource));
      cellChangesById[cid] = {
        status: 'added',
        cellId: cid,
        oldSource: '',
        newSource,
        addedLines: stats.added,
        removedLines: 0,
      };
      addedCount += 1;
      totalAddedLines += stats.added;
      return;
    }
    const bIdx = matchedAfterToBefore.get(aIdx);
    const oldSource = cellSourceToString(before[bIdx]);
    if (oldSource !== newSource) {
      const stats = summarizeDiffStats(computeLineDiff(oldSource, newSource));
      cellChangesById[cid] = {
        status: 'modified',
        cellId: cid,
        oldSource,
        newSource,
        addedLines: stats.added,
        removedLines: stats.removed,
      };
      modifiedCount += 1;
      totalAddedLines += stats.added;
      totalRemovedLines += stats.removed;
    }
  });

  const removedCells = [];
  before.forEach((c, bIdx) => {
    if (matchedBeforeIdx.has(bIdx)) return;
    const oldSource = cellSourceToString(c);
    const stats = summarizeDiffStats(computeLineDiff(oldSource, ''));
    removedCells.push({
      cell: c,
      cellId: String(c?.id || `removed_${bIdx}`),
      originalIndex: bIdx,
      oldSource,
      removedLines: stats.removed,
    });
    totalRemovedLines += stats.removed;
  });

  const removedCount = removedCells.length;
  return {
    cellChangesById,
    removedCells,
    summary: {
      addedCount,
      modifiedCount,
      removedCount,
      totalAddedLines,
      totalRemovedLines,
      hasChanges: addedCount > 0 || modifiedCount > 0 || removedCount > 0,
    },
  };
}

const PENDING_DIFF_PREFIX = 'lecturescribe_nb_pending_diff:';

function stripHeavyOutputs(cells) {
  if (!Array.isArray(cells)) return null;
  return cells.map((c) => ({
    id: c?.id,
    cell_type: c?.cell_type === 'code' ? 'code' : 'markdown',
    source: cellSourceToString(c),
    execution_count: c?.execution_count ?? null,
    outputs: [],
    metadata: c?.metadata || {},
  }));
}

export function loadPendingDiffFromStorage(sessionId) {
  if (!sessionId || typeof localStorage === 'undefined') return null;
  try {
    const raw = localStorage.getItem(`${PENDING_DIFF_PREFIX}${sessionId}`);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed?.pendingDiff?.summary?.hasChanges) return null;
    return {
      pendingDiff: parsed.pendingDiff,
      preAgentCells: Array.isArray(parsed.preAgentCells) ? parsed.preAgentCells : null,
    };
  } catch {
    return null;
  }
}

export function savePendingDiffToStorage(sessionId, pendingDiff, preAgentCells = null) {
  if (!sessionId || typeof localStorage === 'undefined') return;
  const key = `${PENDING_DIFF_PREFIX}${sessionId}`;
  if (!pendingDiff?.summary?.hasChanges) {
    try {
      localStorage.removeItem(key);
    } catch {}
    return;
  }
  const lightPre = stripHeavyOutputs(preAgentCells);
  const lightRemoved = Array.isArray(pendingDiff.removedCells)
    ? pendingDiff.removedCells.map((r) => ({
      ...r,
      cell: r.cell ? stripHeavyOutputs([r.cell])[0] : r.cell,
    }))
    : [];
  const payload = {
    pendingDiff: { ...pendingDiff, removedCells: lightRemoved },
    preAgentCells: lightPre,
  };
  try {
    localStorage.setItem(key, JSON.stringify(payload));
  } catch {
    try {
      localStorage.setItem(key, JSON.stringify({ pendingDiff: payload.pendingDiff, preAgentCells: null }));
    } catch {}
  }
}

export function clearPendingDiffFromStorage(sessionId) {
  if (!sessionId || typeof localStorage === 'undefined') return;
  try {
    localStorage.removeItem(`${PENDING_DIFF_PREFIX}${sessionId}`);
  } catch {}
}
