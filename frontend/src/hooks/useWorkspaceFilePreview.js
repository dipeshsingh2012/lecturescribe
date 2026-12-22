import { useEffect, useState } from 'react';
import { getAuthHeaders } from '../utils/authHeaders';

/**
 * Download any auth-protected file URL using authenticated fetch + Blob download.
 */
export async function downloadAuthenticatedUrl(url, filename = 'download') {
  if (!url) return;
  const res = await fetch(url, { headers: getAuthHeaders() });
  if (!res.ok) {
    const errBody = await res.json().catch(() => ({}));
    throw new Error(errBody.detail || `Failed to download ${filename} (HTTP ${res.status})`);
  }
  const blob = await res.blob();
  const objUrl = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = objUrl;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(objUrl), 1000);
}

/**
 * Download a workspace file using authenticated fetch (supports Bearer token auth).
 */
export async function downloadWorkspaceFile(baseStudioUrl, filename) {
  if (!baseStudioUrl || !filename) return;
  const url = `${baseStudioUrl}/files/${encodeURIComponent(filename)}`;
  return downloadAuthenticatedUrl(url, filename);
}

/**
 * Fetch structured preview metadata + optional authenticated Blob URL (for PDF/image)
 * for a workspace file in LectureScribe Notebook.
 */
export function useWorkspaceFilePreview(baseStudioUrl, filename) {
  const [preview, setPreview] = useState(null);
  const [blobUrl, setBlobUrl] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!baseStudioUrl || !filename) {
      setPreview(null);
      setBlobUrl(null);
      setLoading(false);
      setError(null);
      return undefined;
    }

    const controller = new AbortController();
    let createdBlobUrl = null;
    let active = true;

    const loadPreview = async () => {
      setLoading(true);
      setError(null);
      setPreview(null);
      setBlobUrl(null);
      try {
        const previewUrl = `${baseStudioUrl}/files/${encodeURIComponent(filename)}/preview`;
        const res = await fetch(previewUrl, {
          headers: getAuthHeaders(),
          signal: controller.signal,
        });
        if (!res.ok) {
          const errBody = await res.json().catch(() => ({}));
          throw new Error(errBody.detail || `Could not preview file (HTTP ${res.status})`);
        }
        const data = await res.json();
        if (!active) return;
        setPreview(data);

        if (data.kind === 'pdf' || data.kind === 'image') {
          const inlineUrl = `${baseStudioUrl}/files/${encodeURIComponent(filename)}?inline=true`;
          const binRes = await fetch(inlineUrl, {
            headers: getAuthHeaders(),
            signal: controller.signal,
          });
          if (binRes.ok && active) {
            const rawBlob = await binRes.blob();
            const typedBlob =
              data.kind === 'pdf' && rawBlob.type !== 'application/pdf'
                ? new Blob([rawBlob], { type: 'application/pdf' })
                : rawBlob;
            createdBlobUrl = URL.createObjectURL(typedBlob);
            setBlobUrl(createdBlobUrl);
          }
        }
      } catch (err) {
        if (err?.name !== 'AbortError' && active) {
          setError(err?.message || 'Failed to load file preview.');
        }
      } finally {
        if (active) setLoading(false);
      }
    };

    loadPreview();

    return () => {
      active = false;
      controller.abort();
      if (createdBlobUrl && typeof URL.revokeObjectURL === 'function') {
        URL.revokeObjectURL(createdBlobUrl);
      }
    };
  }, [baseStudioUrl, filename]);

  return { preview, blobUrl, loading, error };
}
