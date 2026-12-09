import React from 'react';
import { render, screen } from '@testing-library/react';
import { describe, it, expect } from 'vitest';
import AIResponseMetaBadge from '../AIResponseMetaBadge';
import ResponseTimeBadge from '../ResponseTimeBadge';
import {
  formatModelDisplayName,
  formatLocalTimestamp,
  formatFullTimestampTooltip
} from '../../../utils/formatters';

describe('AIResponseMetaBadge & AI metadata formatters', () => {
  it('formats raw model IDs into friendly display names and filters sentinels', () => {
    expect(formatModelDisplayName('gemini-3.8-flash')).toBe('Gemini 3.8 Flash');
    expect(formatModelDisplayName('models/gemini-4-neon')).toBe('Gemini 4 Neon');
    expect(formatModelDisplayName('llama-3.3-70b-versatile')).toBe('Llama 3.3 70B Versatile');
    expect(formatModelDisplayName('Gemini 3.8 Flash')).toBe('Gemini 3.8 Flash');
    expect(formatModelDisplayName('Cached')).toBeNull();
    expect(formatModelDisplayName('')).toBeNull();
  });

  it('formats valid ISO timestamps and rejects invalid dates', () => {
    const iso = '2026-12-08T18:20:06Z';
    expect(formatLocalTimestamp(iso)).toBeTruthy();
    expect(formatFullTimestampTooltip(iso)).toBe('2026-12-08T18:20:06.000Z');
    expect(formatLocalTimestamp('not-a-date')).toBeNull();
    expect(formatFullTimestampTooltip(null)).toBeNull();
  });

  it('renders unified pill with model, timestamp (ISO hover), duration, cached tag, and requestId', () => {
    render(
      <AIResponseMetaBadge
        model="gemini-3.8-flash"
        generatedAt="2026-12-08T18:20:06Z"
        responseTimeMs={1840}
        cached
        requestId="req_1234567890abcdef"
      />
    );

    expect(screen.getByTestId('ai-response-meta')).toBeInTheDocument();
    expect(screen.getByTestId('ai-response-model')).toHaveTextContent('Gemini 3.8 Flash');
    const tsEl = screen.getByTestId('ai-response-timestamp');
    expect(tsEl).toHaveAttribute('title', '2026-12-08T18:20:06.000Z');
    expect(screen.getByTestId('ai-response-time')).toHaveTextContent('1.8s');
    expect(screen.getByTestId('ai-response-cached')).toHaveTextContent('cached');
    expect(screen.getByTestId('ai-response-id')).toHaveTextContent('#req_1234');
  });

  it('renders nothing when all metadata fields are empty or invalid', () => {
    const { container } = render(
      <AIResponseMetaBadge model="Cached" generatedAt="" responseTimeMs={0} />
    );
    expect(container.firstChild).toBeNull();
  });

  it('delegates from ResponseTimeBadge when model/generatedAt/cached are supplied', () => {
    render(
      <ResponseTimeBadge
        model="gemini-4-neon"
        generatedAt="2026-12-08T18:20:06Z"
        ms={420}
      />
    );
    expect(screen.getByTestId('ai-response-meta')).toBeInTheDocument();
    expect(screen.getByTestId('ai-response-model')).toHaveTextContent('Gemini 4 Neon');
    expect(screen.getByTestId('ai-response-time')).toHaveTextContent('420ms');
  });
});
