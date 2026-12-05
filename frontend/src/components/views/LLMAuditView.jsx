import React, { useState, useEffect, useCallback, useMemo } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Cpu,
  Download,
  Gauge,
  RefreshCw,
  ShieldAlert,
  Timer,
  Zap
} from 'lucide-react';
import { API_BASE } from '../../utils/constants';

const WINDOWS = [
  { id: '1h', label: '1H' },
  { id: '6h', label: '6H' },
  { id: '24h', label: '24H' },
  { id: '7d', label: '7D' },
  { id: '30d', label: '30D' },
  { id: '90d', label: '90D' }
];

const STATUS_BADGE = {
  success: { bg: 'rgba(16, 185, 129, 0.14)', color: '#10b981', label: 'Success' },
  timeout: { bg: 'rgba(245, 158, 11, 0.16)', color: '#f59e0b', label: 'Timeout' },
  rate_limited: { bg: 'rgba(168, 85, 247, 0.16)', color: '#a855f7', label: '429 Limit' },
  parse_error: { bg: 'rgba(236, 72, 153, 0.15)', color: '#ec4899', label: 'Parse Error' },
  empty_response: { bg: 'rgba(236, 72, 153, 0.15)', color: '#ec4899', label: 'Empty' },
  http_error: { bg: 'rgba(239, 68, 68, 0.15)', color: '#ef4444', label: 'HTTP Error' },
  network_error: { bg: 'rgba(239, 68, 68, 0.15)', color: '#ef4444', label: 'Network' },
  exception: { bg: 'rgba(239, 68, 68, 0.15)', color: '#ef4444', label: 'Exception' }
};

function formatMs(ms) {
  if (ms === null || ms === undefined || Number.isNaN(Number(ms))) return '—';
  const n = Number(ms);
  return n >= 1000 ? `${(n / 1000).toFixed(2)}s` : `${Math.round(n)}ms`;
}

function formatNum(n) {
  if (n === null || n === undefined) return '—';
  return Number(n).toLocaleString();
}

function formatBucketLabel(bucket) {
  if (!bucket) return '';
  if (bucket.length === 10) return bucket.slice(5); // MM-DD
  if (bucket.includes('T')) return bucket.slice(11, 16); // HH:MM
  return bucket;
}

function RollingOutcomesChart({ series }) {
  if (!series || series.length === 0) {
    return (
      <div style={{ padding: '28px 16px', textAlign: 'center', color: 'var(--text-secondary)', fontSize: '0.84rem' }}>
        No rolling telemetry recorded in this window yet.
      </div>
    );
  }
  const maxTotal = Math.max(...series.map((s) => s.total_calls || 0), 1);
  const width = 620;
  const height = 175;
  const padLeft = 34;
  const padBottom = 26;
  const padTop = 10;
  const plotW = width - padLeft - 12;
  const plotH = height - padBottom - padTop;
  const barGap = 4;
  const barW = Math.max(6, Math.min(34, (plotW / series.length) - barGap));

  return (
    <svg viewBox={`0 0 ${width} ${height}`} style={{ width: '100%', height: '185px', display: 'block' }} role="img" aria-label="Rolling LLM outcomes over time">
      {[0, 0.5, 1].map((frac) => {
        const y = padTop + plotH * (1 - frac);
        return (
          <g key={frac}>
            <line x1={padLeft} y1={y} x2={width - 8} y2={y} stroke="var(--border-color)" strokeDasharray="3 3" strokeWidth="1" />
            <text x={padLeft - 6} y={y + 3} textAnchor="end" fontSize="10" fill="var(--text-secondary)">
              {Math.round(maxTotal * frac)}
            </text>
          </g>
        );
      })}
      {series.map((bucket, idx) => {
        const x = padLeft + idx * (plotW / series.length) + (plotW / series.length - barW) / 2;
        const ok = bucket.success_count || 0;
        const to = bucket.timeout_count || 0;
        const rl = bucket.rate_limited_count || 0;
        const err = (bucket.parse_error_count || 0) + (bucket.error_count || 0);
        const segs = [
          { val: ok, color: '#10b981', label: 'Success' },
          { val: to, color: '#f59e0b', label: 'Timeout' },
          { val: rl, color: '#a855f7', label: '429' },
          { val: err, color: '#ef4444', label: 'Error' }
        ];
        let cursorY = padTop + plotH;
        const showTick = series.length <= 10 || idx === 0 || idx === series.length - 1 || idx % Math.ceil(series.length / 6) === 0;
        return (
          <g key={bucket.bucket || idx}>
            {segs.map((seg) => {
              if (!seg.val) return null;
              const h = (seg.val / maxTotal) * plotH;
              cursorY -= h;
              return (
                <rect key={seg.label} x={x} y={cursorY} width={barW} height={Math.max(1.5, h)} rx="2" fill={seg.color}>
                  <title>{`${bucket.bucket} • ${seg.label}: ${seg.val}`}</title>
                </rect>
              );
            })}
            {showTick && (
              <text x={x + barW / 2} y={height - 8} textAnchor="middle" fontSize="9.5" fill="var(--text-secondary)">
                {formatBucketLabel(bucket.bucket)}
              </text>
            )}
          </g>
        );
      })}
    </svg>
  );
}

function RollingLatencyChart({ series }) {
  const valid = (series || []).filter((s) => s.p50_latency_ms != null || s.p95_latency_ms != null);
  if (valid.length === 0) {
    return (
      <div style={{ padding: '28px 16px', textAlign: 'center', color: 'var(--text-secondary)', fontSize: '0.84rem' }}>
        No latency samples in this window yet.
      </div>
    );
  }
  const maxLat = Math.max(...valid.map((s) => Math.max(s.p95_latency_ms || 0, s.p50_latency_ms || 0)), 100);
  const width = 620;
  const height = 175;
  const padLeft = 46;
  const padBottom = 26;
  const padTop = 10;
  const plotW = width - padLeft - 14;
  const plotH = height - padBottom - padTop;

  const toPoint = (idx, val) => {
    const x = valid.length === 1 ? padLeft + plotW / 2 : padLeft + (idx / (valid.length - 1)) * plotW;
    const y = padTop + plotH - ((val || 0) / maxLat) * plotH;
    return [x, y];
  };

  const p50Path = valid.map((s, i) => toPoint(i, s.p50_latency_ms || 0)).map(([x, y], i) => `${i === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`).join(' ');
  const p95Path = valid.map((s, i) => toPoint(i, s.p95_latency_ms || 0)).map(([x, y], i) => `${i === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`).join(' ');

  return (
    <svg viewBox={`0 0 ${width} ${height}`} style={{ width: '100%', height: '185px', display: 'block' }} role="img" aria-label="Rolling p50 and p95 latency">
      {[0, 0.5, 1].map((frac) => {
        const y = padTop + plotH * (1 - frac);
        return (
          <g key={frac}>
            <line x1={padLeft} y1={y} x2={width - 10} y2={y} stroke="var(--border-color)" strokeDasharray="3 3" strokeWidth="1" />
            <text x={padLeft - 6} y={y + 3} textAnchor="end" fontSize="10" fill="var(--text-secondary)">
              {formatMs(maxLat * frac)}
            </text>
          </g>
        );
      })}
      <path d={p95Path} fill="none" stroke="#f59e0b" strokeWidth="2" />
      <path d={p50Path} fill="none" stroke="#3b82f6" strokeWidth="2.2" />
      {valid.map((s, idx) => {
        const [x50, y50] = toPoint(idx, s.p50_latency_ms || 0);
        const [x95, y95] = toPoint(idx, s.p95_latency_ms || 0);
        const showTick = valid.length <= 10 || idx === 0 || idx === valid.length - 1 || idx % Math.ceil(valid.length / 6) === 0;
        return (
          <g key={s.bucket || idx}>
            <circle cx={x95} cy={y95} r="3" fill="#f59e0b">
              <title>{`${s.bucket} • p95: ${formatMs(s.p95_latency_ms)}`}</title>
            </circle>
            <circle cx={x50} cy={y50} r="3" fill="#3b82f6">
              <title>{`${s.bucket} • p50: ${formatMs(s.p50_latency_ms)}`}</title>
            </circle>
            {showTick && (
              <text x={x50} y={height - 8} textAnchor="middle" fontSize="9.5" fill="var(--text-secondary)">
                {formatBucketLabel(s.bucket)}
              </text>
            )}
          </g>
        );
      })}
    </svg>
  );
}

export default function LLMAuditView({ onNavigateBack }) {
  const [windowRange, setWindowRange] = useState('7d');
  const [providerFilter, setProviderFilter] = useState('');
  const [taskFilter, setTaskFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [modelFilter, setModelFilter] = useState('');
  const [autoRefresh, setAutoRefresh] = useState(false);

  const [dashboard, setDashboard] = useState(null);
  const [events, setEvents] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [expandedId, setExpandedId] = useState(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const dashParams = new URLSearchParams({ window: windowRange });
      if (providerFilter) dashParams.set('provider', providerFilter);
      if (taskFilter) dashParams.set('task_type', taskFilter);
      if (modelFilter) dashParams.set('model_name', modelFilter);

      const evParams = new URLSearchParams({ window: windowRange, limit: '100' });
      if (providerFilter) evParams.set('provider', providerFilter);
      if (taskFilter) evParams.set('task_type', taskFilter);
      if (modelFilter) evParams.set('model_name', modelFilter);
      if (statusFilter) evParams.set('status', statusFilter);

      const [dashRes, evRes] = await Promise.all([
        fetch(`${API_BASE}/api/llm-audit/dashboard?${dashParams.toString()}`),
        fetch(`${API_BASE}/api/llm-audit/events?${evParams.toString()}`)
      ]);
      if (!dashRes.ok) throw new Error(`Dashboard request failed (${dashRes.status})`);
      if (!evRes.ok) throw new Error(`Events request failed (${evRes.status})`);
      const [dashJson, evJson] = await Promise.all([dashRes.json(), evRes.json()]);
      setDashboard(dashJson);
      setEvents(evJson.events || []);
    } catch (err) {
      setError(err.message || 'Failed to load LLM audit metrics');
    } finally {
      setLoading(false);
    }
  }, [windowRange, providerFilter, taskFilter, modelFilter, statusFilter]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  useEffect(() => {
    if (!autoRefresh) return undefined;
    const id = setInterval(loadData, 30000);
    return () => clearInterval(id);
  }, [autoRefresh, loadData]);

  const kpis = dashboard?.kpis || {};
  const models = dashboard?.models || [];
  const tasks = dashboard?.tasks || [];
  const series = dashboard?.series || [];

  const availableTasks = useMemo(() => {
    const set = new Set(tasks.map((t) => t.task_type).filter(Boolean));
    if (taskFilter) set.add(taskFilter);
    return Array.from(set).sort();
  }, [tasks, taskFilter]);

  const exportUrl = (format) => {
    const p = new URLSearchParams({ window: windowRange, format });
    if (providerFilter) p.set('provider', providerFilter);
    if (taskFilter) p.set('task_type', taskFilter);
    if (modelFilter) p.set('model_name', modelFilter);
    if (statusFilter) p.set('status', statusFilter);
    return `${API_BASE}/api/llm-audit/export?${p.toString()}`;
  };

  const kpiCards = [
    { label: 'Total Calls', value: formatNum(kpis.total_calls ?? 0), sub: `Fallback: ${kpis.fallback_rate ?? 0}%`, icon: Activity, accent: 'var(--theme-primary)' },
    { label: 'Success Rate', value: `${kpis.success_rate ?? 0}%`, sub: `${formatNum(kpis.success_count ?? 0)} succeeded`, icon: CheckCircle2, accent: '#10b981' },
    { label: 'Timeouts', value: formatNum(kpis.timeout_count ?? 0), sub: `${kpis.timeout_rate ?? 0}% of calls`, icon: Timer, accent: '#f59e0b' },
    { label: 'Rate Limits (429)', value: formatNum(kpis.rate_limited_count ?? 0), sub: `${kpis.rate_limited_rate ?? 0}% of calls`, icon: ShieldAlert, accent: '#a855f7' },
    { label: 'p95 Latency', value: formatMs(kpis.p95_latency_ms), sub: `p50: ${formatMs(kpis.p50_latency_ms)}`, icon: Clock, accent: '#3b82f6' },
    { label: 'Throughput', value: kpis.avg_tokens_per_sec != null ? `${kpis.avg_tokens_per_sec} tok/s` : '—', sub: `${formatNum(kpis.total_tokens ?? 0)} tokens`, icon: Zap, accent: '#06b6d4' }
  ];

  return (
    <div style={{ flex: 1, overflowY: 'auto', padding: '20px 24px 48px', background: 'var(--bg-dark)', color: 'var(--text-primary)' }}>
      <div style={{ maxWidth: '1320px', margin: '0 auto', display: 'flex', flexDirection: 'column', gap: '18px' }}>
        {/* Header Bar */}
        <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: '12px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
            {typeof onNavigateBack === 'function' && (
              <button
                type="button"
                onClick={onNavigateBack}
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '6px',
                  padding: '6px 12px',
                  borderRadius: '8px',
                  border: '1px solid var(--border-color)',
                  background: 'var(--card-bg)',
                  color: 'var(--text-primary)',
                  cursor: 'pointer',
                  fontSize: '0.82rem',
                  fontWeight: 600
                }}
              >
                <ArrowLeft size={14} /> Back
              </button>
            )}
            <div>
              <h1 style={{ margin: 0, fontSize: '1.35rem', fontWeight: 800, display: 'flex', alignItems: 'center', gap: '8px' }}>
                <Gauge size={20} color="var(--theme-primary)" />
                LLM Performance Audit
              </h1>
              <p style={{ margin: '2px 0 0', fontSize: '0.82rem', color: 'var(--text-secondary)' }}>
                Rolling reliability, timeouts, rate limits, latency percentiles, and token telemetry across all models.
              </p>
            </div>
          </div>

          <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '8px' }}>
            {/* Rolling Window Selector */}
            <div style={{ display: 'inline-flex', background: 'var(--card-bg)', border: '1px solid var(--border-color)', borderRadius: '8px', padding: '2px' }}>
              {WINDOWS.map((w) => (
                <button
                  key={w.id}
                  type="button"
                  onClick={() => setWindowRange(w.id)}
                  style={{
                    padding: '5px 10px',
                    borderRadius: '6px',
                    border: 'none',
                    cursor: 'pointer',
                    fontSize: '0.78rem',
                    fontWeight: 700,
                    background: windowRange === w.id ? 'var(--theme-primary)' : 'transparent',
                    color: windowRange === w.id ? '#ffffff' : 'var(--text-secondary)'
                  }}
                >
                  {w.label}
                </button>
              ))}
            </div>

            <select
              aria-label="Filter by provider"
              value={providerFilter}
              onChange={(e) => setProviderFilter(e.target.value)}
              style={{ padding: '6px 10px', borderRadius: '8px', border: '1px solid var(--border-color)', background: 'var(--card-bg)', color: 'var(--text-primary)', fontSize: '0.8rem' }}
            >
              <option value="">All Providers</option>
              <option value="gemini">Gemini</option>
              <option value="groq">Groq</option>
            </select>

            <select
              aria-label="Filter by task type"
              value={taskFilter}
              onChange={(e) => setTaskFilter(e.target.value)}
              style={{ padding: '6px 10px', borderRadius: '8px', border: '1px solid var(--border-color)', background: 'var(--card-bg)', color: 'var(--text-primary)', fontSize: '0.8rem' }}
            >
              <option value="">All Tasks</option>
              {availableTasks.map((t) => (
                <option key={t} value={t}>{t}</option>
              ))}
            </select>

            <button
              type="button"
              onClick={() => setAutoRefresh((v) => !v)}
              style={{
                padding: '6px 10px',
                borderRadius: '8px',
                border: '1px solid var(--border-color)',
                background: autoRefresh ? 'rgba(16, 185, 129, 0.16)' : 'var(--card-bg)',
                color: autoRefresh ? '#10b981' : 'var(--text-secondary)',
                fontSize: '0.78rem',
                fontWeight: 600,
                cursor: 'pointer'
              }}
            >
              {autoRefresh ? 'Auto: 30s ON' : 'Auto: OFF'}
            </button>

            <button
              type="button"
              onClick={loadData}
              disabled={loading}
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '5px',
                padding: '6px 11px',
                borderRadius: '8px',
                border: '1px solid var(--border-color)',
                background: 'var(--card-bg)',
                color: 'var(--text-primary)',
                fontSize: '0.8rem',
                fontWeight: 600,
                cursor: 'pointer'
              }}
            >
              <RefreshCw size={14} /> Refresh
            </button>

            <a
              href={exportUrl('csv')}
              download
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '5px',
                padding: '6px 11px',
                borderRadius: '8px',
                border: '1px solid var(--border-color)',
                background: 'var(--card-bg)',
                color: 'var(--text-primary)',
                fontSize: '0.8rem',
                fontWeight: 600,
                textDecoration: 'none'
              }}
            >
              <Download size={14} /> CSV
            </a>

            <a
              href={exportUrl('jsonl')}
              download
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '5px',
                padding: '6px 11px',
                borderRadius: '8px',
                border: '1px solid var(--border-color)',
                background: 'var(--card-bg)',
                color: 'var(--text-primary)',
                fontSize: '0.8rem',
                fontWeight: 600,
                textDecoration: 'none'
              }}
            >
              <Download size={14} /> JSONL
            </a>
          </div>
        </div>

        {error && (
          <div style={{ padding: '12px 16px', borderRadius: '10px', background: 'rgba(239, 68, 68, 0.14)', border: '1px solid rgba(239, 68, 68, 0.35)', color: '#ef4444', display: 'flex', alignItems: 'center', gap: '8px', fontSize: '0.86rem' }}>
            <AlertTriangle size={16} /> {error}
          </div>
        )}

        {/* KPI Cards */}
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(185px, 1fr))', gap: '12px' }}>
          {kpiCards.map((c) => {
            const Icon = c.icon;
            return (
              <div key={c.label} style={{ background: 'var(--card-bg)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '14px 16px' }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '6px' }}>
                  <span style={{ fontSize: '0.76rem', fontWeight: 600, color: 'var(--text-secondary)', textTransform: 'uppercase', letterSpacing: '0.03em' }}>{c.label}</span>
                  <Icon size={16} color={c.accent} />
                </div>
                <div style={{ fontSize: '1.45rem', fontWeight: 800, color: 'var(--text-primary)' }}>{c.value}</div>
                <div style={{ fontSize: '0.76rem', color: 'var(--text-secondary)', marginTop: '3px' }}>{c.sub}</div>
              </div>
            );
          })}
        </div>

        {/* Rolling Charts */}
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(360px, 1fr))', gap: '14px' }}>
          <div style={{ background: 'var(--card-bg)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '16px' }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '8px' }}>
              <h2 style={{ margin: 0, fontSize: '0.95rem', fontWeight: 700 }}>Rolling Outcomes ({windowRange.toUpperCase()})</h2>
              <div style={{ display: 'flex', gap: '10px', fontSize: '0.72rem', color: 'var(--text-secondary)' }}>
                <span style={{ color: '#10b981' }}>● Success</span>
                <span style={{ color: '#f59e0b' }}>● Timeout</span>
                <span style={{ color: '#a855f7' }}>● 429</span>
                <span style={{ color: '#ef4444' }}>● Error</span>
              </div>
            </div>
            <RollingOutcomesChart series={series} />
          </div>

          <div style={{ background: 'var(--card-bg)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '16px' }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '8px' }}>
              <h2 style={{ margin: 0, fontSize: '0.95rem', fontWeight: 700 }}>Rolling Latency Trend</h2>
              <div style={{ display: 'flex', gap: '10px', fontSize: '0.72rem', color: 'var(--text-secondary)' }}>
                <span style={{ color: '#3b82f6' }}>● p50</span>
                <span style={{ color: '#f59e0b' }}>● p95</span>
              </div>
            </div>
            <RollingLatencyChart series={series} />
          </div>
        </div>

        {/* Model Performance Leaderboard */}
        <div style={{ background: 'var(--card-bg)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '16px' }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '12px' }}>
            <h2 style={{ margin: 0, fontSize: '0.98rem', fontWeight: 700, display: 'flex', alignItems: 'center', gap: '8px' }}>
              <Cpu size={16} color="var(--theme-primary)" /> Model Performance Leaderboard
            </h2>
            {modelFilter && (
              <button
                type="button"
                onClick={() => setModelFilter('')}
                style={{ fontSize: '0.76rem', padding: '3px 9px', borderRadius: '6px', border: '1px solid var(--border-color)', background: 'transparent', color: 'var(--text-secondary)', cursor: 'pointer' }}
              >
                Clear model filter: {modelFilter} ×
              </button>
            )}
          </div>
          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.82rem' }}>
              <thead>
                <tr style={{ borderBottom: '1px solid var(--border-color)', color: 'var(--text-secondary)', textAlign: 'left' }}>
                  <th style={{ padding: '8px 10px' }}>Model</th>
                  <th style={{ padding: '8px 10px' }}>Provider</th>
                  <th style={{ padding: '8px 10px' }}>Live Status</th>
                  <th style={{ padding: '8px 10px' }}>Calls</th>
                  <th style={{ padding: '8px 10px' }}>Success %</th>
                  <th style={{ padding: '8px 10px' }}>Timeouts</th>
                  <th style={{ padding: '8px 10px' }}>429s</th>
                  <th style={{ padding: '8px 10px' }}>p50 / p95</th>
                  <th style={{ padding: '8px 10px' }}>Avg Tok/s</th>
                  <th style={{ padding: '8px 10px' }}>Tokens</th>
                </tr>
              </thead>
              <tbody>
                {models.length === 0 ? (
                  <tr>
                    <td colSpan={10} style={{ padding: '18px 10px', textAlign: 'center', color: 'var(--text-secondary)' }}>
                      No model audit records found for this window.
                    </td>
                  </tr>
                ) : (
                  models.map((m) => (
                    <tr
                      key={`${m.provider}:${m.model_name}`}
                      onClick={() => setModelFilter(modelFilter === m.model_name ? '' : m.model_name)}
                      style={{
                        borderBottom: '1px solid var(--border-color)',
                        cursor: 'pointer',
                        background: modelFilter === m.model_name ? 'var(--highlight-bg)' : 'transparent'
                      }}
                    >
                      <td style={{ padding: '9px 10px', fontWeight: 700 }}>{m.model_name}</td>
                      <td style={{ padding: '9px 10px', textTransform: 'capitalize', color: 'var(--text-secondary)' }}>{m.provider}</td>
                      <td style={{ padding: '9px 10px' }}>
                        {m.cooling_down ? (
                          <span style={{ padding: '2px 7px', borderRadius: '99px', fontSize: '0.72rem', fontWeight: 700, background: 'rgba(245, 158, 11, 0.16)', color: '#f59e0b' }}>
                            Cooldown {m.cooldown_remaining_sec}s
                          </span>
                        ) : (
                          <span style={{ padding: '2px 7px', borderRadius: '99px', fontSize: '0.72rem', fontWeight: 700, background: 'rgba(16, 185, 129, 0.14)', color: '#10b981' }}>
                            Healthy
                          </span>
                        )}
                      </td>
                      <td style={{ padding: '9px 10px' }}>{formatNum(m.total_calls)}</td>
                      <td style={{ padding: '9px 10px', fontWeight: 700, color: m.success_rate >= 95 ? '#10b981' : m.success_rate >= 80 ? '#f59e0b' : '#ef4444' }}>
                        {m.success_rate}%
                      </td>
                      <td style={{ padding: '9px 10px', color: m.timeout_count ? '#f59e0b' : 'var(--text-secondary)' }}>
                        {m.timeout_count} ({m.timeout_rate}%)
                      </td>
                      <td style={{ padding: '9px 10px', color: m.rate_limited_count ? '#a855f7' : 'var(--text-secondary)' }}>
                        {m.rate_limited_count} ({m.rate_limited_rate}%)
                      </td>
                      <td style={{ padding: '9px 10px' }}>{formatMs(m.p50_latency_ms)} / {formatMs(m.p95_latency_ms)}</td>
                      <td style={{ padding: '9px 10px' }}>{m.avg_tokens_per_sec != null ? m.avg_tokens_per_sec : '—'}</td>
                      <td style={{ padding: '9px 10px' }}>{formatNum(m.total_tokens)}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>

        {/* Recent Events & Failures Log */}
        <div style={{ background: 'var(--card-bg)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '16px' }}>
          <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: '10px', marginBottom: '12px' }}>
            <h2 style={{ margin: 0, fontSize: '0.98rem', fontWeight: 700 }}>Recent LLM Calls & Failures ({events.length})</h2>
            <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
              {['', 'timeout', 'rate_limited', 'http_error', 'parse_error', 'success'].map((st) => (
                <button
                  key={st || 'all'}
                  type="button"
                  onClick={() => setStatusFilter(st)}
                  style={{
                    padding: '4px 10px',
                    borderRadius: '99px',
                    border: '1px solid var(--border-color)',
                    fontSize: '0.75rem',
                    fontWeight: 600,
                    cursor: 'pointer',
                    background: statusFilter === st ? 'var(--theme-primary)' : 'transparent',
                    color: statusFilter === st ? '#ffffff' : 'var(--text-secondary)'
                  }}
                >
                  {st ? (STATUS_BADGE[st]?.label || st) : 'All'}
                </button>
              ))}
            </div>
          </div>

          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.8rem' }}>
              <thead>
                <tr style={{ borderBottom: '1px solid var(--border-color)', color: 'var(--text-secondary)', textAlign: 'left' }}>
                  <th style={{ padding: '8px 8px', width: '24px' }} />
                  <th style={{ padding: '8px 8px' }}>Time</th>
                  <th style={{ padding: '8px 8px' }}>Status</th>
                  <th style={{ padding: '8px 8px' }}>Model</th>
                  <th style={{ padding: '8px 8px' }}>Task</th>
                  <th style={{ padding: '8px 8px' }}>Attempt</th>
                  <th style={{ padding: '8px 8px' }}>Latency / Timeout</th>
                  <th style={{ padding: '8px 8px' }}>Tokens</th>
                  <th style={{ padding: '8px 8px' }}>Error / Finish</th>
                </tr>
              </thead>
              <tbody>
                {events.length === 0 ? (
                  <tr>
                    <td colSpan={9} style={{ padding: '18px 10px', textAlign: 'center', color: 'var(--text-secondary)' }}>
                      No events match the current filters.
                    </td>
                  </tr>
                ) : (
                  events.map((ev, idx) => {
                    const rowKey = ev.id ?? `${ev.request_id}-${ev.attempt_index}-${idx}`;
                    const isOpen = expandedId === rowKey;
                    const badge = STATUS_BADGE[ev.status] || { bg: 'var(--panel-bg)', color: 'var(--text-secondary)', label: ev.status };
                    return (
                      <React.Fragment key={rowKey}>
                        <tr
                          onClick={() => setExpandedId(isOpen ? null : rowKey)}
                          style={{ borderBottom: '1px solid var(--border-color)', cursor: 'pointer' }}
                        >
                          <td style={{ padding: '8px 8px', color: 'var(--text-secondary)' }}>
                            {isOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                          </td>
                          <td style={{ padding: '8px 8px', whiteSpace: 'nowrap', color: 'var(--text-secondary)' }}>
                            {ev.created_at ? new Date(ev.created_at).toLocaleString() : '—'}
                          </td>
                          <td style={{ padding: '8px 8px' }}>
                            <span style={{ padding: '2px 8px', borderRadius: '99px', fontSize: '0.72rem', fontWeight: 700, background: badge.bg, color: badge.color }}>
                              {badge.label}{ev.http_status_code ? ` (${ev.http_status_code})` : ''}
                            </span>
                          </td>
                          <td style={{ padding: '8px 8px', fontWeight: 600 }}>{ev.model_name}</td>
                          <td style={{ padding: '8px 8px', color: 'var(--text-secondary)' }}>{ev.task_type}</td>
                          <td style={{ padding: '8px 8px' }}>#{ev.attempt_index ?? 0}</td>
                          <td style={{ padding: '8px 8px', whiteSpace: 'nowrap' }}>
                            {formatMs(ev.latency_ms)}{ev.timeout_sec ? ` / ${ev.timeout_sec}s` : ''}
                          </td>
                          <td style={{ padding: '8px 8px' }}>{ev.total_tokens != null ? formatNum(ev.total_tokens) : '—'}</td>
                          <td style={{ padding: '8px 8px', maxWidth: '280px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', color: ev.error_message ? '#ef4444' : 'var(--text-secondary)' }}>
                            {ev.error_message || ev.finish_reason || '—'}
                          </td>
                        </tr>
                        {isOpen && (
                          <tr style={{ borderBottom: '1px solid var(--border-color)', background: 'var(--panel-bg)' }}>
                            <td colSpan={9} style={{ padding: '12px 16px' }}>
                              <pre style={{ margin: 0, fontSize: '0.75rem', whiteSpace: 'pre-wrap', wordBreak: 'break-word', color: 'var(--text-secondary)' }}>
                                {JSON.stringify(ev, null, 2)}
                              </pre>
                            </td>
                          </tr>
                        )}
                      </React.Fragment>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
}
