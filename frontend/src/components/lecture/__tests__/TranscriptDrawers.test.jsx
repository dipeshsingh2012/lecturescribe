import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import TranscriptReviewDrawer from '../TranscriptReviewDrawer';
import TranscriptAnnotationsDrawer from '../TranscriptAnnotationsDrawer';

describe('Transcript Review & Annotations Drawers', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    global.fetch = vi.fn();
  });

  it('TranscriptReviewDrawer renders pending count, runs review, accepts, rejects, and undoes suggestions', async () => {
    const onAccept = vi.fn();
    const onReject = vi.fn();
    const onUndo = vi.fn();
    const onTriggerReview = vi.fn();

    const suggestions = [
      {
        id: 's1',
        cueId: 1,
        status: 'pending',
        timestamp: '01:10',
        originalText: 'gradiant descent',
        suggestedText: 'gradient descent',
        reason: 'Spelling fix'
      },
      {
        id: 's2',
        cueId: 2,
        status: 'accepted',
        timestamp: '02:00',
        originalText: 'old phrase',
        suggestedText: 'new phrase',
        reason: 'Clarity'
      }
    ];

    render(
      <TranscriptReviewDrawer
        open
        onClose={vi.fn()}
        videoId="vid-1"
        suggestions={suggestions}
        onAcceptSuggestion={onAccept}
        onRejectSuggestion={onReject}
        onUndoSuggestion={onUndo}
        onTriggerReview={onTriggerReview}
      />
    );

    expect(screen.getByText('AI Transcript Review')).toBeInTheDocument();
    expect(screen.getByText('1 pending')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Re-run Review/i }));
    expect(onTriggerReview).toHaveBeenCalledTimes(1);

    global.fetch.mockResolvedValue({ ok: true, json: async () => ({ cue: { text: 'gradient descent' } }) });
    fireEvent.click(screen.getByRole('button', { name: /Accept suggestion/i }));
    await waitFor(() => expect(onAccept).toHaveBeenCalledTimes(1));

    fireEvent.click(screen.getByRole('button', { name: /Dismiss suggestion/i }));
    await waitFor(() => expect(onReject).toHaveBeenCalledTimes(1));

    fireEvent.click(screen.getByRole('button', { name: /Undo accepted edit/i }));
    await waitFor(() => expect(onUndo).toHaveBeenCalledTimes(1));
  });

  it('TranscriptAnnotationsDrawer filters annotations by type and toggles New Note creation form', () => {
    const annotations = [
      {
        id: 'a1',
        annotation_type: 'note',
        cue_time: '00:45',
        note_text: 'Check theorem 2',
        selected_text: 'Theorem 2'
      },
      {
        id: 'a2',
        annotation_type: 'highlight',
        cue_time: '01:30',
        selected_text: 'Key equation'
      }
    ];

    render(
      <TranscriptAnnotationsDrawer
        open
        onClose={vi.fn()}
        videoId="vid-1"
        annotations={annotations}
        displayCues={[{ id: 0, time: '00:45', text: 'Theorem 2 states...' }]}
      />
    );

    expect(screen.getByText('Reader Notes & Highlights')).toBeInTheDocument();
    expect(screen.getByText('Check theorem 2')).toBeInTheDocument();
    expect(screen.getByText(/Key equation/i)).toBeInTheDocument();

    // Filter to Notes only
    fireEvent.click(screen.getByRole('button', { name: /^Notes/i }));
    expect(screen.getByText('Check theorem 2')).toBeInTheDocument();
    expect(screen.queryByText(/Key equation/i)).not.toBeInTheDocument();

    // Filter to Highlights only
    fireEvent.click(screen.getByRole('button', { name: /^Highlights/i }));
    expect(screen.getByText(/Key equation/i)).toBeInTheDocument();
    expect(screen.queryByText('Check theorem 2')).not.toBeInTheDocument();

    // Toggle New Note form
    fireEvent.click(screen.getByTestId('annotations-drawer-new-note-btn'));
    expect(screen.getByPlaceholderText(/Write your note here/i)).toBeInTheDocument();
  });
});
