import React, { useEffect } from 'react';
import {
  Box,
  Button,
  Typography,
  Chip,
  IconButton,
  Tooltip,
  TextField,
  InputAdornment
} from '@mui/material';
import {
  ArrowLeft,
  Search,
  RefreshCw,
  AlertCircle,
  Video,
  Paperclip,
  BookOpen,
  Upload,
  Award,
  Sparkles,
  Check,
  Plus,
  FileText,
  FileCode,
  Calendar as CalendarIcon,
  Users,
  MessageSquare,
  BarChart3,
  Layers,
  Database,
  Activity,
  Target,
  Megaphone,
  X,
  Edit3,
  Trash2,
  Zap
} from 'lucide-react';

import HeroBanner from '../home/HeroBanner';
import GuestLandingPage from '../home/GuestLandingPage';
import QuickAddBar from '../home/QuickAddBar';
import CourseGrid from '../course/CourseGrid';
import CourseRenameDialog from '../course/CourseRenameDialog';
import CourseLibrary from '../course/CourseLibrary';
import CourseNotesTab from '../course/CourseNotesTab';
import CourseQuickSolvesTab from '../course/CourseQuickSolvesTab';
import CourseLectures from '../course/CourseLectures';
import CourseQuiz from '../course/CourseQuiz';
import CourseTutor from '../course/CourseTutor';
import CourseSummary from '../course/CourseSummary';
import CourseAssignments from '../course/CourseAssignments';
import CourseGrades from '../course/CourseGrades';
import CourseParticipants from '../course/CourseParticipants';
import CourseForum from '../course/CourseForum';
import CourseSyllabusSpine from '../course/CourseSyllabusSpine';
import CourseQuestionBank from '../course/CourseQuestionBank';
import CourseAnalytics from '../course/CourseAnalytics';
import CourseRubricsAndCompetencies from '../course/CourseRubricsAndCompetencies';
import CourseWorkshopsAndAnnouncements from '../course/CourseWorkshopsAndAnnouncements';
import CalendarAlertCard from '../calendar/CalendarAlertCard';
import CalendarView from './CalendarView';
import QuizRemindersCard from '../home/QuizRemindersCard';
import useCourseQuiz from '../../hooks/useCourseQuiz';
import { useCourseTutor } from '../../hooks/useCourseTutor';
import { useCourseAssignments } from '../../hooks/useCourseAssignments';
import useCourseSummary from '../../hooks/useCourseSummary';
import { getCourseQuizIdFromPath, toCanonicalCourseName } from '../../utils/routing';

export const isVideoUrlOrId = (val) => {
  if (!val || typeof val !== 'string') return false;
  const s = val.trim();
  if (!s) return false;
  if (/^(https?:\/\/|www\.)/i.test(s) || s.includes('://')) return true;
  if (/(youtube\.com|youtu\.be|vimeo\.com|panopto|drive\.google\.com|lecturescribe)/i.test(s)) return true;
  if (/^\d{5,}$/.test(s)) return true;
  if (!s.includes(' ') && /[a-zA-Z0-9-]+\.[a-zA-Z]{2,}\//i.test(s)) return true;
  if (/\.(mp4|mkv|webm|mov)(\?.*)?$/i.test(s)) return true;
  return false;
};

export default function HomeView({
  selectedCourse,
  googleUser,
  userRole,
  isTutor: isTutorProp,
  userLibrary,
  handleGoogleSignIn,
  urlInput,
  setUrlInput,
  setCacheNotice,
  cacheNotice,
  handlePasteUrl,
  handleTranscribe,
  handleCueClick,
  loading,
  error,
  handleClearCourse,
  activeCourseData,
  filteredCourseLectures,
  lectureSortBy,
  setLectureSortBy,
  lectureStatusFilter,
  setLectureStatusFilter,
  sortBy,
  onSortChange,
  statusFilter,
  onStatusFilterChange,
  filteredCourses,
  fetchUserLibrary,
  libraryLoading,
  librarySearch,
  setLibrarySearch,
  courseViewTab,
  setCourseViewTab,
  courseResources = [],
  courseReadings = [],
  courseReadingsLoading = false,
  isExtractingReadings = false,
  triggerExtractReadings,
  handleRefreshReadingReader,
  handleDeleteCourseReading,
  searchReadingWeb,
  searchLiterature,
  addCourseReading,
  openUploadModal,
  openPreviewModal,
  handleSelectCourse,
  courseResourcesLoading,
  handleDeleteResource,
  handleRenameResource,
  courseLoading,
  handleDeleteFromLibrary,
  handleDeleteCourse,
  handleRenameCourse,
  handleRenameLecture,
  handleToggleLectureCompletion,
  handleTogglePin,
  courseNotes = [],
  courseNotesLoading = false,
  onCreateNewNote,
  onOpenNote,
  onDeleteNote,
  onOpenFullCalendar,
  currentTheme
}) {
  const [isHeaderRenameOpen, setIsHeaderRenameOpen] = React.useState(false);
  const [assignmentsResetSignal, setAssignmentsResetSignal] = React.useState(0);
  const [isNotebookChromeCollapsed, setIsNotebookChromeCollapsed] = React.useState(false);
  const [isNotebookActive, setIsNotebookActive] = React.useState(false);

  React.useEffect(() => {
    const onCollapseEvent = (ev) => {
      setIsNotebookChromeCollapsed(Boolean(ev?.detail?.collapsed));
    };
    const onNotebookActiveEvent = (ev) => {
      setIsNotebookActive(Boolean(ev?.detail?.active));
    };
    window.addEventListener('lecturescribe:notebook-scroll-collapse', onCollapseEvent);
    window.addEventListener('lecturescribe:notebook-active', onNotebookActiveEvent);
    return () => {
      window.removeEventListener('lecturescribe:notebook-scroll-collapse', onCollapseEvent);
      window.removeEventListener('lecturescribe:notebook-active', onNotebookActiveEvent);
    };
  }, []);

  React.useEffect(() => {
    if (!selectedCourse || courseViewTab !== 'assignments') {
      setIsNotebookChromeCollapsed(false);
      setIsNotebookActive(false);
    }
  }, [selectedCourse, courseViewTab]);

  const handleHeaderRename = async (courseId, newName) => {
    if (typeof handleRenameCourse === 'function') {
      const res = await handleRenameCourse(courseId, newName);
      if (res && res.course_name) {
        if (typeof handleSelectCourse === 'function') {
          handleSelectCourse(res.course_name);
        }
        if (typeof setCacheNotice === 'function') {
          setCacheNotice(`Course renamed to "${res.course_name}" successfully.`);
          setTimeout(() => setCacheNotice(''), 4000);
        }
        return res;
      }
    }
  };

  const effectiveRole = isTutorProp !== undefined
    ? (isTutorProp ? 'tutor' : 'student')
    : (userRole || (googleUser ? 'student' : 'tutor'));
  const isTutor = effectiveRole === 'tutor';
  const isGuestLanding = !googleUser && !selectedCourse;

  const courseQuiz = useCourseQuiz(
    activeCourseData?.course_name || selectedCourse,
    googleUser?.email
  );

  const courseTutor = useCourseTutor(
    activeCourseData?.course_name || selectedCourse,
    googleUser?.email
  );

  const courseAssignments = useCourseAssignments(
    activeCourseData?.course_name || selectedCourse,
    googleUser?.email
  );

  const courseSummary = useCourseSummary(
    activeCourseData?.course_name || selectedCourse
  );

  // Automatically check for an existing course quiz on Course Quiz tab, but do NOT eagerly generate a new one
  // or race when a specific ?quiz=<quiz_id> deep-link is requested.
  useEffect(() => {
    if (
      courseViewTab === 'quiz' &&
      selectedCourse &&
      !getCourseQuizIdFromPath() &&
      !courseQuiz.quizData &&
      !courseQuiz.quizLoading &&
      !courseQuiz.quizError &&
      !courseQuiz.hasFetched
    ) {
      courseQuiz.fetchOrGenerateQuiz(false, null, false);
    }
  }, [courseViewTab, selectedCourse, courseQuiz.quizData, courseQuiz.quizLoading, courseQuiz.quizError, courseQuiz.hasFetched, courseQuiz.fetchOrGenerateQuiz]);

  // Automatically fetch past quiz history whenever user is on the Course Quiz tab
  useEffect(() => {
    if (courseViewTab === 'quiz' && selectedCourse && typeof courseQuiz.fetchQuizHistory === 'function') {
      courseQuiz.fetchQuizHistory();
    }
  }, [courseViewTab, selectedCourse, courseQuiz.fetchQuizHistory]);

  // Automatically fetch course summary if user is on Course Summary tab and no summary loaded yet
  useEffect(() => {
    if (
      courseViewTab === 'summary' &&
      selectedCourse &&
      !courseSummary.summaryData &&
      !courseSummary.loading &&
      !courseSummary.error &&
      !courseSummary.hasFetched
    ) {
      courseSummary.fetchSummary(false);
    }
  }, [
    courseViewTab,
    selectedCourse,
    courseSummary.summaryData,
    courseSummary.loading,
    courseSummary.error,
    courseSummary.hasFetched,
    courseSummary.fetchSummary
  ]);

  const omnibarValue = librarySearch !== undefined && librarySearch !== '' ? librarySearch : (urlInput || '');
  const isOmnibarVideoUrl = Boolean(selectedCourse && isTutor && isVideoUrlOrId(omnibarValue));

  const handleOmnibarChange = (e) => {
    const val = e.target.value;
    if (typeof setLibrarySearch === 'function') setLibrarySearch(val);
    if (typeof setUrlInput === 'function') setUrlInput(val);
    if (typeof setCacheNotice === 'function') setCacheNotice(null);
  };

  const handleOmnibarPaste = (e) => {
    if (typeof handlePasteUrl === 'function') {
      handlePasteUrl(e);
    }
  };

  const handleAddVideoFromOmnibar = () => {
    const target = (omnibarValue || '').trim();
    if (!target) return;
    const targetCourse = activeCourseData?.course_name || selectedCourse;
    if (typeof handleTranscribe === 'function') {
      handleTranscribe(target, false, targetCourse, true);
    }
    if (typeof setLibrarySearch === 'function') setLibrarySearch('');
    if (typeof setUrlInput === 'function') setUrlInput('');
    if (typeof setCacheNotice === 'function') setCacheNotice(null);
  };

  const handleOmnibarKeyDown = (e) => {
    if (e.key === 'Enter') {
      if (selectedCourse && isTutor && isVideoUrlOrId(omnibarValue)) {
        e.preventDefault();
        handleAddVideoFromOmnibar();
      }
    }
  };

  const handleClearOmnibar = () => {
    if (typeof setLibrarySearch === 'function') setLibrarySearch('');
    if (typeof setUrlInput === 'function') setUrlInput('');
    if (typeof setCacheNotice === 'function') setCacheNotice(null);
  };

  if (isGuestLanding) {
    return <GuestLandingPage currentTheme={currentTheme} />;
  }

  return (
    <Box
      sx={{
        maxWidth: isNotebookActive ? '100%' : '1600px',
        width: '100%',
        mx: 'auto',
        p: isNotebookActive ? 0 : { xs: 1.5, sm: 2.5, md: 4 }
      }}
    >
      {!selectedCourse && (
        <HeroBanner
          googleUser={googleUser}
          userLibrary={userLibrary}
          handleGoogleSignIn={handleGoogleSignIn}
          currentTheme={currentTheme}
        />
      )}

      {isTutor && !selectedCourse && (
        <QuickAddBar
          urlInput={urlInput}
          setUrlInput={setUrlInput}
          setCacheNotice={setCacheNotice}
          handlePasteUrl={handlePasteUrl}
          handleTranscribe={handleTranscribe}
          loading={loading}
          currentTheme={currentTheme}
        />
      )}

      {error && (
        <Box sx={{
          background: 'rgba(239, 68, 68, 0.15)',
          border: '1px solid #ef4444',
          color: '#f87171',
          p: 1.5,
          borderRadius: 2,
          mb: 3,
          display: 'flex',
          alignItems: 'center',
          gap: 1.5,
          fontSize: '0.9rem'
        }}>
          <AlertCircle size={18} /> {error}
        </Box>
      )}

      {cacheNotice && (
        <Box sx={{
          background: 'rgba(16, 185, 129, 0.15)',
          border: '1px solid #10b981',
          color: '#34d399',
          p: 1.5,
          borderRadius: 2,
          mb: 3,
          display: 'flex',
          alignItems: 'center',
          gap: 1.5,
          fontSize: '0.9rem',
          fontWeight: 500
        }}>
          <Check size={18} /> {cacheNotice}
        </Box>
      )}

      {/* Library Header & Search Bar + Course View Tabs (auto-collapses on notebook scroll) */}
      <Box
        data-testid="course-outer-header-collapse"
        sx={{
          maxHeight: isNotebookChromeCollapsed ? 0 : 280,
          opacity: isNotebookChromeCollapsed ? 0 : 1,
          overflow: 'hidden',
          pointerEvents: isNotebookChromeCollapsed ? 'none' : 'auto',
          px: isNotebookActive && !isNotebookChromeCollapsed ? { xs: 1.5, sm: 2.5, md: 4 } : 0,
          pt: isNotebookActive && !isNotebookChromeCollapsed ? { xs: 1.5, sm: 2, md: 2.5 } : 0,
          transition: 'max-height 0.22s ease, opacity 0.18s ease, padding 0.22s ease'
        }}
      >
      <Box sx={{
        mb: selectedCourse && courseViewTab === 'tutor' ? { xs: 1.25, md: 2.5 } : 2.5,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        flexWrap: 'wrap',
        gap: { xs: 1, sm: 1.5, md: 2 }
      }}>
        {/* Back Button (Topmost Row on Mobile) */}
        {selectedCourse && (
          <Button
            variant="outlined"
            size="small"
            startIcon={<ArrowLeft size={16} />}
            onClick={handleClearCourse}
            aria-label="All Courses"
            sx={{
              order: 1,
              textTransform: 'none',
              fontWeight: 700,
              fontSize: '0.82rem',
              borderRadius: 2,
              color: currentTheme.palette.primary,
              borderColor: currentTheme.palette.cardBorder,
              bgcolor: currentTheme.palette.cardBg,
              minWidth: { xs: 36, sm: 'auto' },
              px: { xs: 1, sm: 1.5 },
              py: { xs: 0.7, sm: 0.6 },
              flexShrink: 0,
              '&:hover': { bgcolor: 'var(--highlight-bg)', borderColor: currentTheme.palette.primary },
              '& .MuiButton-startIcon': {
                mr: { xs: 0, sm: 1 },
                ml: 0
              }
            }}
          >
            <Box component="span" sx={{ display: { xs: 'none', sm: 'inline' } }}>
              All Courses
            </Box>
          </Button>
        )}

        {/* Title & Metadata Group (Row 2 on Mobile when non-tutor; Right beside back button on Desktop) */}
        <Box sx={{
          order: { xs: 4, md: 2 },
          display: {
            xs: selectedCourse && courseViewTab === 'tutor' ? 'none' : 'flex',
            md: 'flex'
          },
          alignItems: 'center',
          gap: 1.25,
          flexWrap: 'wrap',
          width: { xs: selectedCourse ? '100%' : 'auto', md: 'auto' },
          mt: { xs: selectedCourse ? 0.5 : 0, md: 0 }
        }}>
          {selectedCourse ? (
            <>
              <Typography variant="h6" sx={{ fontWeight: 800, color: currentTheme.palette.textPrimary }}>
                {activeCourseData?.course_name || toCanonicalCourseName(selectedCourse)}
              </Typography>
              {isTutor && typeof handleRenameCourse === 'function' && (
                <Tooltip title="Edit Course Name">
                  <IconButton
                    size="small"
                    aria-label="Edit Course Name"
                    onClick={() => setIsHeaderRenameOpen(true)}
                    sx={{
                      color: currentTheme.palette.textSecondary,
                      p: 0.6,
                      borderRadius: 1.5,
                      '&:hover': {
                        color: currentTheme.palette.primary,
                        bgcolor: 'var(--highlight-bg)'
                      }
                    }}
                  >
                    <Edit3 size={16} />
                  </IconButton>
                </Tooltip>
              )}
              <Chip
                label={`${filteredCourseLectures.length} ${filteredCourseLectures.length === 1 ? 'lecture' : 'lectures'}`}
                size="small"
                sx={{ bgcolor: currentTheme.palette.badgeBg, color: currentTheme.palette.badgeColor, fontWeight: 700, border: `1px solid ${currentTheme.palette.badgeBorder}` }}
              />
            </>
          ) : (
            <>
              <Typography variant="h6" sx={{ fontWeight: 800, color: currentTheme.palette.textPrimary }}>
                My Courses
              </Typography>
              <Chip
                label={`${filteredCourses.length} ${filteredCourses.length === 1 ? 'course' : 'courses'}`}
                size="small"
                sx={{ bgcolor: currentTheme.palette.badgeBg, color: currentTheme.palette.badgeColor, fontWeight: 700, border: `1px solid ${currentTheme.palette.badgeBorder}` }}
              />
            </>
          )}
          <Tooltip title="Refresh Library">
            <IconButton
              size="small"
              onClick={() => fetchUserLibrary(googleUser?.email)}
              sx={{ color: currentTheme.palette.textSecondary, '&:hover': { color: currentTheme.palette.primary } }}
            >
              <RefreshCw size={15} className={libraryLoading ? 'loading-pulse' : ''} />
            </IconButton>
          </Tooltip>
        </Box>

        {/* Omnibar Search Input (Same line as Back button on Mobile) */}
        <TextField
          size="small"
          placeholder={
            selectedCourse
              ? (isTutor ? `Search lectures or add video URL or ID to this course (${activeCourseData?.course_name || selectedCourse})...` : "Search lectures in this course...")
              : "Search courses or lectures..."
          }
          value={omnibarValue}
          onChange={handleOmnibarChange}
          onPaste={handleOmnibarPaste}
          onKeyDown={handleOmnibarKeyDown}
          sx={{
            order: { xs: selectedCourse ? 2 : 3, md: 3 },
            flex: selectedCourse ? { xs: 1, md: 'none' } : 'none',
            ml: selectedCourse ? { md: 'auto' } : undefined
          }}
          slotProps={{
            input: {
              startAdornment: (
                <InputAdornment position="start">
                  {isOmnibarVideoUrl ? (
                    <Video size={16} color={currentTheme.palette.primary} />
                  ) : (
                    <Search size={16} color={currentTheme.palette.textSecondary} />
                  )}
                </InputAdornment>
              ),
              endAdornment: isOmnibarVideoUrl ? (
                <InputAdornment position="end">
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                    <Button
                      variant="contained"
                      size="small"
                      disabled={loading || !omnibarValue.trim()}
                      onClick={handleAddVideoFromOmnibar}
                      startIcon={loading ? <RefreshCw size={13} className="loading-pulse" /> : <Sparkles size={13} />}
                      sx={{
                        bgcolor: currentTheme.palette.primary,
                        color: '#ffffff',
                        fontWeight: 700,
                        textTransform: 'none',
                        fontSize: '0.75rem',
                        py: 0.35,
                        px: 1.25,
                        borderRadius: 1.5,
                        boxShadow: 'none',
                        whiteSpace: 'nowrap',
                        minHeight: '28px',
                        '&:hover': { bgcolor: currentTheme.palette.primaryHover }
                      }}
                      aria-label="Add to Course"
                    >
                      {loading ? 'Adding...' : 'Add to Course'}
                    </Button>
                    <IconButton
                      size="small"
                      onClick={handleClearOmnibar}
                      sx={{ color: currentTheme.palette.textSecondary, p: 0.5 }}
                      aria-label="Clear input"
                    >
                      <X size={14} />
                    </IconButton>
                  </Box>
                </InputAdornment>
              ) : omnibarValue ? (
                <InputAdornment position="end">
                  <IconButton
                    size="small"
                    onClick={handleClearOmnibar}
                    sx={{ color: currentTheme.palette.textSecondary, p: 0.5 }}
                    aria-label="Clear search"
                  >
                    <X size={14} />
                  </IconButton>
                </InputAdornment>
              ) : null,
              sx: {
                bgcolor: currentTheme.palette.cardBg,
                borderRadius: 2,
                fontSize: '0.85rem',
                color: currentTheme.palette.textPrimary,
                width: selectedCourse
                  ? { xs: '100%', sm: isTutor ? 380 : 280, md: isTutor ? 440 : 320 }
                  : { xs: '100%', sm: 280, md: 320 },
                transition: 'all 0.2s ease',
                '& fieldset': { borderColor: isOmnibarVideoUrl ? currentTheme.palette.primary : currentTheme.palette.cardBorder },
                '&:hover fieldset': { borderColor: currentTheme.palette.primary }
              }
            }
          }}
        />

        {/* Mobile Clear Chat Trash Icon (Topmost Bar, Course Tutor Tab) */}
        {selectedCourse && courseViewTab === 'tutor' && courseTutor.messages.length > 0 && (
          <Tooltip title="Clear Chat History">
            <IconButton
              size="small"
              aria-label="Clear Chat History"
              onClick={courseTutor.clearHistory}
              sx={{
                order: { xs: 3, md: 4 },
                display: { xs: 'inline-flex', md: 'none' },
                color: '#ef4444',
                p: 0.8,
                borderRadius: 2,
                border: '1px solid rgba(239, 68, 68, 0.25)',
                bgcolor: 'rgba(239, 68, 68, 0.04)',
                flexShrink: 0,
                '&:hover': {
                  borderColor: '#ef4444',
                  bgcolor: 'rgba(239, 68, 68, 0.12)'
                }
              }}
            >
              <Trash2 size={16} />
            </IconButton>
          </Tooltip>
        )}
      </Box>

      {/* Course View Tabs (Lectures vs Course Quiz vs Course Materials) */}
      {selectedCourse && (
        <Box sx={{
          display: { xs: 'none', md: 'flex' },
          alignItems: 'center',
          justifyContent: 'space-between',
          mb: 2.5,
          flexWrap: 'nowrap',
          gap: 1.5,
          maxWidth: '100%'
        }}>
          <Box
            onWheel={(e) => {
              if (e.deltaY !== 0 && Math.abs(e.deltaX) < Math.abs(e.deltaY)) {
                e.currentTarget.scrollLeft += e.deltaY;
              }
            }}
            sx={{
              display: 'flex',
              flex: 1,
              minWidth: 0,
              gap: 1,
              flexWrap: 'nowrap',
              overflowX: 'auto',
              maxWidth: '100%',
              pb: 0.5,
              scrollbarWidth: 'thin',
              '&::-webkit-scrollbar': {
                height: 4
              },
              '&::-webkit-scrollbar-track': {
                background: 'transparent'
              },
              '&::-webkit-scrollbar-thumb': {
                backgroundColor: 'rgba(100, 116, 139, 0.25)',
                borderRadius: 4
              },
              '&::-webkit-scrollbar-thumb:hover': {
                backgroundColor: 'rgba(100, 116, 139, 0.45)'
              },
              WebkitOverflowScrolling: 'touch',
              '& > button': {
                flexShrink: 0,
                whiteSpace: 'nowrap'
              }
            }}
          >
            <Button
              variant={courseViewTab === 'lectures' ? 'contained' : 'outlined'}
              size="small"
              startIcon={<Video size={15} />}
              onClick={() => setCourseViewTab('lectures')}
              aria-label="Course Lectures"
              sx={{
                textTransform: 'none',
                fontWeight: 700,
                fontSize: '0.82rem',
                borderRadius: 2,
                ...(courseViewTab === 'lectures'
                  ? { bgcolor: currentTheme.palette.primary, color: '#fff' }
                  : { color: currentTheme.palette.textSecondary, borderColor: currentTheme.palette.cardBorder, bgcolor: currentTheme.palette.cardBg })
              }}
            >
              Lectures ({filteredCourseLectures.length})
            </Button>
            <Button
              variant={courseViewTab === 'summary' ? 'contained' : 'outlined'}
              size="small"
              startIcon={<BookOpen size={15} />}
              onClick={() => setCourseViewTab('summary')}
              aria-label="Course Summary"
              sx={{
                textTransform: 'none',
                fontWeight: 700,
                fontSize: '0.82rem',
                borderRadius: 2,
                ...(courseViewTab === 'summary'
                  ? { bgcolor: currentTheme.palette.primary, color: '#fff' }
                  : { color: currentTheme.palette.textSecondary, borderColor: currentTheme.palette.cardBorder, bgcolor: currentTheme.palette.cardBg })
              }}
            >
              Course Summary
            </Button>
            <Button
              variant={courseViewTab === 'quiz' ? 'contained' : 'outlined'}
              size="small"
              startIcon={<Award size={15} />}
              onClick={() => setCourseViewTab('quiz')}
              aria-label="Course Quiz"
              sx={{
                textTransform: 'none',
                fontWeight: 700,
                fontSize: '0.82rem',
                borderRadius: 2,
                ...(courseViewTab === 'quiz'
                  ? { bgcolor: currentTheme.palette.primary, color: '#fff' }
                  : { color: currentTheme.palette.textSecondary, borderColor: currentTheme.palette.cardBorder, bgcolor: currentTheme.palette.cardBg })
              }}
            >
              Course Quiz
            </Button>
            <Button
              variant={courseViewTab === 'tutor' ? 'contained' : 'outlined'}
              size="small"
              startIcon={<Sparkles size={15} />}
              onClick={() => setCourseViewTab('tutor')}
              aria-label="Course AI Tutor"
              sx={{
                textTransform: 'none',
                fontWeight: 700,
                fontSize: '0.82rem',
                borderRadius: 2,
                ...(courseViewTab === 'tutor'
                  ? { bgcolor: currentTheme.palette.primary, color: '#fff' }
                  : { color: currentTheme.palette.textSecondary, borderColor: currentTheme.palette.cardBorder, bgcolor: currentTheme.palette.cardBg })
              }}
            >
              Course Tutor
            </Button>
            <Button
              variant={courseViewTab === 'resources' || courseViewTab === 'library' ? 'contained' : 'outlined'}
              size="small"
              startIcon={<BookOpen size={15} />}
              onClick={() => setCourseViewTab('library')}
              aria-label="Course Library"
              sx={{
                textTransform: 'none',
                fontWeight: 700,
                fontSize: '0.82rem',
                borderRadius: 2,
                ...(courseViewTab === 'resources' || courseViewTab === 'library'
                  ? { bgcolor: currentTheme.palette.primary, color: '#fff' }
                  : { color: currentTheme.palette.textSecondary, borderColor: currentTheme.palette.cardBorder, bgcolor: currentTheme.palette.cardBg })
              }}
            >
              Library ({courseResources.length + (courseReadings?.length || 0)})
            </Button>
            <Button
              variant={courseViewTab === 'assignments' ? 'contained' : 'outlined'}
              size="small"
              startIcon={<FileCode size={15} />}
              onClick={() => {
                setAssignmentsResetSignal((n) => n + 1);
                setCourseViewTab('assignments');
              }}
              aria-label="Course Assignments"
              sx={{
                textTransform: 'none',
                fontWeight: 700,
                fontSize: '0.82rem',
                borderRadius: 2,
                ...(courseViewTab === 'assignments'
                  ? { bgcolor: currentTheme.palette.primary, color: '#fff' }
                  : { color: currentTheme.palette.textSecondary, borderColor: currentTheme.palette.cardBorder, bgcolor: currentTheme.palette.cardBg })
              }}
            >
              Assignments ({courseAssignments.assignments.length})
            </Button>
            <Button
              variant={courseViewTab === 'notes' ? 'contained' : 'outlined'}
              size="small"
              startIcon={<FileText size={15} />}
              onClick={() => setCourseViewTab('notes')}
              aria-label="Course Notes"
              sx={{
                textTransform: 'none',
                fontWeight: 700,
                fontSize: '0.82rem',
                borderRadius: 2,
                ...(courseViewTab === 'notes'
                  ? { bgcolor: currentTheme.palette.primary, color: '#fff' }
                  : { color: currentTheme.palette.textSecondary, borderColor: currentTheme.palette.cardBorder, bgcolor: currentTheme.palette.cardBg })
              }}
            >
              Notes ({courseNotes?.length || 0})
            </Button>
            <Button
              variant={courseViewTab === 'solves' || courseViewTab === 'quick-solves' ? 'contained' : 'outlined'}
              size="small"
              startIcon={<Zap size={15} style={{ fill: (courseViewTab === 'solves' || courseViewTab === 'quick-solves') ? '#ffd700' : 'none', color: '#ffd700' }} />}
              onClick={() => setCourseViewTab('solves')}
              aria-label="Course Quick Solves"
              sx={{
                textTransform: 'none',
                fontWeight: 700,
                fontSize: '0.82rem',
                borderRadius: 2,
                ...((courseViewTab === 'solves' || courseViewTab === 'quick-solves')
                  ? { bgcolor: currentTheme.palette.primary, color: '#fff' }
                  : { color: currentTheme.palette.textSecondary, borderColor: currentTheme.palette.cardBorder, bgcolor: currentTheme.palette.cardBg })
              }}
            >
              Quick Solves
            </Button>
            <Button
              variant={courseViewTab === 'calendar' ? 'contained' : 'outlined'}
              size="small"
              startIcon={<CalendarIcon size={15} />}
              onClick={() => setCourseViewTab('calendar')}
              aria-label="Course Calendar"
              sx={{
                textTransform: 'none',
                fontWeight: 700,
                fontSize: '0.82rem',
                borderRadius: 2,
                ...(courseViewTab === 'calendar'
                  ? { bgcolor: currentTheme.palette.primary, color: '#fff' }
                  : { color: currentTheme.palette.textSecondary, borderColor: currentTheme.palette.cardBorder, bgcolor: currentTheme.palette.cardBg })
              }}
            >
              Calendar
            </Button>
            <Button
              variant={courseViewTab === 'grades' ? 'contained' : 'outlined'}
              size="small"
              startIcon={<BarChart3 size={15} />}
              onClick={() => setCourseViewTab('grades')}
              aria-label="Course Grades"
              sx={{
                textTransform: 'none',
                fontWeight: 700,
                fontSize: '0.82rem',
                borderRadius: 2,
                ...(courseViewTab === 'grades'
                  ? { bgcolor: currentTheme.palette.primary, color: '#fff' }
                  : { color: currentTheme.palette.textSecondary, borderColor: currentTheme.palette.cardBorder, bgcolor: currentTheme.palette.cardBg })
              }}
            >
              Grades
            </Button>
            <Button
              variant={courseViewTab === 'forum' ? 'contained' : 'outlined'}
              size="small"
              startIcon={<MessageSquare size={15} />}
              onClick={() => setCourseViewTab('forum')}
              aria-label="Course Forum"
              sx={{
                textTransform: 'none',
                fontWeight: 700,
                fontSize: '0.82rem',
                borderRadius: 2,
                ...(courseViewTab === 'forum'
                  ? { bgcolor: currentTheme.palette.primary, color: '#fff' }
                  : { color: currentTheme.palette.textSecondary, borderColor: currentTheme.palette.cardBorder, bgcolor: currentTheme.palette.cardBg })
              }}
            >
              Forum
            </Button>
            <Button
              variant={courseViewTab === 'participants' ? 'contained' : 'outlined'}
              size="small"
              startIcon={<Users size={15} />}
              onClick={() => setCourseViewTab('participants')}
              aria-label="Course Participants"
              sx={{
                textTransform: 'none',
                fontWeight: 700,
                fontSize: '0.82rem',
                borderRadius: 2,
                ...(courseViewTab === 'participants'
                  ? { bgcolor: currentTheme.palette.primary, color: '#fff' }
                  : { color: currentTheme.palette.textSecondary, borderColor: currentTheme.palette.cardBorder, bgcolor: currentTheme.palette.cardBg })
              }}
            >
              Participants
            </Button>
            <Button
              variant={courseViewTab === 'syllabus' ? 'contained' : 'outlined'}
              size="small"
              startIcon={<Layers size={15} />}
              onClick={() => setCourseViewTab('syllabus')}
              aria-label="Course Syllabus & Progress"
              sx={{
                textTransform: 'none',
                fontWeight: 700,
                fontSize: '0.82rem',
                borderRadius: 2,
                ...(courseViewTab === 'syllabus'
                  ? { bgcolor: currentTheme.palette.primary, color: '#fff' }
                  : { color: currentTheme.palette.textSecondary, borderColor: currentTheme.palette.cardBorder, bgcolor: currentTheme.palette.cardBg })
              }}
            >
              Syllabus & Progress
            </Button>
            <Button
              variant={courseViewTab === 'rubrics' ? 'contained' : 'outlined'}
              size="small"
              startIcon={<Target size={15} />}
              onClick={() => setCourseViewTab('rubrics')}
              aria-label="Course Rubrics & Competencies"
              sx={{
                textTransform: 'none',
                fontWeight: 700,
                fontSize: '0.82rem',
                borderRadius: 2,
                ...(courseViewTab === 'rubrics'
                  ? { bgcolor: currentTheme.palette.primary, color: '#fff' }
                  : { color: currentTheme.palette.textSecondary, borderColor: currentTheme.palette.cardBorder, bgcolor: currentTheme.palette.cardBg })
              }}
            >
              Rubrics & Outcomes
            </Button>
            <Button
              variant={courseViewTab === 'workshops' ? 'contained' : 'outlined'}
              size="small"
              startIcon={<Megaphone size={15} />}
              onClick={() => setCourseViewTab('workshops')}
              aria-label="Course Workshops & Broadcasts"
              sx={{
                textTransform: 'none',
                fontWeight: 700,
                fontSize: '0.82rem',
                borderRadius: 2,
                ...(courseViewTab === 'workshops'
                  ? { bgcolor: currentTheme.palette.primary, color: '#fff' }
                  : { color: currentTheme.palette.textSecondary, borderColor: currentTheme.palette.cardBorder, bgcolor: currentTheme.palette.cardBg })
              }}
            >
              Workshops & Broadcasts
            </Button>
            {isTutor && (
              <>
                <Button
                  variant={courseViewTab === 'question-bank' ? 'contained' : 'outlined'}
                  size="small"
                  startIcon={<Database size={15} />}
                  onClick={() => setCourseViewTab('question-bank')}
                  aria-label="Course Question Bank"
                  sx={{
                    textTransform: 'none',
                    fontWeight: 700,
                    fontSize: '0.82rem',
                    borderRadius: 2,
                    ...(courseViewTab === 'question-bank'
                      ? { bgcolor: currentTheme.palette.primary, color: '#fff' }
                      : { color: currentTheme.palette.textSecondary, borderColor: currentTheme.palette.cardBorder, bgcolor: currentTheme.palette.cardBg })
                  }}
                >
                  Question Bank
                </Button>
                <Button
                  variant={courseViewTab === 'analytics' ? 'contained' : 'outlined'}
                  size="small"
                  startIcon={<Activity size={15} />}
                  onClick={() => setCourseViewTab('analytics')}
                  aria-label="Course Analytics"
                  sx={{
                    textTransform: 'none',
                    fontWeight: 700,
                    fontSize: '0.82rem',
                    borderRadius: 2,
                    ...(courseViewTab === 'analytics'
                      ? { bgcolor: currentTheme.palette.primary, color: '#fff' }
                      : { color: currentTheme.palette.textSecondary, borderColor: currentTheme.palette.cardBorder, bgcolor: currentTheme.palette.cardBg })
                  }}
                >
                  Analytics
                </Button>
              </>
            )}
          </Box>
        </Box>
      )}
      </Box>

      {/* LEVEL 1: COURSE CARDS VIEW & ACADEMIC CALENDAR & PREDICTED QUIZZES */}
      {!selectedCourse && (
        <QuizRemindersCard
          currentTheme={currentTheme}
          onSelectLecture={(vid, ts, cName) => {
            if (!vid) return;
            const targetCourse = cName || activeCourseData?.course_name || selectedCourse || null;
            if (typeof handleTranscribe === 'function') {
              handleTranscribe(vid, true, targetCourse, false, ts);
            }
            if (typeof handleCueClick === 'function' && ts) {
              setTimeout(() => handleCueClick(ts), 350);
            }
          }}
          selectedCourse={selectedCourse}
        />
      )}

      {!selectedCourse ? (
        <>
          {googleUser && (
            <CalendarAlertCard
              currentTheme={currentTheme}
              googleUser={googleUser}
              isTutor={isTutor}
              courses={filteredCourses}
              onOpenFullCalendar={onOpenFullCalendar}
              onSelectLecture={(vid, ts, cName) => {
                if (!vid) return;
                if (typeof handleTranscribe === 'function') {
                  handleTranscribe(vid, true, cName || null, false, ts);
                }
                if (typeof handleCueClick === 'function' && ts) {
                  setTimeout(() => handleCueClick(ts), 350);
                }
              }}
            />
          )}
          <CourseGrid
            filteredCourses={filteredCourses}
            handleSelectCourse={handleSelectCourse}
            handleDeleteCourse={isTutor ? handleDeleteCourse : null}
            handleRenameCourse={isTutor ? handleRenameCourse : null}
            handleTogglePin={handleTogglePin}
            librarySearch={librarySearch}
            currentTheme={currentTheme}
          />
        </>
      ) : (
        <>
          {courseViewTab === 'calendar' ? (
            /* LEVEL 2F: COURSE FULL CALENDAR & AI EXAM/TRANSCRIPT SCHEDULE */
            <CalendarView
              currentTheme={currentTheme}
              googleUser={googleUser}
              isTutor={isTutor}
              selectedCourse={activeCourseData?.course_name || toCanonicalCourseName(selectedCourse)}
              courses={filteredCourses}
              embeddedInCourse={true}
              onSelectLecture={(vid, ts, cName) => {
                if (!vid) return;
                const targetCourse = cName || activeCourseData?.course_name || selectedCourse || null;
                if (typeof handleTranscribe === 'function') {
                  handleTranscribe(vid, true, targetCourse, false, ts);
                }
                if (typeof handleCueClick === 'function' && ts) {
                  setTimeout(() => handleCueClick(ts), 350);
                }
              }}
            />
          ) : courseViewTab === 'summary' ? (
        /* LEVEL 2E: COURSE EXECUTIVE SUMMARY */
        <CourseSummary
          courseName={activeCourseData?.course_name || toCanonicalCourseName(selectedCourse)}
          lectureCount={filteredCourseLectures.length || activeCourseData?.lecture_count || 0}
          summaryData={courseSummary.summaryData}
          loading={courseSummary.loading}
          error={courseSummary.error}
          thinkingSteps={courseSummary.thinkingSteps}
          elapsedMs={courseSummary.elapsedMs}
          fetchSummary={courseSummary.fetchSummary}
          regenerateSummary={courseSummary.regenerateSummary}
          isTutor={isTutor}
          handleSelectLecture={(vid, cName, ts) => {
            if (vid) {
              const tParam = ts ? `?t=${encodeURIComponent(ts)}` : '';
              handleTranscribe(`${vid}${tParam}`, false, cName, false, ts);
              if (typeof handleCueClick === 'function' && ts) {
                setTimeout(() => handleCueClick(ts), 350);
              }
            }
          }}
          currentTheme={currentTheme}
        />
      ) : courseViewTab === 'quiz' ? (
        /* LEVEL 2C: COURSE COMPREHENSIVE PRACTICE EXAM */
        <CourseQuiz
          courseName={activeCourseData?.course_name || toCanonicalCourseName(selectedCourse)}
          lectureCount={filteredCourseLectures.length || activeCourseData?.lecture_count || 0}
          quizData={courseQuiz.quizData}
          quizLoading={courseQuiz.quizLoading}
          quizGenerating={courseQuiz.quizGenerating}
          quizError={courseQuiz.quizError}
          selectedAnswers={courseQuiz.selectedAnswers}
          isCompleted={courseQuiz.isCompleted}
          score={courseQuiz.score}
          totalQuestions={courseQuiz.totalQuestions}
          answeredCount={courseQuiz.answeredCount}
          lectureBreakdown={courseQuiz.lectureBreakdown}
          fetchOrGenerateQuiz={courseQuiz.fetchOrGenerateQuiz}
          isTutor={isTutor}
          selectAnswer={courseQuiz.selectAnswer}
          clearAnswer={courseQuiz.clearAnswer}
          finishQuiz={courseQuiz.finishQuiz}
          resetQuiz={courseQuiz.resetQuiz}
          detailedExplanations={courseQuiz.detailedExplanations}
          explanationResponseTimes={courseQuiz.explanationResponseTimes}
          explanationMeta={courseQuiz.explanationMeta}
          quizResponseTimeMs={courseQuiz.quizResponseTimeMs}
          explanationLoading={courseQuiz.explanationLoading}
          expandedExplanation={courseQuiz.expandedExplanation}
          setExpandedExplanation={courseQuiz.setExpandedExplanation}
          fetchDetailedExplanation={courseQuiz.fetchDetailedExplanation}
          quizHistory={courseQuiz.quizHistory}
          historyLoading={courseQuiz.historyLoading}
          fetchQuizHistory={courseQuiz.fetchQuizHistory}
          loadPastQuiz={courseQuiz.loadPastQuiz}
          deleteQuizHistory={courseQuiz.deleteQuizHistory}
          reviewMode={courseQuiz.reviewMode}
          solveMode={courseQuiz.solveMode}
          enterSolveMode={courseQuiz.enterSolveMode}
          hasOfficialAnswerKey={courseQuiz.hasOfficialAnswerKey}
          aiSolvedCount={courseQuiz.aiSolvedCount}
          aiScore={courseQuiz.aiScore}
          applyAllAiAnswers={courseQuiz.applyAllAiAnswers}
          clearAllAnswers={courseQuiz.clearAllAnswers}
          solvingQuiz={courseQuiz.solvingQuiz}
          solvingQuestionId={courseQuiz.solvingQuestionId}
          solverSteps={courseQuiz.solverSteps}
          isTraceExpanded={courseQuiz.isTraceExpanded}
          setIsTraceExpanded={courseQuiz.setIsTraceExpanded}
          solverError={courseQuiz.solverError}
          clearSolverError={courseQuiz.clearSolverError}
          solveAllQuestions={courseQuiz.solveAllQuestions}
          solveSingleQuestion={courseQuiz.solveSingleQuestion}
          cancelSolve={courseQuiz.cancelSolve}
          replayingQuizId={courseQuiz.replayingQuizId}
          exitReplay={courseQuiz.exitReplay}
          timeLeft={courseQuiz.timeLeft}
          setTimeLeft={courseQuiz.setTimeLeft}
          autoSubmitted={courseQuiz.autoSubmitted}
          examStarted={courseQuiz.examStarted}
          startExam={courseQuiz.startExam}
          marksPerQuestion={courseQuiz.marksPerQuestion}
          totalMarks={courseQuiz.totalMarks}
          earnedMarks={courseQuiz.earnedMarks}
          quizSettings={courseQuiz.quizSettings}
          updateQuizSettings={courseQuiz.updateQuizSettings}
          setQuizSettings={courseQuiz.setQuizSettings}
          userEmail={googleUser?.email || 'anonymous'}
          handleSelectLecture={(vid, cName, ts) => {
            const tParam = ts ? `?t=${encodeURIComponent(ts)}` : '';
            handleTranscribe(`${vid}${tParam}`, false, cName, false, ts);
            if (typeof handleCueClick === 'function' && ts) {
              setTimeout(() => handleCueClick(ts), 350);
            }
          }}
          currentTheme={currentTheme}
          onBackToCourses={() => {
            if (typeof setSelectedCourse === 'function') setSelectedCourse(null);
            if (typeof navigateTo === 'function') navigateTo('/');
          }}
          onBackToCourseLectures={() => {
            if (typeof setCourseViewTab === 'function') setCourseViewTab('lectures');
          }}
        />
      ) : courseViewTab === 'tutor' ? (
        /* LEVEL 2D: COURSE-LEVEL AI TUTOR & EXAM PREPARATION */
        <CourseTutor
          courseName={activeCourseData?.course_name || toCanonicalCourseName(selectedCourse)}
          lectureCount={filteredCourseLectures.length || activeCourseData?.lecture_count || 0}
          messages={courseTutor.messages}
          input={courseTutor.input}
          setInput={courseTutor.setInput}
          loading={courseTutor.loading}
          error={courseTutor.error}
          sendMessage={courseTutor.sendMessage}
          clearHistory={courseTutor.clearHistory}
          deleteMessage={courseTutor.deleteMessage}
          copyText={courseTutor.copyText}
          copiedPromptId={courseTutor.copiedPromptId}
          copiedResponseId={courseTutor.copiedResponseId}
          chatEndRef={courseTutor.chatEndRef}
          chatInputRef={courseTutor.chatInputRef}
          handleSelectLecture={(vid, cName, ts) => handleTranscribe(vid, false, cName)}
          abortStream={courseTutor.abortStream}
          streamingStatus={courseTutor.streamingStatus}
          currentTheme={currentTheme}
        />
      ) : (courseViewTab === 'resources' || courseViewTab === 'library') ? (
        /* LEVEL 2B: COURSE LIBRARY & SUPPORTING BOOKS VIEW */
        <CourseLibrary
          courseResourcesLoading={courseResourcesLoading}
          courseResources={courseResources}
          courseReadings={courseReadings}
          courseReadingsLoading={courseReadingsLoading}
          isExtractingReadings={isExtractingReadings}
          triggerExtractReadings={isTutor ? triggerExtractReadings : null}
          handleRefreshReadingReader={handleRefreshReadingReader}
          handleDeleteCourseReading={isTutor ? handleDeleteCourseReading : null}
          searchReadingWeb={searchReadingWeb}
          searchLiterature={searchLiterature}
          addCourseReading={isTutor ? addCourseReading : null}
          googleUser={googleUser}
          isTutor={isTutor}
          userLibrary={userLibrary}
          selectedCourse={selectedCourse}
          activeCourseData={activeCourseData}
          openUploadModal={isTutor ? openUploadModal : null}
          openPreviewModal={openPreviewModal}
          handleDeleteResource={isTutor ? handleDeleteResource : null}
          handleRenameResource={handleRenameResource}
          courseNotes={courseNotes}
          courseNotesLoading={courseNotesLoading}
          onCreateNewNote={onCreateNewNote}
          onOpenNote={onOpenNote}
          onDeleteNote={onDeleteNote}
          currentTheme={currentTheme}
        />
      ) : courseViewTab === 'assignments' ? (
        /* LEVEL 2E: COURSE ASSIGNMENT PLANNER & SOLVER (TUTORS & STUDENTS) */
        <CourseAssignments
          courseName={activeCourseData?.course_name || toCanonicalCourseName(selectedCourse)}
          assignments={courseAssignments.assignments}
          loading={courseAssignments.loading}
          error={courseAssignments.error}
          uploading={courseAssignments.uploading}
          uploadError={courseAssignments.uploadError}
          onUploadAssignment={courseAssignments.uploadAssignment}
          onProvideDataset={courseAssignments.provideDataset}
          onSkipDataset={courseAssignments.skipDataset}
          onApproveAssignment={courseAssignments.approveAssignment}
          onFetchAnalysis={courseAssignments.fetchAssignmentAnalysis}
          onRegenerateAssignment={courseAssignments.regenerateAssignment}
          onDeleteAssignment={courseAssignments.deleteAssignment}
          onRefreshAssignments={courseAssignments.fetchAssignments}
          currentTheme={currentTheme}
          isTutor={isTutor}
          userEmail={googleUser?.email || ''}
          userName={googleUser?.name || ''}
          resetSignal={assignmentsResetSignal}
        />
      ) : courseViewTab === 'notes' ? (
        /* LEVEL 2N: COURSE NOTES & SCRATCHPADS TAB */
        <CourseNotesTab
          courseNotes={courseNotes}
          courseNotesLoading={courseNotesLoading}
          onCreateNewNote={onCreateNewNote}
          onOpenNote={onOpenNote}
          onDeleteNote={onDeleteNote}
          googleUser={googleUser}
          currentTheme={currentTheme}
        />
      ) : (courseViewTab === 'solves' || courseViewTab === 'quick-solves') ? (
        /* LEVEL 2QS: COURSE QUICK SOLVES & HANDWRITTEN EXAM ARCHIVE */
        <CourseQuickSolvesTab
          courseName={activeCourseData?.course_name || toCanonicalCourseName(selectedCourse)}
          userEmail={googleUser?.email || ''}
          currentTheme={currentTheme}
        />
      ) : courseViewTab === 'grades' ? (
        /* LEVEL 2G: CENTRALIZED COURSE GRADEBOOK & STUDENT SUBMISSIONS */
        <CourseGrades
          courseName={activeCourseData?.course_name || toCanonicalCourseName(selectedCourse)}
          isTutor={isTutor}
          userEmail={googleUser?.email || ''}
          userName={googleUser?.name || ''}
          currentTheme={currentTheme}
        />
      ) : courseViewTab === 'participants' ? (
        /* LEVEL 2H: COURSE ROSTER, ROLES & SELF-ENROLLMENT KEYS */
        <CourseParticipants
          courseName={activeCourseData?.course_name || toCanonicalCourseName(selectedCourse)}
          isTutor={isTutor}
          userEmail={googleUser?.email || ''}
          userName={googleUser?.name || ''}
          currentTheme={currentTheme}
        />
      ) : courseViewTab === 'forum' ? (
        /* LEVEL 2I: COURSE DISCUSSIONS / Q&A FORUM WITH TIMESTAMP DEEP-LINKS & AI TA */
        <CourseForum
          courseName={activeCourseData?.course_name || toCanonicalCourseName(selectedCourse)}
          lectures={filteredCourseLectures}
          isTutor={isTutor}
          userEmail={googleUser?.email || ''}
          userName={googleUser?.name || ''}
          onJumpToLecture={(vid, ts) => {
            if (!vid) return;
            const targetCourse = activeCourseData?.course_name || selectedCourse || null;
            if (typeof handleTranscribe === 'function') {
              handleTranscribe(vid, true, targetCourse, false, ts);
            }
            if (typeof handleCueClick === 'function' && ts) {
              setTimeout(() => handleCueClick(ts), 350);
            }
          }}
          currentTheme={currentTheme}
        />
      ) : courseViewTab === 'syllabus' ? (
        /* LEVEL 2J: MODULAR COURSE SYLLABUS SPINE & COMPLETION TRACKING */
        <CourseSyllabusSpine
          courseName={activeCourseData?.course_name || toCanonicalCourseName(selectedCourse)}
          lectures={filteredCourseLectures}
          isTutor={isTutor}
          userEmail={googleUser?.email || ''}
          onSelectLecture={(vid, cName) => {
            if (vid && typeof handleTranscribe === 'function') {
              handleTranscribe(vid, false, cName);
            }
          }}
          onNavigateTab={(tab) => setCourseViewTab(tab)}
          currentTheme={currentTheme}
        />
      ) : (courseViewTab === 'question-bank' && isTutor) ? (
        /* LEVEL 2K: DECOUPLED AI QUESTION BANK & CUSTOM QUIZ BUILDER */
        <CourseQuestionBank
          courseName={activeCourseData?.course_name || toCanonicalCourseName(selectedCourse)}
          lectures={filteredCourseLectures}
          isTutor={isTutor}
          userEmail={googleUser?.email || ''}
          onQuizPublished={() => {
            courseQuiz.fetchOrGenerateQuiz(false);
          }}
          currentTheme={currentTheme}
        />
      ) : (courseViewTab === 'analytics' && isTutor) ? (
        /* LEVEL 2L: INSTRUCTOR LEARNING ANALYTICS & AT-RISK AI EARLY-WARNING DASHBOARD */
        <CourseAnalytics
          courseName={activeCourseData?.course_name || toCanonicalCourseName(selectedCourse)}
          currentTheme={currentTheme}
        />
      ) : courseViewTab === 'rubrics' ? (
        /* LEVEL 2M: 2D GRADING RUBRICS & COURSE COMPETENCY MASTERY MATRIX */
        <CourseRubricsAndCompetencies
          courseName={activeCourseData?.course_name || toCanonicalCourseName(selectedCourse)}
          assignments={courseAssignments.assignments}
          isTutor={isTutor}
          userEmail={googleUser?.email || ''}
          currentTheme={currentTheme}
        />
      ) : courseViewTab === 'workshops' ? (
        /* LEVEL 2N: PEER REVIEW WORKSHOPS, OFFICIAL ANNOUNCEMENTS & AUDIT LOG */
        <CourseWorkshopsAndAnnouncements
          courseName={activeCourseData?.course_name || toCanonicalCourseName(selectedCourse)}
          isTutor={isTutor}
          userEmail={googleUser?.email || ''}
          userName={googleUser?.name || ''}
          currentTheme={currentTheme}
        />
      ) : (
        /* LEVEL 2A: INDIVIDUAL LECTURES IN SELECTED COURSE */
        <CourseLectures
          courseLoading={courseLoading}
          filteredCourseLectures={filteredCourseLectures}
          handleTranscribe={handleTranscribe}
          handleDeleteFromLibrary={isTutor ? handleDeleteFromLibrary : null}
          handleRenameLecture={isTutor ? handleRenameLecture : null}
          handleToggleLectureCompletion={handleToggleLectureCompletion}
          handleClearCourse={handleClearCourse}
          selectedCourse={selectedCourse}
          librarySearch={librarySearch}
          currentTheme={currentTheme}
          sortBy={lectureSortBy !== undefined ? lectureSortBy : sortBy}
          onSortChange={setLectureSortBy || onSortChange}
          statusFilter={lectureStatusFilter !== undefined ? lectureStatusFilter : statusFilter}
          onStatusFilterChange={setLectureStatusFilter || onStatusFilterChange}
          onOpenFullCalendar={() => setCourseViewTab('calendar')}
          googleUser={googleUser}
          courseSummaryData={courseSummary?.summaryData || null}
        />
      )}
        </>
      )}

      {/* Header Course Rename Dialog */}
      <CourseRenameDialog
        open={isHeaderRenameOpen}
        onClose={() => setIsHeaderRenameOpen(false)}
        course={activeCourseData || selectedCourse}
        onRename={handleHeaderRename}
        currentTheme={currentTheme}
      />
    </Box>
  );
}
