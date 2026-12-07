import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, act } from '@testing-library/react';
import LecturePlayer from '../LecturePlayer';
import { LMS_THEMES } from '../../../store/themeStore';

const mockTheme = LMS_THEMES.academic;

const COURSE_LECTURES = [
  { video_id: 'lec-1', title: 'Lecture 1: Introduction', course_name: 'CS229' },
  { video_id: 'lec-2', title: 'Lecture 2: Linear Regression', course_name: 'CS229' },
];

const renderPlayer = (overrides = {}) => {
  const handleTranscribe = overrides.handleTranscribe || vi.fn();
  const iframeRef = overrides.iframeRef || { current: null };
  const activeData = overrides.activeData || {
    videoId: 'lec-1',
    title: 'Lecture 1: Introduction',
    course_name: 'CS229',
    duration: '45:00',
    gcs_video_url: 'https://storage.googleapis.com/bucket/lec-1.mp4',
  };
  const activeCourseData = overrides.activeCourseData || {
    course_name: 'CS229',
    lectures: COURSE_LECTURES,
  };

  const utils = render(
    <LecturePlayer
      activeData={activeData}
      activeCourseData={activeCourseData}
      selectedCourse="CS229"
      setSelectedCourse={vi.fn()}
      userLibrary={COURSE_LECTURES}
      effectiveCourses={[activeCourseData]}
      setActiveData={vi.fn()}
      navigateTo={vi.fn()}
      handleTranscribe={handleTranscribe}
      iframeRef={iframeRef}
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

  return { ...utils, handleTranscribe, iframeRef };
};

describe('LecturePlayer Up Next Auto-Play', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('defaults Auto-Play toggle to ON and persists changes to localStorage', () => {
    renderPlayer();
    const toggle = screen.getByRole('switch', { name: /Auto-play next lecture/i });
    expect(toggle).toHaveAttribute('aria-checked', 'true');

    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-checked', 'false');
    expect(window.localStorage.getItem('lecturescribe_autoplay_next')).toBe('false');

    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-checked', 'true');
    expect(window.localStorage.getItem('lecturescribe_autoplay_next')).toBe('true');
  });

  it('shows 5-second Up Next overlay on video end and advances after 5s', () => {
    const { container, handleTranscribe } = renderPlayer();
    const video = container.querySelector('video');
    expect(video).toBeTruthy();

    fireEvent.ended(video);

    expect(screen.getByRole('dialog', { name: /Up Next Auto-Play/i })).toBeInTheDocument();
    expect(screen.getByText(/Up Next in 5s/i)).toBeInTheDocument();
    expect(screen.getByText('Lecture 2: Linear Regression')).toBeInTheDocument();
    expect(handleTranscribe).not.toHaveBeenCalled();

    for (let i = 0; i < 5; i += 1) {
      act(() => {
        vi.advanceTimersByTime(1000);
      });
    }

    expect(handleTranscribe).toHaveBeenCalledTimes(1);
    expect(handleTranscribe).toHaveBeenCalledWith('lec-2', true, 'CS229');
    expect(window.sessionStorage.getItem('lecturescribe_pending_autoplay')).toBe('lec-2');
  });

  it('navigates immediately on Play Now and cancels cleanly on Cancel or toggle OFF', () => {
    const { container, handleTranscribe } = renderPlayer();
    const video = container.querySelector('video');

    // Cancel flow
    fireEvent.ended(video);
    expect(screen.getByRole('dialog', { name: /Up Next Auto-Play/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Cancel/i }));
    expect(screen.queryByRole('dialog', { name: /Up Next Auto-Play/i })).toBeNull();

    act(() => {
      vi.advanceTimersByTime(6000);
    });
    expect(handleTranscribe).not.toHaveBeenCalled();

    // Play Now flow
    fireEvent.ended(video);
    fireEvent.click(screen.getByRole('button', { name: /Play Now/i }));
    expect(handleTranscribe).toHaveBeenCalledTimes(1);
    expect(handleTranscribe).toHaveBeenCalledWith('lec-2', true, 'CS229');
  });

  it('does not show overlay when Auto-Play is OFF or on the last lecture', () => {
    window.localStorage.setItem('lecturescribe_autoplay_next', 'false');
    const first = renderPlayer();
    fireEvent.ended(first.container.querySelector('video'));
    expect(screen.queryByRole('dialog', { name: /Up Next Auto-Play/i })).toBeNull();
    first.unmount();

    // Last lecture with Auto-Play ON
    window.localStorage.setItem('lecturescribe_autoplay_next', 'true');
    const last = renderPlayer({
      activeData: {
        videoId: 'lec-2',
        title: 'Lecture 2: Linear Regression',
        course_name: 'CS229',
        duration: '45:00',
        gcs_video_url: 'https://storage.googleapis.com/bucket/lec-2.mp4',
      },
    });
    fireEvent.ended(last.container.querySelector('video'));
    expect(screen.queryByRole('dialog', { name: /Up Next Auto-Play/i })).toBeNull();
  });

  it('respects browser autoplay policy without surprise-muting when play() rejects', async () => {
    window.sessionStorage.setItem('lecturescribe_pending_autoplay', 'lec-2');
    const { container } = renderPlayer({
      activeData: {
        videoId: 'lec-2',
        title: 'Lecture 2: Linear Regression',
        course_name: 'CS229',
        duration: '45:00',
        gcs_video_url: 'https://storage.googleapis.com/bucket/lec-2.mp4',
      },
    });
    const video = container.querySelector('video');
    video.muted = false;
    const playSpy = vi.spyOn(video, 'play').mockRejectedValue(
      Object.assign(new Error('Autoplay blocked'), { name: 'NotAllowedError' })
    );

    await act(async () => {
      fireEvent.canPlay(video);
    });

    expect(playSpy).toHaveBeenCalledTimes(1);
    expect(video.muted).toBe(false);
    expect(window.sessionStorage.getItem('lecturescribe_pending_autoplay')).toBeNull();
  });

  it('auto-hides progress bar and controls while playing after inactivity or mouse leave, and shows on hover/pause', () => {
    const { container } = renderPlayer();
    const video = container.querySelector('video');
    const stage = screen.getByTestId('lecture-video-container');
    const controls = screen.getByTestId('lecture-player-controls');

    // Visible while paused
    expect(getComputedStyle(controls).opacity).toBe('1');

    // Start playing -> auto-hides after 2.5s even without mouse movement
    fireEvent.play(video);
    act(() => {
      vi.advanceTimersByTime(2600);
    });
    expect(getComputedStyle(controls).opacity).toBe('0');

    // Moving mouse reveals controls again
    fireEvent.mouseMove(stage);
    expect(getComputedStyle(controls).opacity).toBe('1');

    // Leaving player while playing hides controls immediately
    fireEvent.mouseLeave(stage);
    expect(getComputedStyle(controls).opacity).toBe('0');

    // Pausing immediately restores controls
    fireEvent.pause(video);
    expect(getComputedStyle(controls).opacity).toBe('1');
  });

  it('persists playback speed to localStorage and reapplies it on loadedmetadata / remount', () => {
    const first = renderPlayer();
    const speedBtn = screen.getByRole('button', { name: /Playback speed/i });
    expect(speedBtn).toHaveTextContent('1x');

    fireEvent.click(speedBtn);
    fireEvent.click(screen.getByRole('menuitem', { name: '2x' }));

    expect(window.localStorage.getItem('lecturescribe_playback_rate')).toBe('2');
    expect(first.container.querySelector('video').playbackRate).toBe(2);
    first.unmount();

    // Remounting on a new lecture restores 2x and keeps it even after loadedmetadata fires
    const second = renderPlayer({
      activeData: {
        videoId: 'lec-2',
        title: 'Lecture 2: Linear Regression',
        course_name: 'CS229',
        duration: '45:00',
        gcs_video_url: 'https://storage.googleapis.com/bucket/lec-2.mp4',
      },
    });
    const video2 = second.container.querySelector('video');
    fireEvent.loadedMetadata(video2);
    expect(screen.getByRole('button', { name: /Playback speed/i })).toHaveTextContent('2x');
    expect(video2.playbackRate).toBe(2);
  });
});
