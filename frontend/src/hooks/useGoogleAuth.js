import { useState, useRef, useEffect } from 'react';
import { API_BASE } from '../utils/constants';

export function useGoogleAuth(activeData, onUploadSuccess) {
  const [gdriveStatus, setGdriveStatus] = useState(null);
  const [gdriveJobId, setGdriveJobId] = useState(null);
  const [gdriveJob, setGdriveJob] = useState(null);
  const [gdriveUploading, setGdriveUploading] = useState(false);
  const [gdriveAccessToken, setGdriveAccessToken] = useState(() => {
    try {
      const token = localStorage.getItem('lecturescribe_gdrive_token') || '';
      const expiresAt = Number(localStorage.getItem('lecturescribe_gdrive_token_expires') || '0');
      if (expiresAt > 0 && Date.now() > expiresAt) {
        localStorage.removeItem('lecturescribe_gdrive_token');
        localStorage.removeItem('lecturescribe_gdrive_token_expires');
        return '';
      }
      return token;
    } catch {
      return '';
    }
  });

  const [googleUser, setGoogleUser] = useState(() => {
    try {
      const saved = localStorage.getItem('lecturescribe_google_user');
      return saved ? JSON.parse(saved) : null;
    } catch {
      return null;
    }
  });

  const [userRole, setUserRoleState] = useState(() => {
    try {
      const savedRole = localStorage.getItem('lecturescribe_user_role');
      if (savedRole === 'tutor' || savedRole === 'student') return savedRole;
      const savedUser = localStorage.getItem('lecturescribe_google_user');
      if (savedUser) {
        const parsed = JSON.parse(savedUser);
        if (parsed?.role === 'tutor' || parsed?.effective_role === 'tutor') return 'tutor';
        return 'student';
      }
      return 'guest';
    } catch {
      return 'guest';
    }
  });
  const [courseRoles, setCourseRoles] = useState({});
  const [sessionToken, setSessionToken] = useState(() => {
    try {
      const stored = localStorage.getItem('lecturescribe_session_token');
      if (stored) return stored;
    } catch {}
    try {
      return sessionStorage.getItem('lecturescribe_session_token') || '';
    } catch {
      return '';
    }
  });
  const sessionTokenRef = useRef(sessionToken);
  sessionTokenRef.current = sessionToken;

  const broadcastAuthTokenToExtension = (token) => {
    if (typeof window === 'undefined') return;
    try {
      window.dispatchEvent(new Event('lecturescribe:auth-token-updated'));
    } catch {}
    try {
      const origin = window.location?.origin;
      if (origin && origin !== 'null') {
        window.postMessage(
          { type: 'LECTURESCRIBE_AUTH_TOKEN', token: typeof token === 'string' ? token : '' },
          origin
        );
      }
    } catch {}
  };

  useEffect(() => {
    if (typeof window === 'undefined') return undefined;
    if (sessionToken) {
      broadcastAuthTokenToExtension(sessionToken);
    }
    const handleExtensionTokenRequest = (event) => {
      if (event.source !== window) return;
      if (event.origin !== window.location?.origin) return;
      if (event.data?.type !== 'LECTURESCRIBE_REQUEST_AUTH_TOKEN') return;
      broadcastAuthTokenToExtension(sessionTokenRef.current || '');
    };
    window.addEventListener('message', handleExtensionTokenRequest);
    return () => window.removeEventListener('message', handleExtensionTokenRequest);
  }, [sessionToken]);

  const persistSessionToken = (token) => {
    if (!token || typeof token !== 'string') return;
    sessionTokenRef.current = token;
    setSessionToken(token);
    try {
      localStorage.setItem('lecturescribe_session_token', token);
    } catch {}
    try {
      sessionStorage.setItem('lecturescribe_session_token', token);
    } catch {}
    broadcastAuthTokenToExtension(token);
  };

  const clearSessionToken = () => {
    sessionTokenRef.current = '';
    setSessionToken('');
    try {
      localStorage.removeItem('lecturescribe_session_token');
    } catch {}
    try {
      sessionStorage.removeItem('lecturescribe_session_token');
    } catch {}
    broadcastAuthTokenToExtension('');
  };

  const updateLocalUserProfile = (patch) => {
    if (!patch || typeof patch !== 'object') return;
    setGoogleUser((prev) => {
      if (!prev) return prev;
      const merged = {
        ...prev,
        ...(patch.name ? { name: patch.name } : {}),
        ...(patch.username !== undefined ? { username: patch.username } : {}),
        ...(patch.picture_url !== undefined ? { picture: patch.picture_url || prev.picture } : {})
      };
      try {
        localStorage.setItem('lecturescribe_google_user', JSON.stringify(merged));
      } catch {}
      return merged;
    });
  };

  const syncUserRoleSession = async (userObj, googleAccessToken = null) => {
    const email = userObj?.email;
    if (!email || email === 'Google User') {
      setUserRoleState('guest');
      return 'guest';
    }
    try {
      const headers = { 'Content-Type': 'application/json' };
      if (sessionToken) {
        headers.Authorization = `Bearer ${sessionToken}`;
      }
      const payload = {
        email,
        name: userObj.name || null,
        picture_url: userObj.picture || null
      };
      const resolvedGoogleToken = googleAccessToken || gdriveAccessToken || null;
      if (resolvedGoogleToken) {
        payload.google_access_token = resolvedGoogleToken;
      }
      const res = await fetch(`${API_BASE}/api/auth/session`, {
        method: 'POST',
        headers,
        body: JSON.stringify(payload)
      });
      if (res.ok) {
        const data = await res.json();
        if (data.session_token) {
          persistSessionToken(data.session_token);
        } else if (headers.Authorization) {
          clearSessionToken();
        }
        const effective = data.effective_role === 'tutor' ? 'tutor' : 'student';
        setUserRoleState(effective);
        if (data.course_roles && typeof data.course_roles === 'object') {
          setCourseRoles(data.course_roles);
        }
        try {
          localStorage.setItem('lecturescribe_user_role', effective);
        } catch {}
        return effective;
      } else if (res.status === 401 && headers.Authorization && !resolvedGoogleToken) {
        clearSessionToken();
      }
    } catch (err) {
      console.warn('Could not sync user role session:', err);
    }
    return userRole === 'guest' ? 'student' : userRole;
  };

  const switchUserRole = async (nextRole) => {
    const normalized = nextRole === 'tutor' ? 'tutor' : 'student';
    setUserRoleState(normalized);
    try {
      localStorage.setItem('lecturescribe_user_role', normalized);
    } catch {}
    if (googleUser?.email && googleUser.email !== 'Google User') {
      try {
        const res = await fetch(`${API_BASE}/api/auth/role`, {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            email: googleUser.email,
            role: normalized,
            update_system_role: true
          })
        });
        if (res.ok) {
          const data = await res.json();
          if (data.effective_role) {
            setUserRoleState(data.effective_role);
            try {
              localStorage.setItem('lecturescribe_user_role', data.effective_role);
            } catch {}
          }
        }
      } catch (err) {
        console.warn('Role switch backend sync warning:', err);
      }
    }
    return normalized;
  };

  useEffect(() => {
    if (googleUser?.email && googleUser.email !== 'Google User') {
      syncUserRoleSession(googleUser);
    } else if (!googleUser) {
      setUserRoleState('guest');
    }
  }, [googleUser?.email]);

  const [googleClientIdInput, setGoogleClientIdInput] = useState(() => {
    try {
      return localStorage.getItem('lecturescribe_google_client_id') || '';
    } catch {
      return '';
    }
  });

  const [gdriveError, setGdriveError] = useState(null);
  const [isDownloadModalOpen, setIsDownloadModalOpen] = useState(false);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [authModalMode, setAuthModalMode] = useState('login');
  const pollIntervalRef = useRef(null);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    try {
      const url = new URL(window.location.href);
      if (url.searchParams.get('extension_connect') !== '1') return;
      url.searchParams.delete('extension_connect');
      const cleanUrl = `${url.pathname}${url.search}${url.hash}` || '/';
      window.history.replaceState({}, '', cleanUrl);
      const existingToken = localStorage.getItem('lecturescribe_session_token') || '';
      if (!existingToken) {
        setAuthModalMode('login');
        setAuthModalOpen(true);
      } else {
        window.dispatchEvent(new Event('lecturescribe:auth-token-updated'));
      }
    } catch {}
  }, []);

  // Prefetch Google OAuth client_id on mount so Sign-In popup opens synchronously on click
  // (avoids losing user-gesture activation and getting blocked in Incognito windows).
  useEffect(() => {
    let isMounted = true;
    fetch(`${API_BASE}/api/cloud/gdrive/status`)
      .then((res) => (res && res.ok ? res.json() : null))
      .then((data) => {
        if (isMounted && data) {
          setGdriveStatus(data);
        }
      })
      .catch(() => {});
    return () => {
      isMounted = false;
    };
  }, []);

  const openAuthModal = (mode = 'login') => {
    setAuthModalMode(mode);
    setAuthModalOpen(true);
    setGdriveError(null);
  };

  const closeAuthModal = () => {
    setAuthModalOpen(false);
  };

  const applyPasswordAuthSession = (data) => {
    const userPayload = data?.user || {
      email: data?.email,
      username: data?.username || '',
      name: data?.name || data?.username || data?.email,
      picture: data?.picture_url || null,
      auth_provider: 'password',
      has_password: true
    };
    if (data?.session_token) {
      persistSessionToken(data.session_token);
    }
    setGoogleUser(userPayload);
    const effective = data?.effective_role === 'tutor' ? 'tutor' : 'student';
    setUserRoleState(effective);
    if (data?.course_roles && typeof data.course_roles === 'object') {
      setCourseRoles(data.course_roles);
    }
    try {
      localStorage.setItem('lecturescribe_google_user', JSON.stringify(userPayload));
      localStorage.setItem('lecturescribe_user_role', effective);
    } catch {}
    setGdriveError(null);
    if (typeof onUploadSuccess === 'function' && userPayload.email) {
      onUploadSuccess(userPayload.email);
    }
    return userPayload;
  };

  const handlePasswordLogin = async (identifier, password) => {
    const res = await fetch(`${API_BASE}/api/auth/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ identifier, password })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || 'Invalid username/email or password.');
    }
    return applyPasswordAuthSession(data);
  };

  const handlePasswordRegister = async ({ username, email, password, name }) => {
    const res = await fetch(`${API_BASE}/api/auth/register`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, email, password, name })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || 'Could not create account.');
    }
    return applyPasswordAuthSession(data);
  };

  const handleSetPassword = async ({ username, newPassword, currentPassword }) => {
    if (!sessionToken) {
      throw new Error('Your session has expired. Please sign in again before changing your password.');
    }
    const res = await fetch(`${API_BASE}/api/auth/set-password`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${sessionToken}`
      },
      body: JSON.stringify({
        username,
        new_password: newPassword,
        current_password: currentPassword
      })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || 'Could not update password.');
    }
    return applyPasswordAuthSession(data);
  };

  const handleGoogleSignIn = async (autoStartUpload = false, forceConsent = false) => {
    let currentStatus = gdriveStatus;
    if (!currentStatus?.client_id) {
      try {
        const res = await fetch(`${API_BASE}/api/cloud/gdrive/status`);
        if (res.ok) {
          currentStatus = await res.json();
          setGdriveStatus(currentStatus);
        }
      } catch (err) {
        console.warn("Could not fetch Google Drive status on sign-in:", err);
      }
    }

    const activeClientId = (
      currentStatus?.client_id ||
      googleClientIdInput ||
      (typeof import.meta !== 'undefined' && import.meta.env?.VITE_GOOGLE_CLIENT_ID) ||
      ''
    ).trim();

    if (!activeClientId) {
      setGdriveError("Please enter your Google OAuth Client ID to enable 1-click Sign In.");
      return;
    }

    if (!window.google?.accounts?.oauth2) {
      setGdriveError("Google Identity Services is still loading. Please check your internet connection or try again in a few seconds.");
      return;
    }

    try {
      const tokenClient = window.google.accounts.oauth2.initTokenClient({
        client_id: activeClientId,
        scope: 'https://www.googleapis.com/auth/drive.file https://www.googleapis.com/auth/userinfo.email',
        hint: googleUser?.email || undefined,
        error_callback: (err) => {
          if (err?.type === 'popup_failed_to_open') {
            setGdriveError('Google Sign-In popup was blocked by your browser. Allow popups or use Username/Password Sign In.');
          } else if (err?.type !== 'popup_closed') {
            setGdriveError(`Google Sign-In failed (${err?.type || 'unknown error'}). You can use Username/Password Sign In instead.`);
          }
        },
        callback: async (tokenResponse) => {
          if (tokenResponse.error) {
            console.error("Google Sign-in error:", tokenResponse);
            setGdriveError(`Sign-in was cancelled or failed: ${tokenResponse.error_description || tokenResponse.error}`);
            return;
          }
          if (tokenResponse.access_token) {
            const token = tokenResponse.access_token;
            const grantedScope = tokenResponse.scope || '';
            const hasDriveScope = (
              grantedScope.includes('drive.file') ||
              grantedScope.includes('drive') ||
              (window.google?.accounts?.oauth2?.hasGrantedAnyScope &&
               window.google.accounts.oauth2.hasGrantedAnyScope(tokenResponse, 'https://www.googleapis.com/auth/drive.file', 'https://www.googleapis.com/auth/drive'))
            );

            // If user signed in while export modal was open, ensure Drive scope was granted
            if (isDownloadModalOpen && !hasDriveScope) {
              setGdriveError("Google Drive permission was not granted. Please click 'Authorize Google Drive' again and check the Google Drive permission box in the popup.");
              return;
            }

            setGdriveAccessToken(token);
            const expiresIn = tokenResponse.expires_in ? Number(tokenResponse.expires_in) : 3599;
            const expiresAt = Date.now() + (expiresIn * 1000);
            try {
              localStorage.setItem('lecturescribe_gdrive_token', token);
              localStorage.setItem('lecturescribe_gdrive_token_expires', expiresAt.toString());
            } catch {}
            setGdriveError(null);

            try {
              const uRes = await fetch('https://www.googleapis.com/oauth2/v3/userinfo', {
                headers: { Authorization: `Bearer ${token}` }
              });
              if (uRes.ok) {
                const uData = await uRes.json();
                setGoogleUser(uData);
                try { localStorage.setItem('lecturescribe_google_user', JSON.stringify(uData)); } catch {}
                await syncUserRoleSession(uData, token);
                if (typeof onUploadSuccess === 'function') onUploadSuccess(uData.email);
              } else {
                setGoogleUser({ email: 'Google User' });
                setUserRoleState('student');
                if (typeof onUploadSuccess === 'function') onUploadSuccess('Google User');
              }
            } catch {
              setGoogleUser({ email: 'Google User' });
              setUserRoleState('student');
              if (typeof onUploadSuccess === 'function') onUploadSuccess('Google User');
            }

            if (autoStartUpload) {
              startUploadWithToken(token);
            }
          }
        },
      });
      tokenClient.requestAccessToken({
        prompt: isDownloadModalOpen || forceConsent ? 'consent' : 'select_account'
      });
    } catch (err) {
      console.error("Google OAuth Exception:", err);
      setGdriveError(`Failed to initialize Google Sign-in: ${err.message}`);
    }
  };

  const handleGoogleSignOut = () => {
    if (gdriveAccessToken && window.google?.accounts?.oauth2?.revoke) {
      try {
        window.google.accounts.oauth2.revoke(gdriveAccessToken, () => {});
      } catch {}
    }
    setGdriveAccessToken('');
    setSessionToken('');
    setGoogleUser(null);
    setUserRoleState('guest');
    setCourseRoles({});
    try {
      localStorage.removeItem('lecturescribe_gdrive_token');
      localStorage.removeItem('lecturescribe_gdrive_token_expires');
      localStorage.removeItem('lecturescribe_google_user');
      localStorage.removeItem('lecturescribe_user_role');
      localStorage.removeItem('lecturescribe_session_token');
    } catch {}
    try {
      sessionStorage.removeItem('lecturescribe_session_token');
    } catch {}
    sessionTokenRef.current = '';
    broadcastAuthTokenToExtension('');
  };

  const startUploadWithToken = async (activeToken) => {
    if (!activeData) return;
    setGdriveUploading(true);
    setGdriveError(null);

    const isResuming = Boolean(gdriveJobId && gdriveJob?.status === 'FAILED');
    const existingJobId = isResuming ? gdriveJobId : null;

    if (isResuming && gdriveJob) {
      setGdriveJob(prev => ({
        ...prev,
        status: 'PROCESSING',
        current_step: 'Resuming Google Drive upload...',
        error: null
      }));
    } else {
      setGdriveJob(null);
    }

    let summaryMd = `# Executive Summary: ${activeData.title}\n\n`;
    (activeData.summarySections || []).forEach(sec => {
      summaryMd += `### ${sec.title}\n`;
      (sec.points || []).forEach(pt => {
        summaryMd += `- ${pt}\n`;
      });
      summaryMd += '\n';
    });

    try {
      const res = await fetch(`${API_BASE}/api/cloud/gdrive/upload-bundle`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          video_id: activeData.videoId,
          title: activeData.title,
          summary_content: summaryMd,
          access_token: (activeToken || '').trim() || null,
          user_email: googleUser?.email || null,
          job_id: existingJobId
        })
      });

      if (!res.ok) {
        const errJson = await res.json().catch(() => ({}));
        throw new Error(errJson.detail || `Upload trigger failed (Status ${res.status})`);
      }

      const jobData = await res.json();
      const jobId = jobData.job_id;
      setGdriveJobId(jobId);
      if (!isResuming) {
        setGdriveJob({ status: 'PROCESSING', progress: 5, current_step: 'Downloading video stream...' });
      }

      if (pollIntervalRef.current) clearInterval(pollIntervalRef.current);

      pollIntervalRef.current = setInterval(async () => {
        try {
          const pollRes = await fetch(`${API_BASE}/api/cloud/jobs/${jobId}`);
          if (pollRes.ok) {
            const currentJob = await pollRes.json();
            setGdriveJob(currentJob);

            if (currentJob.status === 'COMPLETED' || currentJob.status === 'FAILED') {
              clearInterval(pollIntervalRef.current);
              pollIntervalRef.current = null;
              setGdriveUploading(false);
              if (currentJob.status === 'COMPLETED' && googleUser?.email && typeof onUploadSuccess === 'function') {
                onUploadSuccess(googleUser.email, currentJob);
              }
              if (currentJob.status === 'FAILED') {
                setGdriveError(currentJob.error || currentJob.current_step || "Upload failed");
              }
            }
          }
        } catch (pollErr) {
          console.warn("Polling error:", pollErr);
        }
      }, 1000);

    } catch (err) {
      console.error("Gdrive upload initiation error:", err);
      setGdriveError(err.message);
      setGdriveUploading(false);
    }
  };

  const handleStartGdriveUpload = async () => {
    if (!activeData) return;
    const tokenExpiresAt = Number(localStorage.getItem('lecturescribe_gdrive_token_expires') || '0');
    const isTokenExpired = tokenExpiresAt > 0 && Date.now() > (tokenExpiresAt - 120000);

    if (gdriveAccessToken && isTokenExpired) {
      setGdriveError("Google session expired (tokens are valid for 1h). Re-authenticating with Google...");
      handleGoogleSignIn(true);
      return;
    }

    startUploadWithToken(gdriveAccessToken);
  };

  const openDownloadModal = async (targetLecture = activeData) => {
    if (!targetLecture) return;
    setIsDownloadModalOpen(true);
    setGdriveError(null);
    try {
      const gdriveRes = await fetch(`${API_BASE}/api/cloud/gdrive/status`);
      if (gdriveRes.ok) setGdriveStatus(await gdriveRes.json());
    } catch (err) {
      console.warn("Error fetching Google Drive status:", err);
    }
  };

  const closeDownloadModal = () => {
    setIsDownloadModalOpen(false);
    if (pollIntervalRef.current) {
      clearInterval(pollIntervalRef.current);
      pollIntervalRef.current = null;
    }
  };

  useEffect(() => {
    return () => {
      if (pollIntervalRef.current) clearInterval(pollIntervalRef.current);
    };
  }, []);

  return {
    gdriveStatus,
    // @deprecated-unused [Audit: 2026-12-07] [Confidence: Medium] - Scheduled for removal. Reason: Hook return exposure never destructured by callers (used internally only).
    setGdriveStatus,
    // @deprecated-unused [Audit: 2026-12-07] [Confidence: Medium] - Scheduled for removal. Reason: Hook return exposure never destructured by callers (used internally only).
    gdriveJobId,
    gdriveJob,
    gdriveUploading,
    gdriveAccessToken,
    sessionToken,
    updateLocalUserProfile,
    googleUser,
    // @deprecated-unused [Audit: 2026-12-07] [Confidence: Medium] - Scheduled for removal. Reason: Hook return exposure never destructured by callers (used internally only).
    setGoogleUser,
    userRole,
    isTutor: userRole === 'tutor',
    // @deprecated-unused [Audit: 2026-12-07] [Confidence: High] - Scheduled for removal. Reason: Computed hook return flag never consumed by any component.
    isStudent: userRole === 'student',
    // @deprecated-unused [Audit: 2026-12-07] [Confidence: Medium] - Scheduled for removal. Reason: Hook return exposure never read by any component.
    courseRoles,
    switchUserRole,
    // @deprecated-unused [Audit: 2026-12-07] [Confidence: Medium] - Scheduled for removal. Reason: Hook return exposure never called externally (invoked internally only).
    syncUserRoleSession,
    googleClientIdInput,
    setGoogleClientIdInput,
    gdriveError,
    setGdriveError,
    pollIntervalRef,
    isDownloadModalOpen,
    openDownloadModal,
    closeDownloadModal,
    authModalOpen,
    authModalMode,
    openAuthModal,
    closeAuthModal,
    handlePasswordLogin,
    handlePasswordRegister,
    handleSetPassword,
    handleGoogleSignIn,
    handleGoogleSignOut,
    handleStartGdriveUpload
  };
}
