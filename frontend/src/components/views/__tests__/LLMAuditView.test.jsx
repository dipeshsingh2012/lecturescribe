import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import LLMAuditView from '../LLMAuditView';

const mockDashboard = {
  status: 'success',
  window: '7d',
  bucket_unit: 'day',
  kpis: {
    total_calls: 12,
    success_count: 10,
    success_rate: 83.33,
    timeout_count: 1,
    timeout_rate: 8.33,
    rate_limited_count: 1,
    rate_limited_rate: 8.33,
    fallback_attempts: 2,
    fallback_rate: 16.67,
    p50_latency_ms: 1450,
    p95_latency_ms: 8200,
    avg_tokens_per_sec: 142.5,
    total_tokens: 48200
  },
  series: [
    {
      bucket: '2026-12-03',
      total_calls: 6,
      success_count: 5,
      timeout_count: 1,
      rate_limited_count: 0,
      parse_error_count: 0,
      error_count: 0,
      p50_latency_ms: 1200,
      p95_latency_ms: 7500
    },
    {
      bucket: '2026-12-04',
      total_calls: 6,
      success_count: 5,
      timeout_count: 0,
      rate_limited_count: 1,
      parse_error_count: 0,
      error_count: 0,
      p50_latency_ms: 1600,
      p95_latency_ms: 8200
    }
  ],
  models: [
    {
      model_name: 'gemini-3.8-flash',
      provider: 'gemini',
      total_calls: 8,
      success_count: 7,
      success_rate: 87.5,
      timeout_count: 1,
      timeout_rate: 12.5,
      rate_limited_count: 0,
      rate_limited_rate: 0,
      p50_latency_ms: 1400,
      p95_latency_ms: 8200,
      avg_tokens_per_sec: 130.0,
      total_tokens: 35000,
      cooling_down: false
    }
  ],
  tasks: [
    { task_type: 'comprehensive_summary', total_calls: 8 }
  ]
};

const mockEvents = {
  status: 'success',
  window: '7d',
  count: 1,
  events: [
    {
      id: 101,
      request_id: 'req-abc',
      attempt_index: 0,
      provider: 'gemini',
      model_name: 'gemini-3.8-flash',
      task_type: 'comprehensive_summary',
      status: 'timeout',
      http_status_code: 504,
      error_type: 'ReadTimeout',
      error_message: 'Read timed out after 120s',
      latency_ms: 120000,
      timeout_sec: 120,
      total_tokens: null,
      created_at: '2026-12-04T10:00:00Z',
      extra_metadata: {}
    }
  ]
};

describe('LLMAuditView', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    global.fetch = vi.fn().mockImplementation((url) => {
      if (String(url).includes('/api/llm-audit/dashboard')) {
        return Promise.resolve({ ok: true, json: async () => mockDashboard });
      }
      if (String(url).includes('/api/llm-audit/events')) {
        return Promise.resolve({ ok: true, json: async () => mockEvents });
      }
      return Promise.resolve({ ok: true, json: async () => ({}) });
    });
  });

  it('renders rolling KPIs, charts, model leaderboard, and recent events', async () => {
    render(<LLMAuditView onNavigateBack={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText('LLM Performance Audit')).toBeInTheDocument();
      expect(screen.getByText('83.33%')).toBeInTheDocument();
      expect(screen.getByText('142.5 tok/s')).toBeInTheDocument();
    });

    expect(screen.getByRole('img', { name: /Rolling LLM outcomes/i })).toBeInTheDocument();
    expect(screen.getByRole('img', { name: /Rolling p50 and p95 latency/i })).toBeInTheDocument();
    expect(screen.getAllByText('gemini-3.8-flash').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('Read timed out after 120s')).toBeInTheDocument();
  });

  it('re-fetches with updated rolling window when window button is clicked', async () => {
    render(<LLMAuditView />);

    await waitFor(() => {
      expect(screen.getByText('83.33%')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: '24H' }));

    await waitFor(() => {
      const urls = global.fetch.mock.calls.map(([u]) => String(u));
      expect(urls.some((u) => u.includes('/api/llm-audit/dashboard?window=24h'))).toBe(true);
    });
  });
});
