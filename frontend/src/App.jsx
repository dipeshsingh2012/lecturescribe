import React, { useState, useEffect, useMemo } from 'react';
import { ThemeProvider } from '@mui/material/styles';
import CssBaseline from '@mui/material/CssBaseline';
import useMediaQuery from '@mui/material/useMediaQuery';
import Snackbar from '@mui/material/Snackbar';
import Alert from '@mui/material/Alert';

import { useThemeStore, LMS_THEMES, applyThemeCssVariables, createAppMuiTheme } from './store/themeStore';
import { parsePathRoute, getLectureTabFromPath, getCourseTabFromPath, normalizeCourseSlug, isCalendarPath, isLlmAuditPath, isProfilePath } from './utils/routing';

import { useGoogleAuth } from './hooks/useGoogleAuth';
import { useUserLibrary } from './hooks/useUserLibrary';
import { useCourseDetail } from './hooks/useCourseDetail';
import { useResources } from './hooks/useResources';
import { useAITutor } from './hooks/useAITutor';
import { useLecturePlayer } from './hooks/useLecturePlayer';
import { useLectureIngestion } from './hooks/useLectureIngestion';
import useLectureQuiz from './hooks/useLectureQuiz';
import useLectureSummary from './hooks/useLectureSummary';
import { useCourseNotes } from './hooks/useCourseNotes';

import Header from './components/layout/Header';
import MobileBottomNav from './components/layout/MobileBottomNav';
import HomeView from './components/views/HomeView';
import CalendarView from './components/views/CalendarView';
import LLMAuditView from './components/views/LLMAuditView';
import LectureWorkspace from './components/views/LectureWorkspace';
import CourseNotepadView from './components/views/CourseNotepadView';
import LoadingView from './components/views/LoadingView';
import ErrorBoundary from './components/common/ErrorBoundary';
import DownloadModal from './components/modals/DownloadModal';
import UploadResourceModal from './components/modals/UploadResourceModal';
import ResourcePreviewModal from './components/modals/ResourcePreviewModal';
import QuickSnapModal from './components/modals/QuickSnapModal';
import AuthModal from './components/modals/AuthModal';
import ProfileView from './components/profile/ProfileView';

export default function App() {
  const isNonDesktop = useMediaQuery('(max-width:899px)');
  const [activeTab, setActiveTabState] = useState(() => getLectureTabFromPath());
  const [activeNoteId, setActiveNoteId] = useState(() => {
    if (typeof window !== 'undefined') {
      return parsePathRoute(window.location.pathname).noteId;
    }
    return null;
  });

  const setActiveTab = (tab) => {
    setActiveTabState(tab);
    if (typeof window !== 'undefined') {
      try {
        const url = new URL(window.location.href);
        if (tab === 'transcript') url.searchParams.delete('tab');
        else url.searchParams.set('tab', tab);
        window.history.replaceState({}, '', url.pathname + (url.search || ''));
      } catch (e) {
        console.warn("Tab URL update warning:", e);
      }
    }
  };

  const [userMenuAnchor, setUserMenuAnchor] = useState(null);
  const [currentPath, setCurrentPath] = useState(() => (typeof window !== 'undefined' ? window.location.pathname || '/' : '/'));

  const navigateTo = (path, replace = false) => {
    try {
      if (typeof window !== 'undefined') {
        const currentFull = window.location.pathname + window.location.search;
        if (currentFull !== path) {
          if (replace) window.history.replaceState({}, '', path);
          else window.history.pushState({}, '', path);
        }
      }
    } catch (e) {
      console.warn("Navigation history warning:", e);
    }
    setActiveTabState(getLectureTabFromPath(path));
    setCurrentPath(path);
  };

  // 1. Core State & Domain Hooks
  const [activeLectureRef, setActiveLectureRef] = useState(null);
  const auth = useGoogleAuth(activeLectureRef, (email, job) => {
    library.fetchUserLibrary(email);
    if (job?.folder_url) {
      lecture.setActiveData((prev) => (prev ? { ...prev, drive_folder_url: job.folder_url } : prev));
    }
  });
  const library = useUserLibrary(auth.googleUser?.email);
  const course = useCourseDetail(library.effectiveCourses, auth.googleUser?.email, library.librarySearch, null);
  const { selectedCourse, setSelectedCourse, setDirectCourseData } = course;

  const lecture = useLectureIngestion({
    userEmail: auth.googleUser?.email,
    selectedCourse,
    setSelectedCourse,
    activeCourseData: course.activeCourseData,
    effectiveCourses: library.effectiveCourses,
    userLibrary: library.userLibrary,
    fetchUserLibrary: library.fetchUserLibrary,
    navigateTo,
    initChatMessages: (t, v, cues, options) => tutor.initChatMessages(t, v, cues, options),
    onLectureIngested: (courseName, vidId, newLecture) => {
      if (course.addLectureToCourse && newLecture) {
        course.addLectureToCourse(newLecture, courseName);
      }
      if (course.refetchCourse) course.refetchCourse(courseName);
      if (library.fetchUserLibrary) library.fetchUserLibrary(auth.googleUser?.email);
    }
  });
  const { activeData, setActiveData, loading, error, cacheNotice, setCacheNotice, urlInput, setUrlInput, handleTranscribe, handleGenerateTranscript, transcriptionLoading, transcriptionError, transcriptionStage, handlePasteUrl } = lecture;

  useEffect(() => {
    setActiveLectureRef(activeData);
  }, [activeData]);

  // When activeData loads with canonical course name, upgrade selectedCourse
  useEffect(() => {
    if (activeData?.course_name && activeData.course_name !== selectedCourse) {
      const isSlug = !selectedCourse || selectedCourse === normalizeCourseSlug(selectedCourse);
      if (isSlug && (!selectedCourse || normalizeCourseSlug(selectedCourse) === normalizeCourseSlug(activeData.course_name))) {
        setSelectedCourse(activeData.course_name);
      }
    }
  }, [activeData?.course_name, selectedCourse, setSelectedCourse]);

  // Synchronize document title with active lecture or course route
  useEffect(() => {
    const canonicalCourse = course.activeCourseData?.course_name || activeData?.course_name || selectedCourse;
    if (activeData?.title) {
      document.title = `${activeData.title} | LectureScribe`;
    } else if (canonicalCourse) {
      document.title = `${canonicalCourse} | Course | LectureScribe`;
    } else {
      document.title = 'LectureScribe | Personal AI-Assisted LMS';
    }
  }, [activeData?.title, activeData?.course_name, selectedCourse, course.activeCourseData]);

  const effectiveCourse = course.activeCourseData?.course_name || selectedCourse || activeData?.course_name || null;
  const resources = useResources(activeData?.videoId, effectiveCourse, auth.googleUser);
  const courseNotes = useCourseNotes(effectiveCourse, auth.googleUser, activeNoteId);
  const tutor = useAITutor(activeData, auth.googleUser);
  const player = useLecturePlayer(activeData, auth.googleUser?.email);
  const quiz = useLectureQuiz(activeData);
  const summary = useLectureSummary(activeData, auth.googleUser?.email);

  // Hub / Route Navigation
  const handleNavigateHome = () => {
    setActiveNoteId(null);
    setSelectedCourse(null);
    setDirectCourseData(null);
    setActiveData(null);
    lecture.setError(null);
    setCacheNotice(null);
    if (typeof resources?.setCourseViewTab === 'function') {
      resources.setCourseViewTab('lectures');
    }
    navigateTo('/');
    if (library.fetchUserLibrary) {
      library.fetchUserLibrary(auth.googleUser?.email);
    }
  };

  const handleBackToHub = handleNavigateHome;

  const handleSelectCourse = (name) => {
    if (!name) return;
    setActiveNoteId(null);
    setSelectedCourse(name);
    if (typeof resources?.setCourseViewTab === 'function') {
      resources.setCourseViewTab('lectures');
    }
    navigateTo(`/course/${normalizeCourseSlug(name)}`);
  };

  const handleClearCourse = () => {
    setActiveNoteId(null);
    setSelectedCourse(null);
    setDirectCourseData(null);
    setActiveData(null);
    if (typeof resources?.setCourseViewTab === 'function') {
      resources.setCourseViewTab('lectures');
    }
    navigateTo('/');
  };

  const handleCreateNewNote = async () => {
    const c = effectiveCourse || 'Master of Technology';
    const email = auth.googleUser?.email;
    if (!email) return;

    // Generate client note_id for instant 0ms optimistic navigation
    const clientNoteId = `note_${Date.now().toString(36)}${Math.random().toString(36).substring(2, 8)}`;
    const optimisticNote = {
      note_id: clientNoteId,
      course_name: c,
      user_email: email,
      title: 'Untitled Note',
      content: '',
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
      file_size_bytes: 0
    };

    // Immediately set active note, update notes list, and navigate - 0ms perceived latency
    courseNotes.setActiveNote(optimisticNote);
    if (typeof courseNotes.setNotes === 'function') {
      courseNotes.setNotes((prev) => [optimisticNote, ...prev.filter((n) => n.note_id !== clientNoteId)]);
    }
    setActiveNoteId(clientNoteId);
    navigateTo(`/course/${normalizeCourseSlug(c)}/note/${clientNoteId}`, false, setCurrentPath);

    // Persist note to cloud storage / database in background
    try {
      await courseNotes.createNote(c, email, 'Untitled Note', '', clientNoteId);
    } catch (e) {
      console.warn('Background note creation error:', e);
    }
  };

  const handleOpenNote = (note) => {
    const c = effectiveCourse || note.course_name || 'Master of Technology';
    courseNotes.setActiveNote(note);
    setActiveNoteId(note.note_id);
    navigateTo(`/course/${normalizeCourseSlug(c)}/note/${note.note_id}`, false, setCurrentPath);
  };

  // Browser Navigation & Initial Route
  useEffect(() => {
    const initial = window.location.pathname || '/';
    const { courseName: initialCourse, videoId: initialVidId, noteId: initialNoteId } = parsePathRoute(initial);
    if (initialCourse) {
      setSelectedCourse(prev => (prev && normalizeCourseSlug(prev) === normalizeCourseSlug(initialCourse) ? prev : initialCourse));
    }
    if (initialVidId) {
      if (!auth.googleUser?.email) {
        lecture.setError("Sign in with Google is required to ingest or access lecture videos.");
        const fallback = initialCourse ? `/course/${normalizeCourseSlug(initialCourse)}` : '/';
        navigateTo(fallback, true, setCurrentPath);
      } else {
        handleTranscribe(initialVidId, false, initialCourse);
      }
    }
    if (initialNoteId) setActiveNoteId(initialNoteId);

    const onPopState = () => {
      const current = window.location.pathname || '/';
      setCurrentPath(current);
      const { courseName, videoId, noteId } = parsePathRoute(current);
      setSelectedCourse(courseName);
      setActiveNoteId(noteId);

      if (typeof window !== 'undefined') {
        const fullUrl = `${current}${window.location.search}`;
        setActiveTabState(getLectureTabFromPath(fullUrl));
        if (typeof resources?.setCourseViewTab === 'function') {
          resources.setCourseViewTab(getCourseTabFromPath(fullUrl));
        }
      }

      if (videoId) {
        if (!auth.googleUser?.email) {
          lecture.setError("Sign in with Google is required to ingest or access lecture videos.");
          const fallback = courseName ? `/course/${normalizeCourseSlug(courseName)}` : '/';
          navigateTo(fallback, true, setCurrentPath);
        } else if (lecture.activeDataRef.current?.videoId !== videoId) {
          handleTranscribe(videoId, false, courseName);
        }
      } else {
        setActiveData(null);
        lecture.setError(null);
        setCacheNotice(null);
      }
    };

    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, []);

  // Guard against unauthenticated lecture access if auth state changes or activeData exists without auth
  useEffect(() => {
    if (!auth.googleUser?.email && activeData) {
      setActiveData(null);
      lecture.setError("Sign in with Google is required to ingest or access lecture videos.");
      const { courseName } = parsePathRoute(window.location.pathname || '/');
      const fallback = courseName ? `/course/${normalizeCourseSlug(courseName)}` : '/';
      navigateTo(fallback, true, setCurrentPath);
    }
  }, [auth.googleUser?.email, activeData]);

  // Theme Management
  const { currentThemeId, setTheme } = useThemeStore();
  const currentTheme = LMS_THEMES[currentThemeId] || LMS_THEMES.academic;

  useEffect(() => {
    applyThemeCssVariables(currentTheme);
  }, [currentThemeId, currentTheme]);

  const [isNotebookChromeCollapsed, setIsNotebookChromeCollapsed] = useState(false);

  useEffect(() => {
    const onCollapseEvent = (ev) => {
      setIsNotebookChromeCollapsed(Boolean(ev?.detail?.collapsed));
    };
    window.addEventListener('lecturescribe:notebook-scroll-collapse', onCollapseEvent);
    return () => window.removeEventListener('lecturescribe:notebook-scroll-collapse', onCollapseEvent);
  }, []);

  useEffect(() => {
    setIsNotebookChromeCollapsed(false);
  }, [currentPath]);

  const muiTheme = useMemo(() => createAppMuiTheme(currentTheme), [currentTheme]);

  return (
    <ThemeProvider theme={muiTheme}>
      <CssBaseline />
      <div style={{ minHeight: '100vh', backgroundColor: 'var(--bg-dark)', color: 'var(--text-primary)' }}>
        <div
          data-testid="app-header-collapse"
          style={{
            maxHeight: isNotebookChromeCollapsed ? 0 : 120,
            opacity: isNotebookChromeCollapsed ? 0 : 1,
            overflow: 'hidden',
            pointerEvents: isNotebookChromeCollapsed ? 'none' : 'auto',
            transition: 'max-height 0.22s ease, opacity 0.18s ease'
          }}
        >
        <Header
          activeData={activeData}
          activeTab={activeTab}
          setActiveTab={setActiveTab}
          summaryOutdated={summary.isOutdated || activeData?.is_outdated || activeData?.summary_outdated}
          openDownloadModal={() => auth.openDownloadModal(activeData)}
          googleUser={auth.googleUser}
          userRole={auth.userRole}
          onSwitchRole={auth.switchUserRole}
          handleGoogleSignIn={auth.handleGoogleSignIn}
          handleGoogleSignOut={auth.handleGoogleSignOut}
          onOpenAuthModal={auth.openAuthModal}
          onNavigateProfile={() => {
            setActiveNoteId(null);
            setActiveData(null);
            navigateTo('/profile');
          }}
          handleBackToHub={handleNavigateHome}
          handleNavigateHome={handleNavigateHome}
          onNavigateCalendar={() => {
            setActiveNoteId(null);
            setActiveData(null);
            navigateTo('/calendar');
          }}
          isCalendarPage={isCalendarPath(currentPath)}
          onNavigateLlmAudit={() => {
            setActiveNoteId(null);
            setActiveData(null);
            navigateTo('/llm-audit');
          }}
          isLlmAuditPage={isLlmAuditPath(currentPath)}
          userLibrary={library.userLibrary}
          userMenuAnchor={userMenuAnchor}
          setUserMenuAnchor={setUserMenuAnchor}
          currentThemeId={currentThemeId}
          setTheme={setTheme}
          currentTheme={currentTheme}
        />
        </div>

        <ErrorBoundary title="Application View Error">
        {activeNoteId ? (
          <CourseNotepadView
            courseName={effectiveCourse || 'Master of Technology'}
            noteId={activeNoteId}
            activeNote={courseNotes.activeNote}
            activeNoteLoading={courseNotes.activeNoteLoading}
            saveStatus={courseNotes.saveStatus}
            saveNote={courseNotes.saveNote}
            deleteNote={courseNotes.deleteNote}
            onNavigateBack={() => {
              setActiveNoteId(null);
              const c = effectiveCourse || 'Master of Technology';
              if (typeof resources?.setCourseViewTab === 'function') {
                resources.setCourseViewTab('notes');
              }
              navigateTo(`/course/${normalizeCourseSlug(c)}?tab=notes`, false, setCurrentPath);
            }}
            googleUser={auth.googleUser}
            currentTheme={currentTheme}
          />
        ) : isProfilePath(currentPath) ? (
          <ProfileView
            sessionToken={auth.sessionToken}
            googleUser={auth.googleUser}
            onProfileSynced={auth.updateLocalUserProfile}
            onOpenSetPassword={() => auth.openAuthModal('set-password')}
            onBackHome={handleNavigateHome}
          />
        ) : isLlmAuditPath(currentPath) ? (
          <LLMAuditView onNavigateBack={handleNavigateHome} />
        ) : isCalendarPath(currentPath) ? (
          <CalendarView
            currentTheme={currentTheme}
            googleUser={auth.googleUser}
            isTutor={auth.isTutor}
            selectedCourse={selectedCourse}
            courses={library.filteredCourses}
            onNavigateBack={handleNavigateHome}
            onSelectLecture={(vid, ts, cName) => {
              if (!vid) return;
              if (!auth.googleUser?.email) {
                lecture.setError("Sign in with Google is required to ingest or access lecture videos.");
                return;
              }
              handleTranscribe(vid, true, cName || selectedCourse || null, false, ts);
              if (ts) {
                setTimeout(() => player.handleCueClick(ts), 350);
              }
            }}
          />
        ) : loading && !activeData ? (
          <LoadingView currentTheme={currentTheme} />
        ) : !activeData ? (
          <HomeView
            selectedCourse={selectedCourse}
            googleUser={auth.googleUser}
            userRole={auth.userRole}
            isTutor={auth.isTutor}
            userLibrary={library.userLibrary}
            handleGoogleSignIn={auth.handleGoogleSignIn}
            urlInput={urlInput}
            setUrlInput={setUrlInput}
            setCacheNotice={setCacheNotice}
            cacheNotice={cacheNotice}
            handlePasteUrl={handlePasteUrl}
            handleTranscribe={handleTranscribe}
            handleCueClick={player.handleCueClick}
            loading={loading}
            error={error}
            handleClearCourse={handleClearCourse}
            activeCourseData={course.activeCourseData}
            filteredCourseLectures={course.filteredCourseLectures}
            lectureSortBy={course.lectureSortBy}
            setLectureSortBy={course.setLectureSortBy}
            lectureStatusFilter={course.lectureStatusFilter}
            setLectureStatusFilter={course.setLectureStatusFilter}
            filteredCourses={library.filteredCourses}
            fetchUserLibrary={library.fetchUserLibrary}
            libraryLoading={library.libraryLoading}
            librarySearch={library.librarySearch}
            setLibrarySearch={library.setLibrarySearch}
            courseViewTab={resources.courseViewTab}
            setCourseViewTab={resources.setCourseViewTab}
            courseResources={resources.courseResources}
            openUploadModal={resources.openUploadModal}
            openPreviewModal={resources.openPreviewModal}
            handleSelectCourse={handleSelectCourse}
            courseResourcesLoading={resources.courseResourcesLoading}
            handleDeleteResource={resources.handleDeleteResource}
            handleRenameResource={resources.handleRenameResource}
            courseReadings={resources.courseReadings}
            courseReadingsLoading={resources.courseReadingsLoading}
            isExtractingReadings={resources.isExtractingReadings}
            triggerExtractReadings={resources.triggerExtractReadings}
            handleRefreshReadingReader={resources.handleRefreshReadingReader}
            handleDeleteCourseReading={resources.handleDeleteCourseReading}
            searchReadingWeb={resources.searchReadingWeb}
            searchLiterature={resources.searchLiterature}
            addCourseReading={resources.addCourseReading}
            courseLoading={course.courseLoading}
            handleDeleteFromLibrary={library.handleDeleteFromLibrary}
            handleDeleteCourse={library.handleDeleteCourse}
            handleRenameCourse={library.handleRenameCourse}
            handleRenameLecture={library.handleRenameLecture}
            handleToggleLectureCompletion={library.handleToggleLectureCompletion}
            handleTogglePin={library.handleTogglePin}
            courseNotes={courseNotes.notes}
            courseNotesLoading={courseNotes.notesLoading}
            onCreateNewNote={handleCreateNewNote}
            onOpenNote={handleOpenNote}
            onDeleteNote={(nid) => courseNotes.deleteNote(effectiveCourse, nid, auth.googleUser?.email)}
            onOpenFullCalendar={() => {
              setActiveNoteId(null);
              setActiveData(null);
              navigateTo('/calendar');
            }}
            currentTheme={currentTheme}
          />
        ) : (
          <LectureWorkspace
            activeData={activeData}
            activeCourseData={course.activeCourseData}
            selectedCourse={selectedCourse}
            setSelectedCourse={setSelectedCourse}
            userLibrary={library.userLibrary}
            effectiveCourses={library.effectiveCourses}
            setActiveData={setActiveData}
            navigateTo={navigateTo}
            handleTranscribe={handleTranscribe}
            handleGenerateTranscript={handleGenerateTranscript}
            transcriptionLoading={transcriptionLoading}
            transcriptionError={transcriptionError}
            transcriptionStage={transcriptionStage}
            iframeRef={player.iframeRef}
            copied={player.copied}
            handleCopyTranscript={player.handleCopyTranscript}
            googleUser={auth.googleUser}
            openUploadModal={resources.openUploadModal}
            openPreviewModal={resources.openPreviewModal}
            lectureResources={resources.lectureResources}
            lectureResourcesLoading={resources.lectureResourcesLoading}
            handleDeleteResource={resources.handleDeleteResource}
            handleRenameResource={resources.handleRenameResource}
            handleRenameLecture={auth.isTutor ? library.handleRenameLecture : null}
            activeTab={activeTab}
            setActiveTab={setActiveTab}
            displayCues={player.displayCues}
            searchQuery={player.searchQuery}
            setSearchQuery={player.setSearchQuery}
            searchAvailable={player.searchAvailable}
            searchError={player.searchError}
            handleCueClick={player.handleCueClick}
            activeCueIdx={player.activeCueIdx}
            isPlaying={player.isPlaying}
            handleTogglePlayPause={player.handleTogglePlayPause}
            handlePauseVideo={player.handlePauseVideo}
            webSearchEnabled={tutor.webSearchEnabled}
            setWebSearchEnabled={tutor.setWebSearchEnabled}
            clearChatHistory={tutor.clearChatHistory}
            deleteChatMessage={tutor.deleteChatMessage}
            chatMessages={tutor.chatMessages}
            setChatMessages={tutor.setChatMessages}
            copiedPromptId={tutor.copiedPromptId}
            copyUserPrompt={tutor.copyUserPrompt}
            copiedResponseId={tutor.copiedResponseId}
            copyBotResponse={tutor.copyBotResponse}
            regenerateResponse={tutor.regenerateResponse}
            regeneratingId={tutor.regeneratingId}
            chatLoading={tutor.chatLoading}
            chatInput={tutor.chatInput}
            setChatInput={tutor.setChatInput}
            chatInputRef={tutor.chatInputRef}
            chatEndRef={tutor.chatEndRef}
            handleSendMessage={tutor.handleSendMessage}
            currentTheme={currentTheme}
            quiz={quiz}
            summary={summary}
          />
        )}
        </ErrorBoundary>

        <DownloadModal
          open={auth.isDownloadModalOpen}
          onClose={auth.closeDownloadModal}
          activeData={activeData}
          userLibrary={library.userLibrary}
          effectiveCourses={library.effectiveCourses}
          {...auth}
        />

        <UploadResourceModal
          open={resources.uploadModalOpen}
          onClose={() => resources.setUploadModalOpen(false)}
          {...resources}
        />

        <ResourcePreviewModal
          open={Boolean(resources.previewResource)}
          onClose={resources.closePreviewModal}
          resource={resources.previewResource}
        />

        <AuthModal
          open={auth.authModalOpen}
          mode={auth.authModalMode}
          onClose={auth.closeAuthModal}
          googleUser={auth.googleUser}
          onLogin={auth.handlePasswordLogin}
          onRegister={auth.handlePasswordRegister}
          onSetPassword={auth.handleSetPassword}
          onGoogleSignIn={auth.handleGoogleSignIn}
        />

        <Snackbar
          open={Boolean(auth.gdriveError) && !auth.isDownloadModalOpen}
          autoHideDuration={7000}
          onClose={() => auth.setGdriveError(null)}
          anchorOrigin={{ vertical: 'bottom', horizontal: 'center' }}
        >
          <Alert severity="warning" variant="filled" onClose={() => auth.setGdriveError(null)} sx={{ borderRadius: 2 }}>
            {auth.gdriveError}
          </Alert>
        </Snackbar>

        {isNonDesktop && (
          <QuickSnapModal
            courseContext={effectiveCourse || ''}
            userEmail={auth.googleUser?.email || ''}
            currentTheme={currentTheme}
            hideFloatingButton={resources.courseViewTab === 'solves' || resources.courseViewTab === 'quick-solves'}
          />
        )}

        {/* Global Mobile Bottom Navigation Bar (Hidden when watching lecture) */}
        {auth.googleUser && !activeData && (
          <MobileBottomNav
            selectedCourse={selectedCourse}
            courseViewTab={resources.courseViewTab}
            setCourseViewTab={resources.setCourseViewTab}
            isCalendarPage={isCalendarPath(currentPath)}
            onNavigateHome={handleNavigateHome}
            onNavigateCalendar={() => {
              setActiveNoteId(null);
              setActiveData(null);
              navigateTo('/calendar');
            }}
            isTutor={auth.isTutor}
            onCreateNewNote={handleCreateNewNote}
            currentTheme={currentTheme}
          />
        )}
      </div>
    </ThemeProvider>
  );
}