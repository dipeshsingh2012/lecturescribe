import { describe, it, expect, vi, beforeEach } from 'vitest';
import { renderHook, act } from '@testing-library/react';
import useLectureSummary from '../useLectureSummary';

describe('useLectureSummary hook', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('initializes with default state', () => {
    const { result } = renderHook(() => useLectureSummary(null));
    expect(result.current.summaries).toEqual({});
    expect(result.current.activeSummaryType).toBe('comprehensive');
    expect(result.current.viewMode).toBe('study');
    expect(result.current.loading).toBe(false);
    expect(result.current.generating).toBe(false);
  });

  it('fetches saved lecture summaries on video change', async () => {
    const mockSummaries = {
      '15_min': {
        id: 1,
        videoId: 'v100',
        summaryType: '15_min',
        markdownText: '15 min summary text',
        submissionText: '15 min submission text',
        wordCount: 110
      }
    };

    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        status: 'success',
        summaries: mockSummaries
      })
    });

    const activeData = { videoId: 'v100', cues: [{ time: '00:00', text: 'Intro' }] };
    let hookResult;
    await act(async () => {
      hookResult = renderHook(() => useLectureSummary(activeData, 'user@example.com'));
    });

    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining('/api/summary/lecture?video_id=v100&user_email=user%40example.com')
    );
    expect(hookResult.result.current.summaries).toEqual(mockSummaries);
    expect(hookResult.result.current.currentSummary).toEqual(mockSummaries['15_min']);
  });

  it('generateSummary calls generate endpoint and updates state', async () => {
    const generatedSummary = {
      id: 5,
      videoId: 'v200',
      summaryType: 'comprehensive',
      markdownText: 'Full generated report',
      submissionText: 'Full submission prose',
      wordCount: 350
    };

    global.fetch = vi.fn().mockImplementation((url) => {
      if (url.includes('/api/summary/lecture')) {
        return Promise.resolve({ ok: true, json: async () => ({ summaries: {} }) });
      }
      if (url.includes('/api/summary/generate')) {
        return Promise.resolve({
          ok: true,
          json: async () => ({
            status: 'success',
            summary: generatedSummary
          })
        });
      }
      return Promise.resolve({ ok: true, json: async () => ({}) });
    });

    const activeData = { videoId: 'v200', title: 'Deep Learning', cues: [{ time: '00:00', text: 'Intro' }] };
    const { result } = renderHook(() => useLectureSummary(activeData, null));

    await act(async () => {
      await result.current.generateSummary('comprehensive', true);
    });

    expect(result.current.summaries['comprehensive']).toEqual(generatedSummary);
  });

  it('copyText writes to clipboard and sets copiedField for 2 seconds', async () => {
    const writeTextMock = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, {
      clipboard: { writeText: writeTextMock }
    });

    const { result } = renderHook(() => useLectureSummary(null));

    act(() => {
      result.current.copyText('Sample academic text', 'submission');
    });

    expect(writeTextMock).toHaveBeenCalledWith('Sample academic text');
    expect(result.current.copiedField).toBe('submission');
  });

  it('clearOutdated resets isOutdated flag locally and calls backend clear-outdated endpoint', async () => {
    global.fetch = vi.fn().mockImplementation(() =>
      Promise.resolve({ ok: true, json: async () => ({ status: 'success' }) })
    );

    const activeData = { videoId: 'v300', is_outdated: true, summary_outdated: true };
    const { result } = renderHook(() => useLectureSummary(activeData, null));

    expect(result.current.isOutdated).toBe(true);

    await act(async () => {
      await result.current.clearOutdated();
    });

    expect(result.current.isOutdated).toBe(false);
    expect(activeData.is_outdated).toBe(false);
    expect(activeData.summary_outdated).toBe(false);
    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining('/api/lecture/v300/summary/clear-outdated'),
      expect.objectContaining({ method: 'POST' })
    );
  });

  it('generateShortSubmission calls submission-100 endpoint and merges result into summaries', async () => {
    const initialSummary = {
      id: 7,
      videoId: 'v400',
      summaryType: 'comprehensive',
      markdownText: '## Concepts',
      submissionText: 'Full submission prose.',
      submissionSummary100: ''
    };
    const shortText = 'In this session, we covered PCA, variance maximization, and eigenvector projections.';

    global.fetch = vi.fn().mockImplementation((url) => {
      if (url.includes('/api/summary/lecture')) {
        return Promise.resolve({
          ok: true,
          json: async () => ({ summaries: { comprehensive: initialSummary } })
        });
      }
      if (url.includes('/api/summary/submission-100')) {
        return Promise.resolve({
          ok: true,
          json: async () => ({
            status: 'success',
            submission_summary_100: shortText,
            summary: { ...initialSummary, submissionSummary100: shortText }
          })
        });
      }
      return Promise.resolve({ ok: true, json: async () => ({}) });
    });

    const activeData = { videoId: 'v400', cues: [{ time: '00:00', text: 'PCA' }] };
    let hookResult;
    await act(async () => {
      hookResult = renderHook(() => useLectureSummary(activeData, 'student@example.com'));
    });

    await act(async () => {
      await hookResult.result.current.generateShortSubmission(false);
    });

    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining('/api/summary/submission-100'),
      expect.objectContaining({ method: 'POST' })
    );
    expect(hookResult.result.current.currentSummary.submissionSummary100).toBe(shortText);
  });

  it('auto-triggers comprehensive summary generation once when fetched summaries are empty and transcript is available', async () => {
    const generatedSummary = {
      id: 9,
      videoId: 'v500',
      summaryType: 'comprehensive',
      markdownText: '## Auto Generated Notes',
      submissionText: 'Auto generated prose.',
      wordCount: 40
    };

    global.fetch = vi.fn().mockImplementation((url) => {
      if (url.includes('/api/summary/lecture')) {
        return Promise.resolve({ ok: true, json: async () => ({ summaries: {}, generating: false }) });
      }
      if (url.includes('/api/summary/generate')) {
        return Promise.resolve({
          ok: true,
          json: async () => ({ status: 'success', summary: generatedSummary, cached: false })
        });
      }
      return Promise.resolve({ ok: true, json: async () => ({}) });
    });

    const activeData = {
      videoId: 'v500',
      title: 'Statistics 101',
      cues: [{ time: '00:00', text: 'Bayes theorem overview.' }]
    };

    let hookResult;
    await act(async () => {
      hookResult = renderHook(() => useLectureSummary(activeData, 'student@example.com'));
    });

    const generateCalls = global.fetch.mock.calls.filter(([u]) => String(u).includes('/api/summary/generate'));
    expect(generateCalls).toHaveLength(1);
    const body = JSON.parse(generateCalls[0][1].body);
    expect(body.bypass_cache).toBe(false);
    expect(body.summary_type).toBe('comprehensive');
    expect(hookResult.result.current.currentSummary).toEqual(generatedSummary);
  });

  it('re-fetches and auto-generates when transcript becomes available after Whisper transcription', async () => {
    const generatedSummary = {
      id: 10,
      videoId: 'v600',
      summaryType: 'comprehensive',
      markdownText: '## Transcribed Summary',
      submissionText: 'Prose after transcription.',
      wordCount: 55
    };

    global.fetch = vi.fn().mockImplementation((url) => {
      if (url.includes('/api/summary/lecture')) {
        return Promise.resolve({ ok: true, json: async () => ({ summaries: {} }) });
      }
      if (url.includes('/api/summary/generate')) {
        return Promise.resolve({
          ok: true,
          json: async () => ({ status: 'success', summary: generatedSummary })
        });
      }
      return Promise.resolve({ ok: true, json: async () => ({}) });
    });

    const initialData = { videoId: 'v600', title: 'No Captions Yet', cues: [], transcript_available: false };
    let hookResult;
    await act(async () => {
      hookResult = renderHook(({ data }) => useLectureSummary(data, 'student@example.com'), {
        initialProps: { data: initialData }
      });
    });

    // No generate call while transcript is unavailable
    expect(global.fetch.mock.calls.filter(([u]) => String(u).includes('/api/summary/generate'))).toHaveLength(0);

    // Whisper transcription finishes and populates cues
    const transcribedData = {
      videoId: 'v600',
      title: 'No Captions Yet',
      cues: [{ time: '00:00', text: 'Transcribed lecture text.' }],
      transcript_available: true
    };
    await act(async () => {
      hookResult.rerender({ data: transcribedData });
    });

    const generateCalls = global.fetch.mock.calls.filter(([u]) => String(u).includes('/api/summary/generate'));
    expect(generateCalls).toHaveLength(1);
    expect(hookResult.result.current.currentSummary).toEqual(generatedSummary);
  });
});

