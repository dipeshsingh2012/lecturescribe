import { useState, useEffect, useRef, useMemo } from 'react';
import { API_BASE } from '../utils/constants';
import { normalizeCourseSlug, getCourseTabFromPath, VALID_COURSE_TABS } from '../utils/routing';

export function useResources(activeVideoId, selectedCourse, googleUser) {
  const [rawLectureResources, setRawLectureResources] = useState([]);
  const [lectureResourcesLoading, setLectureResourcesLoading] = useState(false);
  const [courseResources, setCourseResources] = useState([]);
  const [courseResourcesLoading, setCourseResourcesLoading] = useState(false);
  const [courseReadings, setCourseReadings] = useState([]);
  const [courseReadingsLoading, setCourseReadingsLoading] = useState(false);
  const [isExtractingReadings, setIsExtractingReadings] = useState(false);

  const [courseViewTab, setCourseViewTabState] = useState(() => getCourseTabFromPath());

  const setCourseViewTab = (tab) => {
    const validTab = tab && VALID_COURSE_TABS.has(tab) ? tab : 'lectures';
    setCourseViewTabState(validTab);
    if (typeof window !== 'undefined') {
      try {
        const url = new URL(window.location.href);
        if (validTab && validTab !== 'lectures') {
          url.searchParams.set('tab', validTab);
        } else {
          url.searchParams.delete('tab');
        }
        if (validTab !== 'assignments') {
          url.searchParams.delete('notebook');
          url.searchParams.delete('studio');
        }
        if (validTab !== 'quiz') {
          url.searchParams.delete('quiz');
          url.searchParams.delete('mode');
        }
        window.history.replaceState({}, '', url.pathname + (url.search || ''));
      } catch (e) {
        console.warn("Course tab URL update warning:", e);
      }
    }
  };

  const prevCourseSlugRef = useRef(selectedCourse ? normalizeCourseSlug(selectedCourse) : null);

  // When moving between courses (or navigating to/from hub), sync course tab to URL or reset to default 'lectures'
  useEffect(() => {
    const currentCourseSlug = selectedCourse ? normalizeCourseSlug(selectedCourse) : null;
    if (prevCourseSlugRef.current !== currentCourseSlug) {
      prevCourseSlugRef.current = currentCourseSlug;
      setCourseViewTabState(getCourseTabFromPath());
    }
  }, [selectedCourse]);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const handlePopState = () => {
      try {
        setCourseViewTabState(getCourseTabFromPath());
      } catch {}
    };
    window.addEventListener('popstate', handlePopState);
    return () => window.removeEventListener('popstate', handlePopState);
  }, []);

  const [uploadModalOpen, setUploadModalOpen] = useState(false);
  const [uploadTarget, setUploadTarget] = useState({ courseName: '', videoId: null });
  const [uploadMode, setUploadMode] = useState('file'); // 'file' | 'link'
  const [uploadFile, setUploadFile] = useState(null);
  const [uploadFiles, setUploadFiles] = useState([]);
  const [uploadProgress, setUploadProgress] = useState('');
  const [uploadTitle, setUploadTitle] = useState('');
  const [uploadLinkUrl, setUploadLinkUrl] = useState('');
  const [isUploading, setIsUploading] = useState(false);
  const [uploadError, setUploadError] = useState('');

  const removeUploadFile = (index) => {
    setUploadFiles(prev => {
      const updated = prev.filter((_, i) => i !== index);
      setUploadFile(updated[0] || null);
      return updated;
    });
  };

  const lastLectureFetchKeyRef = useRef('');
  const inFlightLectureRef = useRef('');

  const fetchLectureResources = async (videoId, courseName) => {
    if (!videoId) {
      setRawLectureResources([]);
      return;
    }
    const courseSlug = normalizeCourseSlug(courseName);
    const fetchKey = `${videoId}::${courseSlug}`;
    if (inFlightLectureRef.current === fetchKey) return;
    inFlightLectureRef.current = fetchKey;
    setLectureResourcesLoading(true);
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 6000);
    try {
      const courseQuery = courseName ? `?course_name=${encodeURIComponent(courseName)}` : '';
      const res = await fetch(`${API_BASE}/api/lecture/${encodeURIComponent(videoId)}/resources${courseQuery}`, {
        signal: controller.signal
      });
      clearTimeout(timeoutId);
      if (res?.ok) {
        const data = await res.json();
        setRawLectureResources(data.resources || []);
      }
    } catch (err) {
      console.warn("Failed to load lecture resources:", err);
    } finally {
      clearTimeout(timeoutId);
      if (inFlightLectureRef.current === fetchKey) {
        inFlightLectureRef.current = '';
      }
      setLectureResourcesLoading(false);
    }
  };

  useEffect(() => {
    if (activeVideoId) {
      const courseSlug = normalizeCourseSlug(selectedCourse);
      const fetchKey = `${activeVideoId}::${courseSlug}`;
      if (lastLectureFetchKeyRef.current === fetchKey) return;
      lastLectureFetchKeyRef.current = fetchKey;
      fetchLectureResources(activeVideoId, selectedCourse);
    } else {
      lastLectureFetchKeyRef.current = '';
      setRawLectureResources([]);
    }
  }, [activeVideoId, selectedCourse]);

  const lectureResources = useMemo(() => {
    const map = new Map();
    (rawLectureResources || []).forEach(r => {
      if (r && r.id) map.set(r.id, r);
    });
    (courseResources || []).forEach(r => {
      if (r && r.id) {
        const vid = r.video_id;
        const isCourseWide = !vid || vid === 'null' || String(vid).trim() === '';
        if (isCourseWide && !map.has(r.id)) {
          map.set(r.id, r);
        }
      }
    });
    return Array.from(map.values());
  }, [rawLectureResources, courseResources]);

  const inFlightCourseResourcesRef = useRef('');
  const inFlightCourseReadingsRef = useRef('');

  const fetchCourseResources = async (courseName) => {
    if (!courseName) {
      setCourseResources([]);
      return;
    }
    const slug = normalizeCourseSlug(courseName) || courseName;
    if (inFlightCourseResourcesRef.current === slug) return;
    inFlightCourseResourcesRef.current = slug;
    setCourseResourcesLoading(true);
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 6000);
    try {
      const res = await fetch(`${API_BASE}/api/course/${encodeURIComponent(slug)}/resources`, {
        signal: controller.signal
      });
      clearTimeout(timeoutId);
      if (res?.ok) {
        const data = await res.json();
        setCourseResources(data.resources || []);
      }
    } catch (err) {
      console.warn("Failed to load course resources:", err);
    } finally {
      clearTimeout(timeoutId);
      if (inFlightCourseResourcesRef.current === slug) {
        inFlightCourseResourcesRef.current = '';
      }
      setCourseResourcesLoading(false);
    }
  };

  const fetchCourseReadings = async (courseName) => {
    if (!courseName) {
      setCourseReadings([]);
      return;
    }
    const slug = normalizeCourseSlug(courseName) || courseName;
    if (inFlightCourseReadingsRef.current === slug) return;
    inFlightCourseReadingsRef.current = slug;
    setCourseReadingsLoading(true);
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 6000);
    try {
      const res = await fetch(`${API_BASE}/api/course/${encodeURIComponent(slug)}/readings`, {
        signal: controller.signal
      });
      clearTimeout(timeoutId);
      if (res?.ok) {
        const data = await res.json();
        setCourseReadings(data.readings || []);
      }
    } catch (err) {
      console.warn("Failed to load course readings:", err);
    } finally {
      clearTimeout(timeoutId);
      if (inFlightCourseReadingsRef.current === slug) {
        inFlightCourseReadingsRef.current = '';
      }
      setCourseReadingsLoading(false);
    }
  };

  const triggerExtractReadings = async (courseName, regenerate = false) => {
    const cname = courseName || selectedCourse;
    if (!cname) return { status: "error", error: "Course name required" };
    const slug = normalizeCourseSlug(cname) || cname;
    setIsExtractingReadings(true);
    const t0 = performance.now();
    try {
      const url = `${API_BASE}/api/course/${encodeURIComponent(slug)}/extract-readings${regenerate ? '?regenerate=true' : ''}`;
      const res = await fetch(url, {
        method: 'POST'
      });
      if (res.ok) {
        const data = await res.json();
        const elapsedMs = data.response_time_ms ?? Math.max(1, Math.round(performance.now() - t0));
        if (data.readings) {
          setCourseReadings(data.readings);
        }
        return { ...data, response_time_ms: elapsedMs };
      }
    } catch (err) {
      console.error("Failed to extract course readings:", err);
    } finally {
      setIsExtractingReadings(false);
    }
    return { status: "error" };
  };

  const handleRefreshReadingReader = async (readingId) => {
    if (!readingId) return null;
    try {
      const res = await fetch(`${API_BASE}/api/course/reading/${readingId}/reader?refresh=true`);
      if (res.ok) {
        const updated = await res.json();
        setCourseReadings(prev => prev.map(item => item.id === readingId ? { ...item, ...updated } : item));
        return updated;
      }
    } catch (err) {
      console.error("Failed to refresh reading reader:", err);
    }
    return null;
  };

  const handleDeleteCourseReading = async (readingId) => {
    if (!readingId) return;
    try {
      const res = await fetch(`${API_BASE}/api/course/reading/${readingId}`, {
        method: 'DELETE'
      });
      if (res.ok) {
        setCourseReadings(prev => prev.filter(r => r.id !== readingId));
      }
    } catch (err) {
      console.error("Failed to delete reading:", err);
    }
  };

  const searchReadingWeb = async (title, author = '', courseName = '') => {
    if (!title) return [];
    try {
      const cname = courseName || selectedCourse || '';
      const params = new URLSearchParams({ title, author, course_name: cname });
      const res = await fetch(`${API_BASE}/api/course/reading/search-web?${params.toString()}`);
      if (res.ok) {
        const data = await res.json();
        return data.results || [];
      }
    } catch (err) {
      console.error("Failed to search reading web:", err);
    }
    return [];
  };

  const searchLiterature = async (query, courseName = '', limit = 6) => {
    if (!query || !query.trim()) return [];
    try {
      const cname = (courseName || selectedCourse || '').trim();
      if (!cname) return [];
      const slug = normalizeCourseSlug(cname) || cname;
      const res = await fetch(`${API_BASE}/api/course/${encodeURIComponent(slug)}/search-literature`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query: query.trim(), limit })
      });
      if (res.ok) {
        const data = await res.json();
        return data.results || [];
      }
    } catch (err) {
      console.error("Failed to search academic literature:", err);
    }
    return [];
  };

  const addCourseReading = async (courseName, readingItem) => {
    if (!readingItem || !readingItem.title) return null;
    try {
      const cname = (courseName || selectedCourse || '').trim();
      if (!cname) return null;
      const slug = normalizeCourseSlug(cname) || cname;
      const res = await fetch(`${API_BASE}/api/course/${encodeURIComponent(slug)}/add-reading`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(readingItem)
      });
      if (res.ok) {
        const data = await res.json();
        if (data.readings) {
          setCourseReadings(data.readings);
        } else if (data.reading) {
          setCourseReadings(prev => [data.reading, ...prev]);
        }
        return data.reading || data;
      }
    } catch (err) {
      console.error("Failed to add course reading:", err);
    }
    return null;
  };


  const lastCourseSlugRef = useRef('');

  useEffect(() => {
    if (selectedCourse) {
      const slug = normalizeCourseSlug(selectedCourse);
      if (!slug || lastCourseSlugRef.current === slug) return;
      lastCourseSlugRef.current = slug;
      fetchCourseResources(selectedCourse);
      fetchCourseReadings(selectedCourse);
    } else {
      lastCourseSlugRef.current = '';
      setCourseResources([]);
      setCourseReadings([]);
    }
  }, [selectedCourse]);

  const openUploadModal = (target = { courseName: selectedCourse || '', videoId: activeVideoId || null }) => {
    setUploadTarget(target);
    setUploadFile(null);
    setUploadFiles([]);
    setUploadProgress('');
    setUploadTitle('');
    setUploadLinkUrl('');
    setUploadError('');
    setUploadMode('file');
    setUploadModalOpen(true);
  };

  const handleUploadResource = async (e) => {
    if (e && e.preventDefault) e.preventDefault();
    if (!googleUser?.email) {
      setUploadError("Please sign in with Google to upload resources.");
      return;
    }

    setIsUploading(true);
    setUploadError('');
    setUploadProgress('');

    try {
      const targetCourseName = (uploadTarget.courseName || selectedCourse || '').trim();
      if (!targetCourseName) {
        throw new Error("A course name is required to upload resources.");
      }

      if (uploadMode === 'file') {
        const filesToUpload = (uploadFiles && uploadFiles.length > 0)
          ? uploadFiles
          : (uploadFile ? [uploadFile] : []);

        if (filesToUpload.length === 0) {
          throw new Error("Please select at least one file to upload.");
        }

        const uploadedResources = [];
        const totalCount = filesToUpload.length;

        for (let i = 0; i < totalCount; i++) {
          const file = filesToUpload[i];
          if (totalCount > 1) {
            setUploadProgress(`Uploading ${i + 1} of ${totalCount}: ${file.name}...`);
          }

          const presignRes = await fetch(`${API_BASE}/api/resources/presign-upload`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              course_name: targetCourseName,
              video_id: uploadTarget.videoId || null,
              filename: file.name,
              content_type: file.type || 'application/octet-stream',
              user_email: googleUser.email
            })
          });

          if (!presignRes.ok) {
            const errData = await presignRes.json().catch(() => ({}));
            throw new Error(errData.detail || `Failed to get secure upload authorization for ${file.name}.`);
          }

          const presignData = await presignRes.json();

          const gcsRes = await fetch(presignData.signed_url, {
            method: 'PUT',
            headers: {
              'Content-Type': file.type || 'application/octet-stream'
            },
            body: file
          });

          if (!gcsRes.ok) {
            throw new Error(`Cloud storage upload failed for ${file.name} (HTTP ${gcsRes.status}).`);
          }

          const resourceTitle = (totalCount === 1 && uploadTitle.trim())
            ? uploadTitle.trim()
            : file.name.replace(/\.[^/.]+$/, '');

          const confirmRes = await fetch(`${API_BASE}/api/resources/confirm-upload`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              course_name: targetCourseName,
              video_id: uploadTarget.videoId || null,
              title: resourceTitle,
              filename: file.name,
              blob_name: presignData.blob_name,
              file_type: file.name.split('.').pop()?.toLowerCase() || 'file',
              file_size_bytes: file.size,
              user_email: googleUser.email
            })
          });

          if (!confirmRes.ok) {
            const errData = await confirmRes.json().catch(() => ({}));
            throw new Error(errData.detail || `Failed to record uploaded resource ${file.name}.`);
          }

          const confirmed = await confirmRes.json();
          if (confirmed.resource) {
            uploadedResources.push(confirmed.resource);
          }
        }

        setRawLectureResources(prev => [...uploadedResources, ...prev]);
        setCourseResources(prev => [...uploadedResources, ...prev]);
        setUploadModalOpen(false);

      } else {
        if (!uploadLinkUrl.trim()) {
          throw new Error("Please enter a valid URL.");
        }

        const linkRes = await fetch(`${API_BASE}/api/resources/link`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            course_name: targetCourseName,
            video_id: uploadTarget.videoId || null,
            title: uploadTitle.trim() || uploadLinkUrl,
            link_url: uploadLinkUrl.trim(),
            user_email: googleUser.email
          })
        });

        if (!linkRes.ok) {
          const errData = await linkRes.json().catch(() => ({}));
          throw new Error(errData.detail || "Failed to save resource link.");
        }

        const linkData = await linkRes.json();
        setRawLectureResources(prev => [linkData.resource, ...prev]);
        setCourseResources(prev => [linkData.resource, ...prev]);
        setUploadModalOpen(false);
      }
    } catch (err) {
      console.error("Resource upload error:", err);
      setUploadError(err.message || "Failed to upload resource.");
    } finally {
      setIsUploading(false);
    }
  };

  const handleDeleteResource = async (resourceId, videoId, courseName) => {
    if (!googleUser?.email) return;
    if (!window.confirm("Are you sure you want to delete this resource?")) return;

    try {
      const res = await fetch(`${API_BASE}/api/resources/${resourceId}?user_email=${encodeURIComponent(googleUser.email)}`, {
        method: 'DELETE'
      });
      if (res.ok) {
        setRawLectureResources(prev => prev.filter(r => r.id !== resourceId));
        setCourseResources(prev => prev.filter(r => r.id !== resourceId));
      } else {
        const errData = await res.json().catch(() => ({}));
        alert(errData.detail || "Failed to delete resource.");
      }
    } catch (err) {
      console.error("Error deleting resource:", err);
    }
  };

  const handleRenameResource = async (resourceId, newTitle) => {
    if (!resourceId || !newTitle || !newTitle.trim()) return false;
    const cleanTitle = newTitle.trim();
    try {
      const res = await fetch(`${API_BASE}/api/resources/${resourceId}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title: cleanTitle,
          user_email: googleUser?.email || ''
        })
      });
      if (res.ok) {
        const data = await res.json();
        const updatedTitle = data.resource?.title || cleanTitle;
        setRawLectureResources(prev => prev.map(r => r.id === resourceId ? { ...r, title: updatedTitle } : r));
        setCourseResources(prev => prev.map(r => r.id === resourceId ? { ...r, title: updatedTitle } : r));
        return true;
      } else {
        const errData = await res.json().catch(() => ({}));
        alert(errData.detail || "Failed to rename resource.");
      }
    } catch (err) {
      console.error("Error renaming resource:", err);
    }
    return false;
  };

  const [previewResource, setPreviewResource] = useState(null);

  const openPreviewModal = (resource) => {
    if (!resource) return;
    const resCopy = {
      ...resource,
      view_url: resource.view_url || resource.file_url || resource.download_url || '',
      download_url: resource.download_url || resource.view_url || resource.file_url || ''
    };
    const ft = (resCopy.file_type || resCopy.filename?.split('.').pop() || '').toLowerCase();
    if (ft === 'link' || ft === 'gdrive' || ft === 'drive' || ft === 'url') {
      const targetUrl = resCopy.view_url || resCopy.download_url;
      if (targetUrl) {
        window.open(targetUrl, '_blank', 'noopener,noreferrer');
      }
      return;
    }
    setPreviewResource(resCopy);
  };

  const closePreviewModal = () => {
    setPreviewResource(null);
  };

  return {
    lectureResources,
    setLectureResources: setRawLectureResources,
    lectureResourcesLoading,
    courseResources,
    setCourseResources,
    courseResourcesLoading,
    courseReadings,
    setCourseReadings,
    courseReadingsLoading,
    isExtractingReadings,
    fetchCourseReadings,
    triggerExtractReadings,
    handleRefreshReadingReader,
    handleDeleteCourseReading,
    searchReadingWeb,
    searchLiterature,
    addCourseReading,
    courseViewTab,
    setCourseViewTab,
    uploadModalOpen,
    setUploadModalOpen,
    uploadTarget,
    uploadMode,
    setUploadMode,
    uploadFile,
    setUploadFile,
    uploadFiles,
    setUploadFiles,
    uploadProgress,
    setUploadProgress,
    removeUploadFile,
    uploadTitle,
    setUploadTitle,
    uploadLinkUrl,
    setUploadLinkUrl,
    isUploading,
    uploadError,
    setUploadError,
    openUploadModal,
    handleUploadResource,
    handleDeleteResource,
    handleRenameResource,
    previewResource,
    setPreviewResource,
    openPreviewModal,
    closePreviewModal
  };
}
