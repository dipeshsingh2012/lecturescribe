/**
 * Shared link category metadata, domain formatting, provenance labeling, and
 * grouping/filtering helpers reused by CourseLibrary and LectureResourcesShelf.
 */

export const LINK_CATEGORY_ORDER = [
  'paper',
  'journal',
  'notebook',
  'repo',
  'dataset',
  'tool',
  'video',
  'guideline',
  'docs',
  'portal'
];

export const LINK_CATEGORY_META = {
  paper: {
    key: 'paper',
    label: 'Paper / DOI',
    groupLabel: 'Papers & Preprints',
    bg: 'rgba(99, 102, 241, 0.14)',
    color: '#6366f1',
    border: 'rgba(99, 102, 241, 0.3)'
  },
  journal: {
    key: 'journal',
    label: 'Journal',
    groupLabel: 'Journals & Publishers',
    bg: 'rgba(168, 85, 247, 0.14)',
    color: '#a855f7',
    border: 'rgba(168, 85, 247, 0.3)'
  },
  notebook: {
    key: 'notebook',
    label: 'Notebook',
    groupLabel: 'Interactive Notebooks & Demos',
    bg: 'rgba(249, 115, 22, 0.14)',
    color: '#f97316',
    border: 'rgba(249, 115, 22, 0.3)'
  },
  repo: {
    key: 'repo',
    label: 'Code & Repo',
    groupLabel: 'Code & Repositories',
    bg: 'rgba(14, 165, 233, 0.14)',
    color: '#0284c7',
    border: 'rgba(14, 165, 233, 0.3)'
  },
  dataset: {
    key: 'dataset',
    label: 'Dataset',
    groupLabel: 'Datasets & Benchmarks',
    bg: 'rgba(16, 185, 129, 0.14)',
    color: '#10b981',
    border: 'rgba(16, 185, 129, 0.3)'
  },
  tool: {
    key: 'tool',
    label: 'Tool',
    groupLabel: 'AI Tools & Demos',
    bg: 'rgba(236, 72, 153, 0.14)',
    color: '#db2777',
    border: 'rgba(236, 72, 153, 0.3)'
  },
  video: {
    key: 'video',
    label: 'Video',
    groupLabel: 'Videos & Talks',
    bg: 'rgba(239, 68, 68, 0.14)',
    color: '#ef4444',
    border: 'rgba(239, 68, 68, 0.3)'
  },
  guideline: {
    key: 'guideline',
    label: 'Guideline',
    groupLabel: 'Clinical & Regulatory Guidelines',
    bg: 'rgba(245, 158, 11, 0.14)',
    color: '#d97706',
    border: 'rgba(245, 158, 11, 0.3)'
  },
  docs: {
    key: 'docs',
    label: 'Docs',
    groupLabel: 'Documentation & Tutorials',
    bg: 'rgba(20, 184, 166, 0.14)',
    color: '#0d9488',
    border: 'rgba(20, 184, 166, 0.3)'
  },
  portal: {
    key: 'portal',
    label: 'Research Portal',
    groupLabel: 'Research Portals & Websites',
    bg: 'rgba(59, 130, 246, 0.14)',
    color: '#3b82f6',
    border: 'rgba(59, 130, 246, 0.3)'
  }
};

export function normalizeLinkType(linkType) {
  const key = String(linkType || 'portal').trim().toLowerCase();
  return LINK_CATEGORY_META[key] ? key : 'portal';
}

export function getLinkTypeMeta(linkType) {
  return LINK_CATEGORY_META[normalizeLinkType(linkType)];
}

export function getCleanDomain(rawUrl) {
  try {
    return new URL(rawUrl).hostname.replace(/^www\./, '');
  } catch {
    return rawUrl || '';
  }
}

export function isSlideSourceLink(link) {
  const sourceType = String(link?.source_type || '').toLowerCase();
  const timestamp = String(link?.source_timestamp || '');
  return sourceType.startsWith('slide_') || /^slide\s+\d+/i.test(timestamp);
}

export function formatLinkProvenance(link) {
  const title = String(link?.source_lecture_title || '').trim();
  const ts = String(link?.source_timestamp || '').trim();
  if (isSlideSourceLink(link)) {
    if (title && ts) return `${title} · ${ts}`;
    return title || ts || 'Course Slides';
  }
  if (title && ts) return `${title} @ ${ts}`;
  return title || (ts ? `@ ${ts}` : '');
}

export function countLinksByCategory(links = []) {
  const counts = { all: links.length };
  for (const key of LINK_CATEGORY_ORDER) {
    counts[key] = 0;
  }
  for (const item of links) {
    const key = normalizeLinkType(item?.link_type);
    counts[key] = (counts[key] || 0) + 1;
  }
  return counts;
}

export function filterAndGroupLinks(
  links = [],
  { categoryFilter = 'all', searchQuery = '', groupBy = 'category' } = {}
) {
  const normalizedQuery = String(searchQuery || '').trim().toLowerCase();
  const filtered = links.filter((item) => {
    if (categoryFilter !== 'all' && normalizeLinkType(item?.link_type) !== categoryFilter) {
      return false;
    }
    if (!normalizedQuery) return true;
    const haystack = [
      item?.name,
      item?.url,
      item?.description,
      item?.source_lecture_title,
      item?.source_timestamp,
      getCleanDomain(item?.url)
    ]
      .filter(Boolean)
      .join(' ')
      .toLowerCase();
    return haystack.includes(normalizedQuery);
  });

  if (groupBy === 'flat') {
    return filtered.length > 0
      ? [{ key: 'all', label: 'All Links', meta: null, items: filtered }]
      : [];
  }

  if (groupBy === 'source') {
    const bySource = new Map();
    for (const item of filtered) {
      const sourceLabel = String(item?.source_lecture_title || '').trim() || 'Course Slides';
      if (!bySource.has(sourceLabel)) {
        bySource.set(sourceLabel, []);
      }
      bySource.get(sourceLabel).push(item);
    }
    return Array.from(bySource.entries()).map(([label, items]) => ({
      key: `source:${label}`,
      label,
      meta: null,
      items
    }));
  }

  // Default: group by canonical category order
  const byCategory = new Map();
  for (const item of filtered) {
    const catKey = normalizeLinkType(item?.link_type);
    if (!byCategory.has(catKey)) {
      byCategory.set(catKey, []);
    }
    byCategory.get(catKey).push(item);
  }

  return LINK_CATEGORY_ORDER.filter((key) => byCategory.has(key)).map((key) => ({
    key,
    label: LINK_CATEGORY_META[key].groupLabel,
    meta: LINK_CATEGORY_META[key],
    items: byCategory.get(key)
  }));
}
