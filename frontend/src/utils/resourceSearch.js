/**
 * Multi-token, case-insensitive search helpers for course resources
 * (slides/files, readings, assignments/notebooks, and notes).
 */

export function tokenizeSearchQuery(query) {
  return String(query || '')
    .trim()
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean);
}

export function matchesSearchTokens(tokens, fields) {
  if (!tokens || tokens.length === 0) return true;
  const haystack = fields
    .filter((v) => v !== null && v !== undefined && v !== '')
    .map((v) => String(v).toLowerCase())
    .join(' ');
  return tokens.every((tok) => haystack.includes(tok));
}

export function filterCourseResources(resources = [], query = '', lectureTitleByVideoId = null) {
  const list = Array.isArray(resources) ? resources : [];
  const tokens = tokenizeSearchQuery(query);
  if (tokens.length === 0) return list;
  return list.filter((res) => {
    const linkedTitle = lectureTitleByVideoId && res?.video_id ? lectureTitleByVideoId.get(res.video_id) : '';
    return matchesSearchTokens(tokens, [
      res?.title,
      res?.filename,
      res?.file_type,
      res?.course_name,
      linkedTitle
    ]);
  });
}

export function filterCourseReadings(readings = [], query = '') {
  const list = Array.isArray(readings) ? readings : [];
  const tokens = tokenizeSearchQuery(query);
  if (tokens.length === 0) return list;
  return list.filter((item) =>
    matchesSearchTokens(tokens, [
      item?.title,
      item?.author,
      item?.edition,
      item?.category,
      item?.reading_type,
      item?.source_context,
      item?.isbn
    ])
  );
}

export function isNotebookAssignment(asgn) {
  if (!asgn || typeof asgn !== 'object') return false;
  const mode = String(asgn.assignment_type || asgn.studio_mode || '').toLowerCase();
  if (mode === 'notebook' || mode === 'colab') return true;
  if (asgn.notebook_json || asgn.notebook_blob_name) return true;
  return String(asgn.assignment_id || '').startsWith('asgn_studio_nb_');
}

export function filterCourseAssignments(assignments = [], query = '', typeFilter = 'all') {
  const list = Array.isArray(assignments) ? assignments : [];
  const tokens = tokenizeSearchQuery(query);
  const normType = String(typeFilter || 'all').toLowerCase();
  return list.filter((asgn) => {
    const isNb = isNotebookAssignment(asgn);
    if (normType === 'notebook' && !isNb) return false;
    if (normType === 'studio' && isNb) return false;
    if (tokens.length === 0) return true;
    return matchesSearchTokens(tokens, [
      asgn?.title,
      asgn?.source_filename,
      asgn?.status,
      asgn?.assignment_type,
      asgn?.problem_statement,
      asgn?.assignment_id,
      isNb ? 'notebook colab ipynb' : 'assignment studio draft pdf'
    ]);
  });
}

export function filterCourseNotes(notes = [], query = '') {
  const list = Array.isArray(notes) ? notes : [];
  const tokens = tokenizeSearchQuery(query);
  if (tokens.length === 0) return list;
  return list.filter((note) =>
    matchesSearchTokens(tokens, [
      note?.title,
      note?.note_id,
      note?.course_name,
      note?.user_email
    ])
  );
}
