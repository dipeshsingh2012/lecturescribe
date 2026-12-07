import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent, within, waitFor } from '@testing-library/react';
import LecturePlayer from '../LecturePlayer';
import { LMS_THEMES } from '../../../store/themeStore';

const mockTheme = LMS_THEMES.academic;

describe('LecturePlayer', () => {
  it('returns null if activeData is not present', () => {
    const { container } = render(
      <LecturePlayer
        activeData={null}
        currentTheme={mockTheme}
      />
    );
    expect(container.firstChild).toBeNull();
  });

  it('renders video player, title, and upload button', () => {
    const handleCopyTranscript = vi.fn();
    const openUploadModal = vi.fn();
    const activeData = {
      videoId: '556677',
      title: 'Deep Learning Foundations',
      course_name: 'CS229',
      duration: '45:00',
      total_cues: 120
    };

    render(
      <LecturePlayer
        activeData={activeData}
        activeCourseData={{ course_name: 'CS229' }}
        selectedCourse="CS229"
        setSelectedCourse={vi.fn()}
        userLibrary={[]}
        effectiveCourses={[]}
        setActiveData={vi.fn()}
        navigateTo={vi.fn()}
        iframeRef={{ current: null }}
        copied={false}
        handleCopyTranscript={handleCopyTranscript}
        googleUser={{ email: 'student@example.com' }}
        openUploadModal={openUploadModal}
        lectureResources={[]}
        lectureResourcesLoading={false}
        handleDeleteResource={vi.fn()}
        currentTheme={mockTheme}
      />
    );

    expect(screen.getAllByText('Deep Learning Foundations')[0]).toBeInTheDocument();
    expect(screen.getByText('CS229')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Copy Transcript/i })).toBeNull();

    const uploadBtn = screen.getByRole('button', { name: /Upload Resource/i });
    expect(uploadBtn).toBeInTheDocument();
    fireEvent.click(uploadBtn);
    expect(openUploadModal).toHaveBeenCalledWith({
      videoId: '556677',
      courseName: 'CS229'
    });

    expect(screen.queryByText(/Cached \(0ms Re-generation\)/i)).toBeNull();
    expect(screen.queryByText(/Database Cache/i)).toBeNull();
    expect(screen.queryByText(/Instant Search/i)).toBeNull();
    expect(screen.queryByText(/Saved in Drive/i)).toBeNull();
    expect(document.querySelector('video')).toBeInTheDocument();
    expect(document.querySelector('iframe')).toBeNull();
  });

  it('renders "Saved in Drive" badge linking to Google Drive when drive_folder_url is present', () => {
    const activeData = {
      videoId: '556677',
      title: 'Deep Learning Foundations',
      course_name: 'CS229',
      duration: '45:00',
      total_cues: 120,
      drive_folder_url: 'https://drive.google.com/drive/folders/folder-xyz'
    };

    render(
      <LecturePlayer
        activeData={activeData}
        activeCourseData={{ course_name: 'CS229' }}
        selectedCourse="CS229"
        setSelectedCourse={vi.fn()}
        userLibrary={[]}
        effectiveCourses={[]}
        setActiveData={vi.fn()}
        navigateTo={vi.fn()}
        iframeRef={{ current: null }}
        copied={false}
        handleCopyTranscript={vi.fn()}
        googleUser={{ email: 'student@example.com' }}
        openUploadModal={vi.fn()}
        lectureResources={[]}
        lectureResourcesLoading={false}
        handleDeleteResource={vi.fn()}
        currentTheme={mockTheme}
      />
    );

    const driveBadge = screen.getByRole('link', { name: /Saved in Google Drive/i });
    expect(driveBadge).toBeInTheDocument();
    expect(driveBadge).toHaveAttribute('href', 'https://drive.google.com/drive/folders/folder-xyz');
    expect(driveBadge).toHaveAttribute('target', '_blank');
    expect(screen.getByText('Saved in Drive')).toBeInTheDocument();
  });

  it('offers transcript generation when the lecture has no transcript', () => {
    const handleGenerateTranscript = vi.fn();
    render(
      <LecturePlayer
        activeData={{ videoId: '123', title: 'No Captions', cues: [], transcript_available: false }}
        setSelectedCourse={vi.fn()}
        setActiveData={vi.fn()}
        navigateTo={vi.fn()}
        currentTheme={mockTheme}
        handleGenerateTranscript={handleGenerateTranscript}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /Generate transcript/i }));
    expect(handleGenerateTranscript).toHaveBeenCalledOnce();
  });

  it('hides transcript generation when cues are already available', () => {
    render(
      <LecturePlayer
        activeData={{ videoId: '123', title: 'Has Captions', cues: [{ time: '00:00', text: 'Hello' }] }}
        setSelectedCourse={vi.fn()}
        setActiveData={vi.fn()}
        navigateTo={vi.fn()}
        currentTheme={mockTheme}
        handleGenerateTranscript={vi.fn()}
      />
    );

    expect(screen.queryByRole('button', { name: /Generate transcript/i })).toBeNull();
  });

  it('renders breadcrumb with hovers and truncated styles for long course and lecture names', () => {
    const longData = {
      videoId: '998877',
      title: 'Applied Mathematics for Data Science and AI – Live Session 5 (30 / 9 / 2026)',
      course_name: 'Applied Mathematics for Data Science and AI',
      duration: '1:30:00',
      total_cues: 200
    };

    render(
      <LecturePlayer
        activeData={longData}
        activeCourseData={{ course_name: 'Applied Mathematics for Data Science and AI' }}
        selectedCourse="Applied Mathematics for Data Science and AI"
        setSelectedCourse={vi.fn()}
        userLibrary={[]}
        effectiveCourses={[]}
        setActiveData={vi.fn()}
        navigateTo={vi.fn()}
        iframeRef={{ current: null }}
        copied={false}
        handleCopyTranscript={vi.fn()}
        googleUser={null}
        openUploadModal={vi.fn()}
        lectureResources={[]}
        lectureResourcesLoading={false}
        handleDeleteResource={vi.fn()}
        currentTheme={mockTheme}
      />
    );

    const breadcrumbs = screen.getByRole('navigation', { name: /Breadcrumbs/i });
    expect(breadcrumbs).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Courses/i })).toBeInTheDocument();

    const courseBtn = screen.getByRole('link', { name: /Applied Mathematics for Data Science and AI/i });
    expect(courseBtn).toBeInTheDocument();
    expect(courseBtn).toHaveAttribute('aria-label', 'Applied Mathematics for Data Science and AI');

    const lectureTitle = within(breadcrumbs).getByText('Applied Mathematics for Data Science and AI – Live Session 5 (30 / 9 / 2026)');
    expect(lectureTitle).toBeInTheDocument();
    expect(lectureTitle).toHaveAttribute('aria-label', 'Applied Mathematics for Data Science and AI – Live Session 5 (30 / 9 / 2026)');
  });

  it('renders human-readable course name in breadcrumb and navigates using course_slug when selectedCourse is a slug', () => {
    const mockNavigateTo = vi.fn();
    const mockSetSelectedCourse = vi.fn();
    const activeData = {
      videoId: '1234158573',
      title: 'Machine Learning Paradigms Live Session -4 ( 8 / 10 / 2026)',
      course_name: 'Machine Learning Paradigms',
      course_slug: 'machine-learning-paradigms',
      duration: '1:30:00'
    };

    render(
      <LecturePlayer
        activeData={activeData}
        activeCourseData={null}
        selectedCourse="machine-learning-paradigms"
        setSelectedCourse={mockSetSelectedCourse}
        userLibrary={[]}
        effectiveCourses={[]}
        setActiveData={vi.fn()}
        navigateTo={mockNavigateTo}
        iframeRef={{ current: null }}
        copied={false}
        handleCopyTranscript={vi.fn()}
        googleUser={null}
        openUploadModal={vi.fn()}
        lectureResources={[]}
        lectureResourcesLoading={false}
        handleDeleteResource={vi.fn()}
        currentTheme={mockTheme}
      />
    );

    const breadcrumbs = screen.getByRole('navigation', { name: /Breadcrumbs/i });
    expect(breadcrumbs).toBeInTheDocument();

    // The breadcrumb course link must show the human-readable canonical title, NOT the slug
    const courseBtn = screen.getByRole('link', { name: 'Machine Learning Paradigms' });
    expect(courseBtn).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'machine-learning-paradigms' })).toBeNull();

    // Clicking the course button should navigate using the course_slug
    fireEvent.click(courseBtn);
    expect(mockNavigateTo).toHaveBeenCalledWith('/course/machine-learning-paradigms');
    expect(mockSetSelectedCourse).toHaveBeenCalledWith('Machine Learning Paradigms');
  });

  it('renders native video tag when gcs_video_url is present', () => {
    const activeData = {
      videoId: '1234158181',
      title: 'Introduction to AI in Healthcare Live session -3',
      course_name: 'Introduction to AI in Healthcare',
      duration: '1:00:00',
      total_cues: 50,
      cues: [{ time: '00:00', text: 'Welcome' }],
      gcs_video_url: 'https://storage.googleapis.com/lecturescribe-resources/video.mp4',
      captions_vtt_url: 'https://storage.googleapis.com/lecturescribe-resources/captions.vtt'
    };

    render(
      <LecturePlayer
        activeData={activeData}
        activeCourseData={{ course_name: 'Introduction to AI in Healthcare' }}
        selectedCourse="Introduction to AI in Healthcare"
        setSelectedCourse={vi.fn()}
        userLibrary={[]}
        effectiveCourses={[]}
        setActiveData={vi.fn()}
        navigateTo={vi.fn()}
        iframeRef={{ current: null }}
        copied={false}
        handleCopyTranscript={vi.fn()}
        googleUser={null}
        openUploadModal={vi.fn()}
        lectureResources={[]}
        lectureResourcesLoading={false}
        handleDeleteResource={vi.fn()}
        currentTheme={mockTheme}
      />
    );

    // Verify video tag is rendered instead of iframe
    const videoEl = document.querySelector('video');
    expect(videoEl).toBeInTheDocument();
    expect(videoEl).toHaveAttribute('src', 'https://storage.googleapis.com/lecturescribe-resources/video.mp4');

    const trackEl = document.querySelector('track');
    expect(trackEl).toBeInTheDocument();
    expect(trackEl).toHaveAttribute('src', 'https://storage.googleapis.com/lecturescribe-resources/captions.vtt');

    expect(document.querySelector('iframe')).toBeNull();
  });

  it('renders custom player controls with skip buttons, playback speed, and volume', () => {
    const activeData = {
      videoId: '1234158181',
      title: 'AI in Healthcare',
      course_name: 'AI in Healthcare',
      duration: '45:00',
      total_cues: 10,
      cues: [{ time: '00:00', text: 'Welcome' }],
      gcs_video_url: 'https://storage.googleapis.com/lecturescribe-resources/video.mp4',
      captions_vtt_url: 'https://storage.googleapis.com/lecturescribe-resources/captions.vtt'
    };

    render(
      <LecturePlayer
        activeData={activeData}
        currentTheme={mockTheme}
        iframeRef={{ current: document.createElement('video') }}
      />
    );

    // Play button & big center play button
    expect(screen.getByRole('button', { name: /Play Video/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^Play$/i })).toBeInTheDocument();

    // Skip backward / forward 10s buttons
    expect(screen.getByRole('button', { name: /Rewind 10 seconds/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Fast forward 10 seconds/i })).toBeInTheDocument();

    // Timeline Scrubber
    expect(screen.getByRole('slider', { name: /Video scrubber timeline/i })).toBeInTheDocument();

    // Playback Speed button
    const speedBtn = screen.getByRole('button', { name: /Playback speed/i });
    expect(speedBtn).toBeInTheDocument();
    expect(speedBtn).toHaveTextContent('1x');

    // Open speed menu and select 3x playback speed
    fireEvent.click(speedBtn);
    const speedOption25 = screen.getByRole('menuitem', { name: /2\.5x/i });
    expect(speedOption25).toBeInTheDocument();
    const speedOption3 = screen.getByRole('menuitem', { name: /3x/i });
    expect(speedOption3).toBeInTheDocument();
    fireEvent.click(speedOption3);
    expect(speedBtn).toHaveTextContent('3x');

    // Subtitles and Fullscreen buttons
    expect(screen.getByRole('button', { name: /Disable Subtitles/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Fullscreen/i })).toBeInTheDocument();
  });

  it('renders Cloud Storage uploading overlay and badge when is_uploading is true', () => {
    const activeData = {
      videoId: '1234751789',
      title: 'Distributed Systems Lecture 4',
      course_name: 'CS651',
      duration: '45:00',
      is_uploading: true,
      upload_stage: 'Transferring video stream to Cloud Storage...'
    };

    render(
      <LecturePlayer
        activeData={activeData}
        activeCourseData={{ course_name: 'CS651' }}
        selectedCourse="CS651"
        setSelectedCourse={vi.fn()}
        currentTheme={mockTheme}
        iframeRef={{ current: document.createElement('video') }}
      />
    );

    expect(screen.getByText(/Uploading Video to Cloud Storage/i)).toBeInTheDocument();
    expect(screen.getByText(/Transferring video stream to Cloud Storage\.\.\./i)).toBeInTheDocument();
    expect(screen.getByText(/Uploading to Cloud Storage\.\.\./i)).toBeInTheDocument();
  });

  it('renders previous and next lecture navigation buttons in the top header row and navigates properly', () => {
    const handleTranscribe = vi.fn();
    const lectures = [
      { video_id: 'lec-1', title: 'Lecture 1: Introduction', course_name: 'CS229' },
      { video_id: 'lec-2', title: 'Lecture 2: Linear Regression', course_name: 'CS229' },
      { video_id: 'lec-3', title: 'Lecture 3: Deep Learning', course_name: 'CS229' }
    ];

    const { rerender } = render(
      <LecturePlayer
        activeData={{ videoId: 'lec-2', title: 'Lecture 2: Linear Regression', course_name: 'CS229' }}
        activeCourseData={{ course_name: 'CS229', lectures }}
        selectedCourse="CS229"
        setSelectedCourse={vi.fn()}
        handleTranscribe={handleTranscribe}
        currentTheme={mockTheme}
        iframeRef={{ current: null }}
      />
    );

    // Counter shows 2 of 3
    expect(screen.getByText('2 of 3')).toBeInTheDocument();

    const prevBtn = screen.getByRole('link', { name: /Previous Lecture/i });
    const nextBtn = screen.getByRole('link', { name: /Next Lecture/i });

    expect(prevBtn).not.toBeDisabled();
    expect(nextBtn).not.toBeDisabled();

    fireEvent.click(prevBtn);
    expect(handleTranscribe).toHaveBeenCalledWith('lec-1', true, 'CS229');

    fireEvent.click(nextBtn);
    expect(handleTranscribe).toHaveBeenCalledWith('lec-3', true, 'CS229');

    // Rerender at the first lecture: Prev button should be disabled
    rerender(
      <LecturePlayer
        activeData={{ videoId: 'lec-1', title: 'Lecture 1: Introduction', course_name: 'CS229' }}
        activeCourseData={{ course_name: 'CS229', lectures }}
        selectedCourse="CS229"
        setSelectedCourse={vi.fn()}
        handleTranscribe={handleTranscribe}
        currentTheme={mockTheme}
        iframeRef={{ current: null }}
      />
    );

    expect(screen.getByRole('button', { name: /Previous Lecture/i })).toBeDisabled();
    expect(screen.getByRole('link', { name: /Next Lecture/i })).toHaveAttribute('href', '/course/cs229/lecture/lec-2');
    expect(screen.getByText('1 of 3')).toBeInTheDocument();

    // Rerender at the last lecture: Next button should be disabled
    rerender(
      <LecturePlayer
        activeData={{ videoId: 'lec-3', title: 'Lecture 3: Deep Learning', course_name: 'CS229' }}
        activeCourseData={{ course_name: 'CS229', lectures }}
        selectedCourse="CS229"
        setSelectedCourse={vi.fn()}
        handleTranscribe={handleTranscribe}
        currentTheme={mockTheme}
        iframeRef={{ current: null }}
      />
    );

    expect(screen.getByRole('link', { name: /Previous Lecture/i })).toHaveAttribute('href', '/course/cs229/lecture/lec-2');
    expect(screen.getByRole('button', { name: /Next Lecture/i })).toBeDisabled();
    expect(screen.getByText('3 of 3')).toBeInTheDocument();
  });

  it('renders Moodle LMS badge linking to Moodle when source_url is present', () => {
    const activeData = {
      videoId: '1234158181',
      title: 'Machine Learning Paradigms Live session -3',
      course_name: 'Machine Learning Paradigms',
      source_url: 'https://learning.iiitdwd.ac.in/mod/page/view.php?id=3111',
      duration: '1:00:00',
      cues: [{ time: '00:00', text: 'Welcome' }]
    };

    render(
      <LecturePlayer
        activeData={activeData}
        activeCourseData={{ course_name: 'Machine Learning Paradigms' }}
        selectedCourse="Machine Learning Paradigms"
        currentTheme={mockTheme}
        iframeRef={{ current: null }}
      />
    );

    const moodleLink = screen.getByRole('link', { name: /View on Moodle LMS/i });
    expect(moodleLink).toBeInTheDocument();
    expect(moodleLink).toHaveAttribute('href', 'https://learning.iiitdwd.ac.in/mod/page/view.php?id=3111');
    expect(moodleLink).toHaveAttribute('target', '_blank');
  });

  it('renders generic video source badge for YouTube and Udemy sources', () => {
    const youtubeData = {
      videoId: 'yt-123',
      title: 'Deep Learning Lecture 1',
      course_name: 'Deep Learning',
      source_url: 'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
      duration: '45:00',
      cues: [{ time: '00:00', text: 'Intro' }]
    };

    const { unmount } = render(
      <LecturePlayer
        activeData={youtubeData}
        activeCourseData={{ course_name: 'Deep Learning' }}
        selectedCourse="Deep Learning"
        currentTheme={mockTheme}
        iframeRef={{ current: null }}
      />
    );

    const ytLink = screen.getByRole('link', { name: /View on YouTube/i });
    expect(ytLink).toBeInTheDocument();
    expect(ytLink).toHaveAttribute('href', 'https://www.youtube.com/watch?v=dQw4w9WgXcQ');
    expect(ytLink).toHaveAttribute('target', '_blank');
    unmount();

    const udemyData = {
      videoId: 'udemy-456',
      title: 'Python for Data Science',
      course_name: 'Python',
      source_url: 'https://www.udemy.com/course/python-ds/lecture/1234',
      duration: '30:00',
      cues: [{ time: '00:00', text: 'Intro' }]
    };

    render(
      <LecturePlayer
        activeData={udemyData}
        activeCourseData={{ course_name: 'Python' }}
        selectedCourse="Python"
        currentTheme={mockTheme}
        iframeRef={{ current: null }}
      />
    );

    const udemyLink = screen.getByRole('link', { name: /View on Udemy/i });
    expect(udemyLink).toBeInTheDocument();
    expect(udemyLink).toHaveAttribute('href', 'https://www.udemy.com/course/python-ds/lecture/1234');
  });

  it('renders broken-video-moodle-fallback card when video stream errors and allows copying session title', async () => {
    const activeData = {
      videoId: '1234158181',
      title: 'Machine Learning Paradigms Live session -3',
      course_name: 'Machine Learning Paradigms',
      source_url: 'https://learning.iiitdwd.ac.in/mod/page/view.php?id=3111',
      duration: '1:00:00',
      cues: [{ time: '00:00', text: 'Welcome' }]
    };

    const mockIframeRef = { current: null };

    render(
      <LecturePlayer
        activeData={activeData}
        activeCourseData={{ course_name: 'Machine Learning Paradigms' }}
        selectedCourse="Machine Learning Paradigms"
        currentTheme={mockTheme}
        iframeRef={mockIframeRef}
      />
    );

    const videoEl = screen.getByTitle('Machine Learning Paradigms Live session -3');
    expect(videoEl).toBeInTheDocument();

    // Trigger video error (e.g. stream failure)
    fireEvent.error(videoEl);

    // Fallback card should appear
    const fallback = await screen.findByTestId('broken-video-moodle-fallback');
    expect(fallback).toBeInTheDocument();
    expect(screen.getByText(/Video Stream Not Synced to Cloud Storage/i)).toBeInTheDocument();

    // Strategy D direct link
    const directMoodleBtn = screen.getByRole('link', { name: /Open Video on Moodle/i });
    expect(directMoodleBtn).toHaveAttribute('href', 'https://learning.iiitdwd.ac.in/mod/page/view.php?id=3111');

    // Strategy A course search link
    const searchMoodleBtn = screen.getByRole('link', { name: /Search Course on Moodle/i });
    expect(searchMoodleBtn).toHaveAttribute('href', 'https://learning.iiitdwd.ac.in/course/search.php?search=Machine%20Learning%20Paradigms');

    // Copy session title button
    const copyTitleBtn = screen.getByRole('button', { name: /Copy Session Title/i });
    expect(copyTitleBtn).toBeInTheDocument();

    // Mock clipboard API
    Object.assign(navigator, {
      clipboard: {
        writeText: vi.fn().mockResolvedValue(undefined)
      }
    });

    fireEvent.click(copyTitleBtn);
    expect(navigator.clipboard.writeText).toHaveBeenCalledWith('Machine Learning Paradigms Live session -3');
  });

  it('restarts status polling when Sync to Cloud Storage is clicked and updates activeData when sync completes', async () => {
    const setActiveData = vi.fn();
    const activeData = {
      videoId: '1235498967',
      title: 'Introduction to Generative AI Live session -5',
      course_name: '1.5 Introduction to Generative AI',
      source_url: 'https://video.lecturescribe.local/1235498967',
      duration: '1h 11m',
      cues: [{ time: '00:00', text: 'Welcome' }]
    };

    let statusCallCount = 0;
    const fetchSpy = vi.spyOn(global, 'fetch').mockImplementation(async (url, opts) => {
      const u = String(url);
      if (u.endsWith('/api/videos/1235498967/sync-gcs') && opts?.method === 'POST') {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            status: 'STARTED',
            is_uploading: true,
            synced_to_gcs: false,
            upload_stage: 'Transferring video to Google Cloud Storage...'
          })
        };
      }
      if (u.endsWith('/api/videos/1235498967/status')) {
        statusCallCount += 1;
        if (statusCallCount === 1) {
          // Initial mount status check: IDLE
          return {
            ok: true,
            status: 200,
            json: async () => ({
              videoId: '1235498967',
              synced_to_gcs: false,
              is_uploading: false,
              upload_status: 'IDLE'
            })
          };
        }
        // Poll triggered after clicking Sync to Cloud Storage: COMPLETED
        return {
          ok: true,
          status: 200,
          json: async () => ({
            videoId: '1235498967',
            synced_to_gcs: true,
            is_uploading: false,
            upload_status: 'COMPLETED',
            view_url: 'https://storage.googleapis.com/lecturescribe-resources/genai-5.mp4'
          })
        };
      }
      return { ok: false, status: 404, json: async () => ({}) };
    });

    try {
      render(
        <LecturePlayer
          activeData={activeData}
          setActiveData={setActiveData}
          activeCourseData={{ course_name: '1.5 Introduction to Generative AI' }}
          selectedCourse="1.5 Introduction to Generative AI"
          currentTheme={mockTheme}
          iframeRef={{ current: null }}
        />
      );

      const videoEl = screen.getByTitle('Introduction to Generative AI Live session -5');
      fireEvent.error(videoEl);

      const fallback = await screen.findByTestId('broken-video-moodle-fallback');
      const syncBtn = within(fallback).getByRole('button', { name: /Sync to Cloud Storage/i });
      fireEvent.click(syncBtn);

      await vi.waitFor(() => {
        expect(statusCallCount).toBeGreaterThanOrEqual(2);
        expect(setActiveData).toHaveBeenCalled();
      });
    } finally {
      fetchSpy.mockRestore();
    }
  });

  it('surfaces error message and resets uploading spinner when Sync to Cloud Storage fails', async () => {
    const activeData = {
      videoId: '1235498967',
      title: 'Introduction to Generative AI Live session -5',
      course_name: '1.5 Introduction to Generative AI',
      source_url: 'https://video.lecturescribe.local/1235498967',
      duration: '1h 11m',
      cues: [{ time: '00:00', text: 'Welcome' }]
    };

    const fetchSpy = vi.spyOn(global, 'fetch').mockImplementation(async (url, opts) => {
      const u = String(url);
      if (u.endsWith('/api/videos/1235498967/sync-gcs') && opts?.method === 'POST') {
        return {
          ok: false,
          status: 500,
          json: async () => ({ detail: 'Failed to resolve stream' })
        };
      }
      return {
        ok: true,
        status: 200,
        json: async () => ({
          videoId: '1235498967',
          synced_to_gcs: false,
          is_uploading: false,
          upload_status: 'IDLE'
        })
      };
    });

    try {
      render(
        <LecturePlayer
          activeData={activeData}
          activeCourseData={{ course_name: '1.5 Introduction to Generative AI' }}
          selectedCourse="1.5 Introduction to Generative AI"
          currentTheme={mockTheme}
          iframeRef={{ current: null }}
        />
      );

      const videoEl = screen.getByTitle('Introduction to Generative AI Live session -5');
      fireEvent.error(videoEl);

      const fallback = await screen.findByTestId('broken-video-moodle-fallback');
      const syncBtn = within(fallback).getByRole('button', { name: /Sync to Cloud Storage/i });
      fireEvent.click(syncBtn);

      const errBanner = await screen.findByTestId('gcs-sync-error');
      expect(errBanner).toHaveTextContent('Failed to resolve stream');
    } finally {
      fetchSpy.mockRestore();
    }
  });

  it('renders rename button when handleRenameLecture is provided and opens rename dialog', async () => {
    const handleRenameLecture = vi.fn().mockResolvedValue({ status: 'success' });
    const setActiveData = vi.fn();
    const activeData = {
      videoId: '556677',
      title: 'Deep Learning Foundations',
      course_name: 'CS229',
      duration: '45:00',
      total_cues: 120
    };

    render(
      <LecturePlayer
        activeData={activeData}
        activeCourseData={{ course_name: 'CS229' }}
        selectedCourse="CS229"
        setSelectedCourse={vi.fn()}
        userLibrary={[]}
        effectiveCourses={[]}
        setActiveData={setActiveData}
        navigateTo={vi.fn()}
        iframeRef={{ current: null }}
        handleRenameLecture={handleRenameLecture}
        currentTheme={mockTheme}
      />
    );

    const renameBtns = screen.getAllByRole('button', { name: /rename lecture/i });
    expect(renameBtns.length).toBeGreaterThan(0);

    fireEvent.click(renameBtns[0]);

    expect(screen.getByRole('heading', { name: /edit lecture title/i })).toBeInTheDocument();
    const input = screen.getByRole('textbox', { name: /lecture title/i });
    expect(input).toHaveValue('Deep Learning Foundations');

    fireEvent.change(input, { target: { value: 'Deep Learning & Neural Networks' } });
    const saveBtn = screen.getByRole('button', { name: /save changes/i });
    fireEvent.click(saveBtn);

    await waitFor(() => {
      expect(handleRenameLecture).toHaveBeenCalledWith('556677', 'Deep Learning & Neural Networks');
      expect(setActiveData).toHaveBeenCalled();
    });
  });

  it('renders on-video cue overlay and allows toggling subtitles via CC button and "c" keyboard shortcut', () => {
    localStorage.clear();
    const handleCueClick = vi.fn();
    const activeData = {
      videoId: '556677',
      title: 'Neural Networks 101',
      course_name: 'CS229',
      duration: '45:00',
      total_cues: 2,
      cues: [
        { time: '00:00', text: 'Welcome to Neural Networks 101.' },
        { time: '00:15', text: 'Backpropagation is the core algorithm.' }
      ],
      gcs_video_url: 'https://storage.googleapis.com/lecturescribe-resources/video.mp4'
    };

    const { container } = render(
      <LecturePlayer
        activeData={activeData}
        activeCueIdx={0}
        handleCueClick={handleCueClick}
        currentTheme={mockTheme}
        iframeRef={{ current: document.createElement('video') }}
      />
    );

    // CC button is rendered because cues exist
    const ccBtn = screen.getByRole('button', { name: /Disable Subtitles/i });
    expect(ccBtn).toBeInTheDocument();

    // VideoCueOverlay is rendered with initial cue text
    expect(screen.getByTestId('video-cue-overlay')).toBeInTheDocument();
    expect(screen.getByText(/Welcome to Neural Networks 101/i)).toBeInTheDocument();

    // Clicking cue overlay triggers handleCueClick
    fireEvent.click(screen.getByTestId('video-cue-overlay'));
    expect(handleCueClick).toHaveBeenCalledWith('00:00');

    // Click CC button to toggle OFF
    fireEvent.click(ccBtn);
    expect(screen.queryByTestId('video-cue-overlay')).toBeNull();
    expect(localStorage.getItem('lecturescribe_video_cues_enabled')).toBe('false');

    // Now button should say "Enable Subtitles"
    const enableCcBtn = screen.getByRole('button', { name: /Enable Subtitles/i });
    expect(enableCcBtn).toBeInTheDocument();

    // Press 'c' key on container to toggle back ON
    const videoContainer = screen.getByTestId('lecture-video-container');
    fireEvent.keyDown(videoContainer, { key: 'c' });
    expect(screen.getByTestId('video-cue-overlay')).toBeInTheDocument();
    expect(localStorage.getItem('lecturescribe_video_cues_enabled')).toBe('true');
  });

  it('does not enter an infinite loop when gcs_video_url fails and setActiveData is provided', async () => {
    let activeDataState = {
      videoId: '1245152886',
      title: 'Machine Learning Paradigms Live session -3',
      course_name: 'Machine Learning Paradigms',
      source_url: 'https://learning.iiitdwd.ac.in/mod/page/view.php?id=3111',
      gcs_video_url: 'https://storage.googleapis.com/lecturescribe-resources/courses/ml/1245152886.mp4',
      duration: '1:00:00',
      cues: [{ time: '00:00', text: 'Welcome' }]
    };

    const setActiveData = vi.fn((updater) => {
      if (typeof updater === 'function') {
        activeDataState = updater(activeDataState);
      } else {
        activeDataState = updater;
      }
    });

    let statusCallCount = 0;
    const fetchSpy = vi.spyOn(global, 'fetch').mockImplementation(async (url) => {
      const u = String(url);
      if (u.endsWith('/api/videos/1245152886/status')) {
        statusCallCount += 1;
        return {
          ok: true,
          status: 200,
          json: async () => ({
            videoId: '1245152886',
            synced_to_gcs: true,
            is_uploading: false,
            view_url: 'https://storage.googleapis.com/lecturescribe-resources/courses/ml/1245152886.mp4'
          })
        };
      }
      return { ok: true, status: 200, json: async () => ({}) };
    });

    try {
      const { rerender } = render(
        <LecturePlayer
          activeData={activeDataState}
          activeCourseData={{ course_name: 'Machine Learning Paradigms' }}
          selectedCourse="Machine Learning Paradigms"
          currentTheme={mockTheme}
          iframeRef={{ current: null }}
          setActiveData={setActiveData}
        />
      );

      const videoEl = screen.getByTitle('Machine Learning Paradigms Live session -3');
      expect(videoEl).toBeInTheDocument();

      // First error on direct GCS stream URL
      fireEvent.error(videoEl);

      // It should clear gcs_video_url to try fallback to /stream
      expect(setActiveData).toHaveBeenCalled();
      rerender(
        <LecturePlayer
          activeData={activeDataState}
          activeCourseData={{ course_name: 'Machine Learning Paradigms' }}
          selectedCourse="Machine Learning Paradigms"
          currentTheme={mockTheme}
          iframeRef={{ current: null }}
          setActiveData={setActiveData}
        />
      );

      // Now on fallback /stream, trigger second error
      const fallbackVideoEl = screen.queryByTitle('Machine Learning Paradigms Live session -3');
      if (fallbackVideoEl) {
        fireEvent.error(fallbackVideoEl);
      }

      // Should show fallback card, not loop
      const fallback = await screen.findByTestId('broken-video-moodle-fallback');
      expect(fallback).toBeInTheDocument();

      // Status endpoint must NOT be hammered repeatedly
      expect(statusCallCount).toBeLessThanOrEqual(1);
    } finally {
      fetchSpy.mockRestore();
    }
  });
});

