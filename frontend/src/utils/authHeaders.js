/**
 * Shared security & auth helpers for Academic Assignment Copilot frontend requests.
 */

export function getAuthHeaders(extra = {}) {
  let token = '';
  try {
    token = localStorage.getItem('lecturescribe_session_token') || '';
  } catch {
    token = '';
  }
  return token
    ? { ...extra, Authorization: `Bearer ${token}` }
    : { ...extra };
}

/**
 * Validate that an external URL uses http: or https: (blocks javascript:/data: XSS).
 */
export function isSafeExternalUrl(url) {
  if (!url || typeof url !== 'string') return false;
  try {
    const parsed = new URL(url.trim(), window.location.origin);
    return parsed.protocol === 'http:' || parsed.protocol === 'https:';
  } catch {
    return false;
  }
}

/**
 * Restrictive DOMPurify config for Jupyter text/html outputs rendered in the main DOM.
 * Blocks global CSS injection (<style>, style attr) and phishing/active tags.
 */
export const SAFE_DOMPURIFY_CONFIG = {
  FORBID_TAGS: ['style', 'form', 'input', 'textarea', 'button', 'select', 'iframe', 'object', 'embed', 'svg', 'math', 'link'],
  FORBID_ATTR: ['style', 'onerror', 'onload', 'onclick', 'onmouseover', 'onfocus'],
};
