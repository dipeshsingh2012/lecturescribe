import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import LectureWorkspace from '../LectureWorkspace';
import { LMS_THEMES } from '../../../store/themeStore';

vi.mock('../../lecture/TranscriptSearch', () => ({
  default: () => <div data-testid="mock-transcript-panel"><input aria-label="Search cues" /></div>,
}));
vi.mock('../../lecture/AITutor', () => ({ default: () => <div data-testid="mock-tutor-panel" /> }));
vi.mock('../../lecture/LectureQuiz', () => ({ default: () => <div data-testid="mock-quiz-panel" /> }));
vi.mock('../../lecture/LectureSummary', () => ({ default: () => <div data-testid="mock-summary-panel" /> }));

const renderWorkspace = () =>
  render(
    <LectureWorkspace
      activeData={{
        videoId: 'vid-1',
        title: 'Lecture 1: Neural Networks',
        course_name: 'CS229',
        duration: '45:00',
        cues: [{ time: '00:00', text: 'Welcome' }],
        gcs_video_url: 'https://storage.googleapis.com/bucket/vid-1.mp4',
      }}
      activeCourseData={{ course_name: 'CS229', lectures: [] }}
      selectedCourse="CS229"
      setSelectedCourse={vi.fn()}
      userLibrary={[]}
      effectiveCourses={[]}
      setActiveData={vi.fn()}
      navigateTo={vi.fn()}
      handleTranscribe={vi.fn()}
      iframeRef={{ current: null }}
      copied={false}
      handleCopyTranscript={vi.fn()}
      googleUser={{ email: 'student@example.com' }}
      openUploadModal={vi.fn()}
      openPreviewModal={vi.fn()}
      lectureResources={[]}
      lectureResourcesLoading={false}
      handleDeleteResource={vi.fn()}
      activeTab="transcript"
      setActiveTab={vi.fn()}
      displayCues={[{ time: '00:00', text: 'Welcome' }]}
      searchQuery=""
      setSearchQuery={vi.fn()}
      handleCueClick={vi.fn()}
      activeCueIdx={0}
      isPlaying={false}
      handleTogglePlayPause={vi.fn()}
      handlePauseVideo={vi.fn()}
      currentTheme={LMS_THEMES.academic}
    />
  );

describe('LectureWorkspace VS Code-style side panel toggle', () => {
  beforeEach(() => {
    window.localStorage.clear();
    Object.defineProperty(window, 'innerWidth', { writable: true, configurable: true, value: 1280 });
  });

  it('toggles side panel via header button, hides split resizer, and persists to localStorage', () => {
    const { container } = renderWorkspace();
    const layout = container.querySelector('.lecture-workspace-layout');
    const toggleBtn = screen.getByRole('button', { name: /Toggle transcripts side panel/i });

    expect(layout).not.toHaveClass('side-panel-collapsed');
    expect(toggleBtn).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('separator', { name: /Resize workspace panels/i })).toBeInTheDocument();

    fireEvent.click(toggleBtn);
    expect(layout).toHaveClass('side-panel-collapsed');
    expect(toggleBtn).toHaveAttribute('aria-pressed', 'false');
    expect(screen.queryByRole('separator', { name: /Resize workspace panels/i })).toBeNull();
    expect(window.localStorage.getItem('lecturescribe_side_panel_open')).toBe('false');

    fireEvent.click(toggleBtn);
    expect(layout).not.toHaveClass('side-panel-collapsed');
    expect(toggleBtn).toHaveAttribute('aria-pressed', 'true');
    expect(window.localStorage.getItem('lecturescribe_side_panel_open')).toBe('true');
  });

  it('toggles side panel with Ctrl+B / Cmd+B but ignores shortcut when focused in an input', () => {
    const { container } = renderWorkspace();
    const layout = container.querySelector('.lecture-workspace-layout');

    // Ctrl+B on window collapses side panel
    fireEvent.keyDown(window, { key: 'b', ctrlKey: true });
    expect(layout).toHaveClass('side-panel-collapsed');

    // Cmd+B reopens side panel
    fireEvent.keyDown(window, { key: 'b', metaKey: true });
    expect(layout).not.toHaveClass('side-panel-collapsed');

    // Ctrl+B inside an input field should NOT toggle the panel
    const searchInput = screen.getByLabelText('Search cues');
    fireEvent.keyDown(searchInput, { key: 'b', ctrlKey: true });
    expect(layout).not.toHaveClass('side-panel-collapsed');
  });
});
