import React from 'react';
import {
  Box,
  Card,
  CardContent,
  CardActions,
  Typography,
  Chip,
  Button,
  IconButton,
  Tooltip,
  Divider,
  Paper,
  CircularProgress,
  FormControl,
  Select,
  MenuItem,
  Link
} from '@mui/material';
import {
  Video,
  ExternalLink,
  Trash2,
  BookOpen,
  ArrowLeft,
  ArrowUpDown,
  ArrowUp,
  ArrowDown,
  SlidersHorizontal,
  RotateCcw,
  CheckCircle2,
  Calendar as CalendarIcon,
  Clock,
  Sparkles,
  Edit2
} from 'lucide-react';
import GoogleDriveIcon from '../common/GoogleDriveIcon';
import LectureRenameDialog from '../lecture/LectureRenameDialog';
import { API_BASE } from '../../utils/constants';
import { extractVideoId } from '../../utils/formatters';
import { normalizeCourseSlug } from '../../utils/routing';
import LinkBehavior from '../common/LinkBehavior';
import { filterCourseUpcomingEvents, getEventBadgeDate } from '../calendar/CalendarAlertCard';
import {
  SORT_OPTIONS,
  STATUS_FILTERS,
  filterAndSortLectures,
  isLectureCompleted,
  isLectureInProgress,
  getLectureProgress
} from '../../utils/lectureSort';

export function cleanTopicTag(raw) {
  if (!raw || typeof raw !== 'string') return '';
  const t = raw.trim().replace(/\s+/g, ' ');
  if (t.length < 2 || t.length > 32) return '';
  return t;
}

export function extractLectureTopics(item, courseSummaryData = null, slmTopicsByVideo = null, maxTopics = 4) {
  if (!item || typeof item !== 'object') return [];
  const topics = [];
  const seenLower = new Set();

  const addTopic = (candidate) => {
    if (topics.length >= maxTopics || candidate == null) return;
    const tag = cleanTopicTag(String(candidate));
    if (!tag) return;
    const low = tag.toLowerCase();
    if (seenLower.has(low)) return;
    seenLower.add(low);
    topics.push(tag);
  };

  // 1. Explicit SLM-generated topics on the lecture object
  const explicit = item.topics || item.key_topics;
  if (Array.isArray(explicit)) {
    for (const t of explicit) {
      if (typeof t === 'string') addTopic(t);
      else if (t && typeof t === 'object') addTopic(t.topic || t.title || t.name);
    }
  }

  const vid = String(item.video_id || item.videoId || '').trim();

  // 2. Topics fetched from the SLM /api/course/lectures/topics endpoint
  if (vid && slmTopicsByVideo && Array.isArray(slmTopicsByVideo[vid])) {
    for (const t of slmTopicsByVideo[vid]) {
      addTopic(t);
    }
  }

  // 3. Persisted SLM/LLM topics on matching courseSummaryData.lecture_summaries entry
  const lecSummaries = courseSummaryData?.lecture_summaries || courseSummaryData?.summary?.lecture_summaries;
  if (Array.isArray(lecSummaries) && lecSummaries.length > 0 && topics.length < maxTopics) {
    const itemTitle = String(item.video_title || item.title || '').trim().toLowerCase();
    let courseSummaryEntry = null;
    if (vid) {
      courseSummaryEntry = lecSummaries.find((entry) => {
        const entryVid = String(entry?.video_id || entry?.lecture_id || entry?.videoId || '').trim();
        return entryVid && entryVid === vid;
      }) || null;
    }
    if (!courseSummaryEntry && itemTitle) {
      courseSummaryEntry = lecSummaries.find((entry) => {
        const entryTitle = String(entry?.lecture_title || entry?.title || '').trim().toLowerCase();
        return entryTitle && (entryTitle === itemTitle || entryTitle.includes(itemTitle) || itemTitle.includes(entryTitle));
      }) || null;
    }
    if (courseSummaryEntry) {
      const entryTopics = courseSummaryEntry.topics || courseSummaryEntry.key_topics;
      if (Array.isArray(entryTopics)) {
        for (const t of entryTopics) addTopic(t);
      }
    }
  }

  return topics.slice(0, maxTopics);
}

export default function CourseLectures({
  courseLoading,
  filteredCourseLectures = [],
  handleTranscribe,
  handleDeleteFromLibrary,
  handleRenameLecture,
  handleToggleLectureCompletion,
  handleClearCourse,
  selectedCourse,
  librarySearch = '',
  currentTheme,
  sortBy: externalSortBy,
  onSortChange: externalOnSortChange,
  statusFilter: externalStatusFilter,
  onStatusFilterChange: externalOnStatusFilterChange,
  onOpenFullCalendar,
  googleUser,
  courseSummaryData = null
}) {
  const [lectureToRename, setLectureToRename] = React.useState(null);
  const [slmTopicsByVideo, setSlmTopicsByVideo] = React.useState({});
  const requestedTopicVidsRef = React.useRef(new Set());

  React.useEffect(() => {
    if (!Array.isArray(filteredCourseLectures) || filteredCourseLectures.length === 0) return;
    const missingVids = [];
    for (const item of filteredCourseLectures) {
      const vid = String(item?.video_id || item?.videoId || '').trim();
      if (!vid || requestedTopicVidsRef.current.has(vid)) continue;
      const existing = extractLectureTopics(item, courseSummaryData, slmTopicsByVideo);
      if (existing.length === 0) {
        missingVids.push(vid);
      }
    }
    if (missingVids.length === 0) return;

    missingVids.forEach((v) => requestedTopicVidsRef.current.add(v));
    let isMounted = true;

    fetch(`${API_BASE}/api/course/lectures/topics`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        course_name: selectedCourse || '',
        video_ids: missingVids,
        user_email: googleUser?.email || null
      })
    })
      .then((res) => (res && res.ok ? res.json() : null))
      .then((data) => {
        if (isMounted && data?.topics && typeof data.topics === 'object') {
          setSlmTopicsByVideo((prev) => ({ ...prev, ...data.topics }));
        }
      })
      .catch(() => {});

    return () => {
      isMounted = false;
    };
  }, [filteredCourseLectures, selectedCourse, courseSummaryData, googleUser?.email]);
  const [internalSortBy, setInternalSortBy] = React.useState('title_desc');
  const [internalStatusFilter, setInternalStatusFilter] = React.useState('all');
  const [pulseData, setPulseData] = React.useState({ nextEvent: null, nextQuiz: null, loading: false });

  React.useEffect(() => {
    if (!selectedCourse) return;
    let isMounted = true;
    setPulseData((prev) => ({ ...prev, loading: true }));

    const loadPulseData = async () => {
      try {
        const [calRes, quizRes] = await Promise.allSettled([
          fetch(`${API_BASE}/api/calendar/events?days=90&course=${encodeURIComponent(selectedCourse)}`),
          fetch(`${API_BASE}/api/reminders/upcoming-quizzes?status=active`)
        ]);

        let matchedEvent = null;
        let matchedQuiz = null;

        if (calRes.status === 'fulfilled' && calRes.value.ok) {
          const calJson = await calRes.value.json();
          const upcoming = filterCourseUpcomingEvents(calJson, selectedCourse);
          matchedEvent = upcoming.length > 0 ? upcoming[0] : null;
        }

        if (quizRes.status === 'fulfilled' && quizRes.value.ok) {
          const quizJson = await quizRes.value.json();
          const quizzes = quizJson?.quizzes || [];
          matchedQuiz = quizzes.find((q) => {
            const slug = q.course_slug || q.courseSlug || '';
            const name = q.course_name || q.courseName || '';
            return slug.toLowerCase().includes(selectedCourse.toLowerCase()) ||
                   name.toLowerCase().includes(selectedCourse.toLowerCase());
          }) || null;
        }

        if (isMounted) {
          setPulseData({ nextEvent: matchedEvent, nextQuiz: matchedQuiz, loading: false });
        }
      } catch (err) {
        if (isMounted) {
          setPulseData((prev) => ({ ...prev, loading: false }));
        }
      }
    };

    loadPulseData();
    return () => { isMounted = false; };
  }, [selectedCourse]);

  const sortBy = externalSortBy !== undefined ? externalSortBy : internalSortBy;
  const setSortBy = externalOnSortChange || setInternalSortBy;

  const statusFilter = externalStatusFilter !== undefined ? externalStatusFilter : internalStatusFilter;
  const setStatusFilter = externalOnStatusFilterChange || setInternalStatusFilter;

  // Compute status counts for the current lecture list
  const statusCounts = React.useMemo(() => {
    let inProgress = 0;
    let completed = 0;
    let unwatched = 0;
    for (const item of filteredCourseLectures) {
      if (isLectureCompleted(item)) {
        completed++;
      } else if (isLectureInProgress(item)) {
        inProgress++;
      } else {
        unwatched++;
      }
    }
    return {
      all: filteredCourseLectures.length,
      in_progress: inProgress,
      completed,
      unwatched
    };
  }, [filteredCourseLectures]);

  // Overall course progress
  const totalLectures = filteredCourseLectures.length;
  const completedLectures = statusCounts.completed;
  const inProgressLectures = statusCounts.in_progress;
  const courseOverallProgress = React.useMemo(() => {
    if (!totalLectures) return 0;
    const sumPct = filteredCourseLectures.reduce((acc, item) => acc + getLectureProgress(item), 0);
    return Math.min(100, Math.max(0, Math.round(sumPct / totalLectures)));
  }, [filteredCourseLectures, totalLectures]);

  // Displayed lectures with sorting and filtering applied
  const displayedLectures = React.useMemo(() => {
    return filterAndSortLectures(filteredCourseLectures, {
      status: statusFilter,
      sortBy: sortBy
    });
  }, [filteredCourseLectures, statusFilter, sortBy]);

  const isAscending = sortBy.endsWith('_asc');

  const toggleSortDirection = () => {
    if (sortBy === 'title_desc' || sortBy === 'title') setSortBy('title_asc');
    else if (sortBy === 'title_asc') setSortBy('title_desc');
    else if (sortBy === 'date_desc') setSortBy('date_asc');
    else if (sortBy === 'date_asc') setSortBy('date_desc');
    else if (sortBy === 'progress_desc') setSortBy('progress_asc');
    else if (sortBy === 'progress_asc') setSortBy('progress_desc');
    else if (sortBy === 'duration_desc') setSortBy('duration_asc');
    else if (sortBy === 'duration_asc') setSortBy('duration_desc');
    else setSortBy('title_desc');
  };

  const handleQuickSort = (baseField) => {
    if (baseField === 'title') {
      if (sortBy === 'title_desc' || sortBy === 'title') setSortBy('title_asc');
      else setSortBy('title_desc');
    } else if (baseField === 'date') {
      if (sortBy === 'date_desc') setSortBy('date_asc');
      else setSortBy('date_desc');
    } else if (baseField === 'progress') {
      if (sortBy === 'progress_desc') setSortBy('progress_asc');
      else setSortBy('progress_desc');
    } else if (baseField === 'duration') {
      if (sortBy === 'duration_desc') setSortBy('duration_asc');
      else setSortBy('duration_desc');
    }
  };

  if (courseLoading) {
    return (
      <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', py: 8 }}>
        <CircularProgress size={36} sx={{ color: currentTheme.palette.primary, mb: 2 }} />
        <Typography variant="body2" sx={{ color: currentTheme.palette.textSecondary }}>
          Loading course lectures...
        </Typography>
      </Box>
    );
  }

  if (filteredCourseLectures.length === 0) {
    return (
      <Paper
        elevation={0}
        sx={{
          p: 6,
          textAlign: 'center',
          bgcolor: currentTheme.palette.cardBg,
          border: `1px dashed ${currentTheme.palette.cardBorder}`,
          borderRadius: 3,
          boxShadow: currentTheme.palette.cardShadow
        }}
      >
        <BookOpen size={48} color={currentTheme.palette.primary} style={{ margin: '0 auto 16px', opacity: 0.85 }} />
        <Typography variant="h6" sx={{ color: currentTheme.palette.textPrimary, fontWeight: 700, mb: 1 }}>
          No matching lectures in this course
        </Typography>
        <Typography variant="body2" sx={{ color: currentTheme.palette.textSecondary, maxWidth: 460, mx: 'auto', mb: 2 }}>
          {librarySearch ? `No lectures matched "${librarySearch}".` : 'No lectures in this course yet.'}
        </Typography>
        <Button
          variant="outlined"
          size="small"
          startIcon={<ArrowLeft size={16} />}
          onClick={handleClearCourse}
          sx={{ textTransform: 'none', fontWeight: 600 }}
        >
          Back to All Courses
        </Button>
      </Paper>
    );
  }

  return (
    <Box sx={{ width: '100%' }}>
      {/* UNIFIED COURSE OVERVIEW: PROGRESS, KEY DATES, PREDICTED QUIZZES */}
      <Box
        sx={{
          mb: 2.5,
          p: 2,
          borderRadius: 3,
          bgcolor: currentTheme.palette.cardBg,
          border: `1px solid ${currentTheme.palette.cardBorder}`,
          boxShadow: currentTheme.palette.cardShadow,
          display: 'grid',
          gridTemplateColumns: { xs: '1fr', md: '1.05fr 1fr 1.05fr' },
          gap: { xs: 2, md: 2.5 },
          alignItems: 'stretch'
        }}
      >
        {/* Section 1: Course Progress */}
        <Box sx={{ display: 'flex', flexDirection: 'column', justifyContent: 'space-between', pr: { md: 2 }, borderRight: { md: `1px solid var(--border-color)` } }}>
          <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1 }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              <Box
                sx={{
                  width: 30,
                  height: 30,
                  borderRadius: '8px',
                  bgcolor: courseOverallProgress === 100 ? 'rgba(16, 185, 129, 0.12)' : 'var(--highlight-bg)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  border: `1px solid ${courseOverallProgress === 100 ? 'rgba(16, 185, 129, 0.25)' : 'var(--badge-border)'}`
                }}
              >
                <CheckCircle2 size={16} color={courseOverallProgress === 100 ? '#10b981' : currentTheme.palette.primary} />
              </Box>
              <Typography component="div" sx={{ fontWeight: 800, fontSize: '0.88rem', color: currentTheme.palette.textPrimary, lineHeight: 1.2 }}>
                Course Progress
              </Typography>
            </Box>
            <Typography component="div" sx={{ fontWeight: 800, fontSize: '0.98rem', color: courseOverallProgress === 100 ? '#10b981' : currentTheme.palette.primary }}>
              {courseOverallProgress}%
            </Typography>
          </Box>

          <Box sx={{ width: '100%', height: 6, borderRadius: 3, bgcolor: 'var(--border-color)', overflow: 'hidden', mb: 0.8 }}>
            <Box
              sx={{
                width: `${courseOverallProgress}%`,
                height: '100%',
                bgcolor: courseOverallProgress === 100 ? '#10b981' : currentTheme.palette.primary,
                transition: 'width 0.4s ease'
              }}
            />
          </Box>

          <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 1 }}>
            <Typography variant="caption" sx={{ color: currentTheme.palette.textSecondary, fontSize: '0.74rem' }}>
              {completedLectures} of {totalLectures} {totalLectures === 1 ? 'lecture' : 'lectures'} completed
              {inProgressLectures > 0 ? ` • ${inProgressLectures} in progress` : ''}
            </Typography>
            {completedLectures === totalLectures && totalLectures > 0 && (
              <Chip
                size="small"
                icon={<CheckCircle2 size={13} color="#10b981" />}
                label="Course Completed"
                data-testid="course-completed-badge"
                sx={{
                  height: 20,
                  fontSize: '0.68rem',
                  fontWeight: 700,
                  bgcolor: 'rgba(16, 185, 129, 0.12)',
                  color: '#10b981',
                  border: '1px solid rgba(16, 185, 129, 0.3)',
                  '& .MuiChip-label': { px: 0.8 },
                  '& .MuiChip-icon': { ml: 0.5, mr: -0.2 }
                }}
              />
            )}
          </Box>
        </Box>

        {/* Section 2: Key Dates & Next Deadline */}
        <Box sx={{ display: 'flex', flexDirection: 'column', justifyContent: 'space-between', pr: { md: 2 }, borderRight: { md: `1px solid var(--border-color)` } }}>
          <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 0.8 }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              <Box
                sx={{
                  width: 30,
                  height: 30,
                  borderRadius: '8px',
                  bgcolor: 'rgba(59, 130, 246, 0.12)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  border: '1px solid rgba(59, 130, 246, 0.25)'
                }}
              >
                <CalendarIcon size={16} color="#3b82f6" />
              </Box>
              <Typography component="div" sx={{ fontWeight: 800, fontSize: '0.88rem', color: currentTheme.palette.textPrimary, lineHeight: 1.2 }}>
                Key Dates
              </Typography>
            </Box>
            {onOpenFullCalendar && (
              <Button
                size="small"
                onClick={onOpenFullCalendar}
                sx={{ textTransform: 'none', fontSize: '0.72rem', fontWeight: 700, p: 0, minWidth: 'auto', color: currentTheme.palette.primary }}
              >
                Calendar →
              </Button>
            )}
          </Box>

          {pulseData.nextEvent ? (() => {
            const badge = getEventBadgeDate(pulseData.nextEvent);
            return (
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.2, bgcolor: 'var(--highlight-bg)', px: 1.2, py: 0.8, borderRadius: 1.5, border: '1px solid var(--badge-border)' }}>
                {/* Date Badge: Top day number, bottom red uppercase month */}
                <Box
                  sx={{
                    width: 38,
                    minWidth: 38,
                    height: 38,
                    borderRadius: '8px',
                    bgcolor: currentTheme?.palette?.mode === 'dark' ? 'rgba(255, 255, 255, 0.06)' : '#f3f4f6',
                    display: 'flex',
                    flexDirection: 'column',
                    alignItems: 'center',
                    justifyContent: 'center',
                    flexShrink: 0
                  }}
                >
                  <Typography
                    sx={{
                      fontSize: '0.95rem',
                      fontWeight: 800,
                      lineHeight: 1,
                      color: currentTheme?.palette?.textPrimary || '#0f172a'
                    }}
                  >
                    {badge.day}
                  </Typography>
                  <Typography
                    sx={{
                      fontSize: '0.55rem',
                      fontWeight: 800,
                      lineHeight: 1,
                      mt: '2px',
                      color: '#ef4444',
                      letterSpacing: '0.3px'
                    }}
                  >
                    {badge.month}
                  </Typography>
                </Box>
                <Box sx={{ minWidth: 0, flex: 1 }}>
                  <Typography variant="body2" sx={{ fontWeight: 700, fontSize: '0.78rem', color: currentTheme?.palette?.textPrimary, noWrap: true, textOverflow: 'ellipsis', overflow: 'hidden' }}>
                    {pulseData.nextEvent.title}
                  </Typography>
                  <Typography variant="caption" sx={{ color: currentTheme?.palette?.textSecondary, fontSize: '0.7rem', display: 'flex', alignItems: 'center', gap: 0.5, mt: 0.2 }}>
                    <Clock size={11} />
                    {badge.time || pulseData.nextEvent.date_formatted || pulseData.nextEvent.start_time_formatted || 'Upcoming event'}
                  </Typography>
                </Box>
              </Box>
            );
          })() : (
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.8, color: currentTheme?.palette?.textSecondary, py: 0.5 }}>
              <Typography variant="caption" sx={{ fontSize: '0.75rem', fontStyle: 'italic' }}>
                No upcoming key dates for this course.
              </Typography>
            </Box>
          )}
        </Box>

        {/* Section 3: Predicted Quiz Announcement */}
        <Box sx={{ display: 'flex', flexDirection: 'column', justifyContent: 'space-between' }}>
          <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 0.8 }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              <Box
                sx={{
                  width: 30,
                  height: 30,
                  borderRadius: '8px',
                  bgcolor: 'rgba(234, 88, 12, 0.12)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  border: '1px solid rgba(234, 88, 12, 0.25)'
                }}
              >
                <Sparkles size={16} color="#ea580c" />
              </Box>
              <Typography component="div" sx={{ fontWeight: 800, fontSize: '0.88rem', color: currentTheme.palette.textPrimary, lineHeight: 1.2 }}>
                Predicted Quiz
              </Typography>
            </Box>
            {pulseData.nextQuiz && (
              <Chip
                label={`${Math.round((pulseData.nextQuiz.confidence || 0.8) * 100)}% match`}
                size="small"
                sx={{ height: 18, fontSize: '0.65rem', fontWeight: 700, bgcolor: 'rgba(234, 88, 12, 0.1)', color: '#ea580c' }}
              />
            )}
          </Box>

          {pulseData.nextQuiz ? (
            <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1, bgcolor: 'var(--highlight-bg)', px: 1.2, py: 0.8, borderRadius: 1.5, border: '1px solid var(--badge-border)' }}>
              <Box sx={{ minWidth: 0, flex: 1 }}>
                <Typography variant="body2" sx={{ fontWeight: 700, fontSize: '0.78rem', color: currentTheme.palette.textPrimary, noWrap: true, textOverflow: 'ellipsis', overflow: 'hidden' }}>
                  {pulseData.nextQuiz.quiz_title || pulseData.nextQuiz.quizTitle || 'Upcoming Quiz'}
                </Typography>
                <Typography variant="caption" sx={{ color: currentTheme.palette.textSecondary, fontSize: '0.7rem' }}>
                  {pulseData.nextQuiz.predicted_date || (pulseData.nextQuiz.cue_time ? `Cue at ${pulseData.nextQuiz.cue_time}` : 'Predicted from lecture')}
                </Typography>
              </Box>
              <Button
                size="small"
                variant="outlined"
                onClick={() => {
                  const vid = pulseData.nextQuiz.video_id || pulseData.nextQuiz.videoId;
                  const ts = pulseData.nextQuiz.cue_time || pulseData.nextQuiz.cueTime;
                  if (typeof handleTranscribe === 'function' && vid) {
                    handleTranscribe(vid, true, selectedCourse, false, ts);
                  }
                }}
                sx={{
                  textTransform: 'none',
                  fontSize: '0.68rem',
                  fontWeight: 700,
                  py: 0.2,
                  px: 0.9,
                  height: 24,
                  minWidth: 'auto',
                  borderRadius: 1.5,
                  color: '#ea580c',
                  borderColor: 'rgba(234, 88, 12, 0.4)',
                  whiteSpace: 'nowrap',
                  '&:hover': { borderColor: '#ea580c', bgcolor: 'rgba(234, 88, 12, 0.08)' }
                }}
              >
                Jump to Cue
              </Button>
            </Box>
          ) : (
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.8, color: currentTheme.palette.textSecondary, py: 0.5 }}>
              <Typography variant="caption" sx={{ fontSize: '0.75rem', fontStyle: 'italic' }}>
                No upcoming quiz predictions
              </Typography>
            </Box>
          )}
        </Box>
      </Box>

      {/* COMPACT FILTER & SORT TOOLBAR */}
      <Box
        sx={{
          display: 'flex',
          flexDirection: { xs: 'column', md: 'row' },
          alignItems: { xs: 'stretch', md: 'center' },
          justifyContent: 'space-between',
          gap: 1.5,
          mb: 3,
          p: 1.25,
          px: 2,
          borderRadius: 2.5,
          bgcolor: currentTheme.palette.cardBg,
          border: `1px solid ${currentTheme.palette.cardBorder}`,
          boxShadow: currentTheme.palette.cardShadow
        }}
      >
        {/* Status Filters */}
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.8, flexWrap: 'wrap' }}>
          <Typography
            variant="caption"
            sx={{
              fontWeight: 800,
              color: currentTheme.palette.textSecondary,
              textTransform: 'uppercase',
              letterSpacing: '0.05em',
              fontSize: '0.7rem',
              mr: 0.4
            }}
          >
            Filter:
          </Typography>
          {STATUS_FILTERS.map((f) => {
            const count = statusCounts[f.value];
            const isSelected = statusFilter === f.value;
            return (
              <Chip
                key={f.value}
                label={`${f.label} (${count})`}
                size="small"
                clickable
                onClick={() => setStatusFilter(f.value)}
                aria-label={`Filter by ${f.label}`}
                sx={{
                  fontWeight: 700,
                  fontSize: '0.73rem',
                  height: 26,
                  cursor: 'pointer',
                  transition: 'all 0.15s ease',
                  ...(isSelected
                    ? {
                        bgcolor: currentTheme.palette.primary,
                        color: '#ffffff',
                        border: `1px solid ${currentTheme.palette.primary}`,
                        '&:hover': { bgcolor: currentTheme.palette.primaryHover }
                      }
                    : {
                        bgcolor: 'transparent',
                        color: currentTheme.palette.textSecondary,
                        border: `1px solid ${currentTheme.palette.cardBorder}`,
                        '&:hover': {
                          bgcolor: 'var(--highlight-bg)',
                          borderColor: currentTheme.palette.primary,
                          color: currentTheme.palette.primary
                        }
                      })
                }}
              />
            );
          })}
        </Box>

        {/* Sort Controls */}
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap', justifyContent: { xs: 'flex-start', md: 'flex-end' } }}>
          {/* Quick Sort Filter Chips */}
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.6 }}>
            <Chip
              label={`Title ${sortBy.startsWith('title') ? (isAscending ? 'A→Z' : 'Z→A') : ''}`.trim()}
              size="small"
              clickable
              onClick={() => handleQuickSort('title')}
              aria-label="Sort by Title"
              sx={{
                fontWeight: 700,
                fontSize: '0.72rem',
                height: 26,
                cursor: 'pointer',
                ...(sortBy.startsWith('title')
                  ? {
                      bgcolor: 'var(--highlight-bg)',
                      color: currentTheme.palette.primary,
                      border: `1px solid ${currentTheme.palette.primary}`
                    }
                  : {
                      bgcolor: 'transparent',
                      color: currentTheme.palette.textSecondary,
                      border: `1px solid ${currentTheme.palette.cardBorder}`,
                      '&:hover': { borderColor: currentTheme.palette.primary }
                    })
              }}
            />
            <Chip
              label={`Date ${sortBy.startsWith('date') ? (sortBy === 'date_desc' ? 'Newest' : 'Oldest') : ''}`.trim()}
              size="small"
              clickable
              onClick={() => handleQuickSort('date')}
              aria-label="Sort by Date"
              sx={{
                fontWeight: 700,
                fontSize: '0.72rem',
                height: 26,
                cursor: 'pointer',
                ...(sortBy.startsWith('date')
                  ? {
                      bgcolor: 'var(--highlight-bg)',
                      color: currentTheme.palette.primary,
                      border: `1px solid ${currentTheme.palette.primary}`
                    }
                  : {
                      bgcolor: 'transparent',
                      color: currentTheme.palette.textSecondary,
                      border: `1px solid ${currentTheme.palette.cardBorder}`,
                      '&:hover': { borderColor: currentTheme.palette.primary }
                    })
              }}
            />
            <Chip
              label="Progress"
              size="small"
              clickable
              onClick={() => handleQuickSort('progress')}
              aria-label="Sort by Progress"
              sx={{
                fontWeight: 700,
                fontSize: '0.72rem',
                height: 26,
                cursor: 'pointer',
                ...(sortBy.startsWith('progress')
                  ? {
                      bgcolor: 'var(--highlight-bg)',
                      color: currentTheme.palette.primary,
                      border: `1px solid ${currentTheme.palette.primary}`
                    }
                  : {
                      bgcolor: 'transparent',
                      color: currentTheme.palette.textSecondary,
                      border: `1px solid ${currentTheme.palette.cardBorder}`,
                      '&:hover': { borderColor: currentTheme.palette.primary }
                    })
              }}
            />
          </Box>

          <Divider orientation="vertical" flexItem sx={{ display: { xs: 'none', sm: 'block' }, mx: 0.3, borderColor: currentTheme.palette.cardBorder }} />

          {/* Sort Dropdown */}
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.8 }}>
            <Typography
              variant="caption"
              sx={{
                fontWeight: 800,
                color: currentTheme.palette.textSecondary,
                textTransform: 'uppercase',
                letterSpacing: '0.05em',
                fontSize: '0.7rem',
                display: { xs: 'none', lg: 'inline' }
              }}
            >
              Sort by:
            </Typography>
            <FormControl size="small">
              <Select
                value={sortBy}
                onChange={(e) => setSortBy(e.target.value)}
                displayEmpty
                inputProps={{ 'aria-label': 'Sort lectures', 'data-testid': 'lecture-sort-select' }}
                sx={{
                  height: 26,
                  fontSize: '0.75rem',
                  fontWeight: 600,
                  color: currentTheme.palette.textPrimary,
                  bgcolor: currentTheme.palette.cardBg,
                  borderRadius: 1.5,
                  minWidth: 140,
                  '& .MuiOutlinedInput-notchedOutline': {
                    borderColor: currentTheme.palette.cardBorder
                  },
                  '&:hover .MuiOutlinedInput-notchedOutline': {
                    borderColor: currentTheme.palette.primary
                  },
                  '&.Mui-focused .MuiOutlinedInput-notchedOutline': {
                    borderColor: currentTheme.palette.primary
                  }
                }}
              >
                {SORT_OPTIONS.map((opt) => (
                  <MenuItem key={opt.value} value={opt.value} sx={{ fontSize: '0.78rem', fontWeight: 500 }}>
                    {opt.label}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>

            <Tooltip title={isAscending ? 'Ascending (Click for Descending)' : 'Descending (Click for Ascending)'}>
              <IconButton
                size="small"
                onClick={toggleSortDirection}
                aria-label="Toggle sort direction"
                sx={{
                  border: `1px solid ${currentTheme.palette.cardBorder}`,
                  borderRadius: 1.5,
                  p: '3px',
                  color: currentTheme.palette.primary,
                  bgcolor: 'var(--highlight-bg)',
                  transition: 'all 0.15s ease',
                  '&:hover': {
                    borderColor: currentTheme.palette.primary,
                    transform: 'scale(1.05)'
                  }
                }}
              >
                {isAscending ? <ArrowUp size={14} /> : <ArrowDown size={14} />}
              </IconButton>
            </Tooltip>
          </Box>
        </Box>
      </Box>

      {/* EMPTY FILTERED STATE (when lectures exist but none match selected status filter) */}
      {displayedLectures.length === 0 ? (
        <Paper
          elevation={0}
          sx={{
            p: 5,
            textAlign: 'center',
            bgcolor: currentTheme.palette.cardBg,
            border: `1px dashed ${currentTheme.palette.cardBorder}`,
            borderRadius: 3,
            boxShadow: currentTheme.palette.cardShadow
          }}
        >
          <RotateCcw size={36} color={currentTheme.palette.primary} style={{ margin: '0 auto 12px', opacity: 0.85 }} />
          <Typography variant="subtitle1" sx={{ color: currentTheme.palette.textPrimary, fontWeight: 700, mb: 1 }}>
            No lectures found for filter &ldquo;{STATUS_FILTERS.find(f => f.value === statusFilter)?.label || statusFilter}&rdquo;
          </Typography>
          <Typography variant="body2" sx={{ color: currentTheme.palette.textSecondary, maxWidth: 440, mx: 'auto', mb: 2 }}>
            Try selecting a different filter or show all lectures in this course.
          </Typography>
          <Button
            variant="contained"
            size="small"
            onClick={() => setStatusFilter('all')}
            sx={{
              textTransform: 'none',
              fontWeight: 700,
              bgcolor: currentTheme.palette.primary,
              '&:hover': { bgcolor: currentTheme.palette.primaryHover }
            }}
          >
            Show All Lectures
          </Button>
        </Paper>
      ) : (
        /* LECTURES GRID */
        <Box
          sx={{
            display: 'grid',
            gridTemplateColumns: {
              xs: '1fr',
              sm: 'repeat(2, minmax(0, 1fr))',
              md: 'repeat(3, minmax(0, 1fr))'
            },
            gap: 3,
            width: '100%',
            alignItems: 'stretch'
          }}
        >
          {displayedLectures.map((item) => {
            const driveUrl = item.drive_folder_url || item.driveFolderUrl;
            const prog = item.progress;
            const progressPct = Math.min(100, Math.max(0, Math.round(getLectureProgress(item))));
            const isCompleted = isLectureCompleted(item);
            const hasProgress = isLectureInProgress(item) || isCompleted;
            const resumeTimestamp = prog?.last_timestamp || '00:00';
            const lectureTopics = extractLectureTopics(item, courseSummaryData, slmTopicsByVideo);
            const targetLectureParam = (
              item.video_url &&
              extractVideoId(item.video_url) &&
              !item.video_url.includes('moodle') &&
              !item.video_url.includes('learning.iiitdwd.ac.in') &&
              !item.video_url.includes('/mod/')
            )
              ? item.video_url
              : (item.video_id || item.video_url);

            const lectureCourse = selectedCourse || item.course_name || '';
            const lectureSlug = lectureCourse ? normalizeCourseSlug(lectureCourse) : '';
            const lectureHref = lectureSlug
              ? `/course/${lectureSlug}/lecture/${item.video_id}`
              : `/lecture/${item.video_id}`;
            const lectureAriaLabel = `Study ${item.video_title || item.title || `Lecture ${item.video_id}`}`;

            return (
              <Card
                key={item.video_id}
                onClick={(e) => {
                  if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;
                  if (e.target.closest('a, button')) return;
                  handleTranscribe(targetLectureParam, true, selectedCourse || item.course_name);
                }}
                sx={{
                  position: 'relative',
                  width: '100%',
                  height: '100%',
                  minWidth: 0,
                  boxSizing: 'border-box',
                  bgcolor: currentTheme.palette.cardBg,
                  border: isCompleted
                    ? '1.5px solid rgba(16, 185, 129, 0.4)'
                    : `1px solid ${currentTheme.palette.cardBorder}`,
                  borderRadius: 3,
                  boxShadow: isCompleted
                    ? '0 2px 10px rgba(16, 185, 129, 0.08)'
                    : currentTheme.palette.cardShadow,
                  transition: 'all 0.2s ease-in-out',
                  display: 'flex',
                  flexDirection: 'column',
                  cursor: 'pointer',
                  '&:hover': {
                    transform: 'translateY(-4px)',
                    borderColor: isCompleted ? '#10b981' : currentTheme.palette.primary,
                    boxShadow: currentTheme.palette.cardHoverShadow
                  }
                }}
              >
                <CardContent sx={{ flex: 1, p: 2.5, display: 'flex', flexDirection: 'column' }}>
                  <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1.5 }}>
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                      <Box sx={{
                        width: 32,
                        height: 32,
                        borderRadius: '8px',
                        bgcolor: isCompleted ? 'rgba(16, 185, 129, 0.12)' : 'var(--highlight-bg)',
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'center',
                        border: isCompleted ? '1px solid rgba(16, 185, 129, 0.3)' : '1px solid var(--badge-border)'
                      }}>
                        {isCompleted ? <CheckCircle2 size={16} color="#10b981" /> : <Video size={16} color={currentTheme.palette.primary} />}
                      </Box>
                      {isCompleted && (
                        <Chip
                          size="small"
                          label="Completed"
                          sx={{
                            height: 20,
                            fontSize: '0.66rem',
                            fontWeight: 700,
                            bgcolor: 'rgba(16, 185, 129, 0.12)',
                            color: '#10b981',
                            border: '1px solid rgba(16, 185, 129, 0.25)',
                            '& .MuiChip-label': { px: 0.8 }
                          }}
                        />
                      )}
                    </Box>
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, position: 'relative', zIndex: 2 }}>
                      {typeof handleToggleLectureCompletion === 'function' && (
                        <Tooltip title={isCompleted ? "Mark as Incomplete" : "Mark as Completed"}>
                          <IconButton
                            size="small"
                            aria-label={isCompleted ? "Mark as Incomplete" : "Mark as Completed"}
                            onClick={(e) => {
                              e.stopPropagation();
                              handleToggleLectureCompletion(item.video_id, isCompleted);
                            }}
                            sx={{
                              width: 28,
                              height: 28,
                              borderRadius: '6px',
                              color: isCompleted ? '#10b981' : '#64748b',
                              bgcolor: isCompleted ? 'rgba(16, 185, 129, 0.1)' : 'transparent',
                              border: isCompleted ? '1px solid rgba(16, 185, 129, 0.2)' : '1px solid transparent',
                              '&:hover': {
                                color: isCompleted ? '#059669' : '#10b981',
                                bgcolor: 'rgba(16, 185, 129, 0.15)'
                              }
                            }}
                          >
                            <CheckCircle2 size={15} />
                          </IconButton>
                        </Tooltip>
                      )}
                      {typeof handleRenameLecture === 'function' && (
                        <Tooltip title="Rename Lecture">
                          <IconButton
                            size="small"
                            aria-label="Rename Lecture"
                            onClick={(e) => {
                              e.stopPropagation();
                              setLectureToRename(item);
                            }}
                            sx={{
                              width: 28,
                              height: 28,
                              borderRadius: '6px',
                              color: '#64748b',
                              '&:hover': {
                                color: currentTheme.palette.primary,
                                bgcolor: 'var(--highlight-bg)'
                              }
                            }}
                          >
                            <Edit2 size={14} />
                          </IconButton>
                        </Tooltip>
                      )}
                      {driveUrl && (
                        <Tooltip title="Open in Google Drive">
                          <IconButton
                            size="small"
                            component="a"
                            href={driveUrl}
                            target="_blank"
                            rel="noreferrer"
                            aria-label="Open in Google Drive"
                            onClick={(e) => e.stopPropagation()}
                            sx={{
                              width: 28,
                              height: 28,
                              borderRadius: '6px',
                              bgcolor: 'var(--highlight-bg)',
                              border: '1px solid var(--badge-border)',
                              color: currentTheme.palette.primary,
                              '&:hover': {
                                transform: 'scale(1.1)',
                                borderColor: currentTheme.palette.primary
                              }
                            }}
                          >
                            <GoogleDriveIcon size={14} />
                          </IconButton>
                        </Tooltip>
                      )}
                      {typeof handleDeleteFromLibrary === 'function' && (
                        <Tooltip title="Remove from Course Library">
                          <IconButton
                            size="small"
                            aria-label="Remove from Course Library"
                            onClick={(e) => {
                              e.stopPropagation();
                              handleDeleteFromLibrary(item.video_id);
                            }}
                            sx={{
                              width: 28,
                              height: 28,
                              borderRadius: '6px',
                              color: '#64748b',
                              '&:hover': { color: '#ef4444', bgcolor: 'rgba(239, 68, 68, 0.1)' }
                            }}
                          >
                            <Trash2 size={15} />
                          </IconButton>
                        </Tooltip>
                      )}
                    </Box>
                  </Box>

                  <Typography
                    variant="h6"
                    sx={{
                      fontWeight: 700,
                      color: currentTheme.palette.textPrimary,
                      lineHeight: 1.4,
                      mt: 0.5,
                      fontSize: '1rem',
                      display: '-webkit-box',
                      WebkitLineClamp: 2,
                      WebkitBoxOrient: 'vertical',
                      overflow: 'hidden'
                    }}
                  >
                    <Link
                      component={LinkBehavior}
                      href={lectureHref}
                      underline="none"
                      color="inherit"
                      aria-label={lectureAriaLabel}
                      onClick={() => handleTranscribe(targetLectureParam, true, selectedCourse || item.course_name)}
                      sx={{
                        '&::after': {
                          content: '""',
                          position: 'absolute',
                          inset: 0,
                          zIndex: 1
                        }
                      }}
                    >
                      {item.video_title || item.title || `Lecture ${item.video_id}`}
                    </Link>
                  </Typography>

                  {lectureTopics.length > 0 && (
                    <Box
                      data-testid="lecture-topic-chips"
                      sx={{
                        display: 'flex',
                        flexWrap: 'wrap',
                        gap: 0.75,
                        mt: 1.25,
                        mb: 1.5
                      }}
                    >
                      {lectureTopics.map((topic) => (
                        <Chip
                          key={topic}
                          label={topic}
                          size="small"
                          data-testid="lecture-topic-chip"
                          sx={{
                            height: 22,
                            fontSize: '0.7rem',
                            fontWeight: 600,
                            bgcolor: 'var(--highlight-bg)',
                            color: currentTheme.palette.primary,
                            border: '1px solid var(--badge-border)',
                            borderRadius: '6px',
                            pointerEvents: 'none',
                            '& .MuiChip-label': {
                              px: 1,
                              py: 0
                            }
                          }}
                        />
                      ))}
                    </Box>
                  )}

                  <Box sx={{ mt: 'auto', pt: 1.5, borderTop: '1px dashed var(--border-color)' }}>
                    <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 0.5 }}>
                      <Typography
                        variant="caption"
                        sx={{
                          color: isCompleted ? '#10b981' : 'var(--text-secondary)',
                          fontSize: '0.72rem',
                          display: 'flex',
                          alignItems: 'center',
                          gap: 0.5,
                          fontWeight: isCompleted || hasProgress ? 600 : 500,
                          opacity: hasProgress ? 1 : 0.75
                        }}
                      >
                        ⏱️ {isCompleted ? 'Completed' : (hasProgress ? `Resume at ${resumeTimestamp}` : 'Not started')}
                      </Typography>
                      <Typography
                        variant="caption"
                        sx={{
                          color: isCompleted ? '#10b981' : (hasProgress ? currentTheme.palette.primary : 'var(--text-secondary)'),
                          fontWeight: 700,
                          fontSize: '0.72rem',
                          opacity: hasProgress ? 1 : 0.75
                        }}
                      >
                        {progressPct}%
                      </Typography>
                    </Box>
                    <Box
                      sx={{
                        width: '100%',
                        height: 4,
                        borderRadius: 2,
                        bgcolor: 'var(--border-color)',
                        overflow: 'hidden'
                      }}
                    >
                      <Box
                        sx={{
                          width: `${progressPct}%`,
                          height: '100%',
                          bgcolor: isCompleted ? '#10b981' : currentTheme.palette.primary,
                          transition: 'width 0.3s ease'
                        }}
                      />
                    </Box>
                  </Box>
                </CardContent>
              </Card>
            );
          })}
        </Box>
      )}

      {lectureToRename && (
        <LectureRenameDialog
          open={Boolean(lectureToRename)}
          onClose={() => setLectureToRename(null)}
          lecture={lectureToRename}
          onRename={handleRenameLecture}
          currentTheme={currentTheme}
        />
      )}
    </Box>
  );
}
