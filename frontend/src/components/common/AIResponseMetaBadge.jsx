import React from 'react';
import { Clock, Sparkles, Database } from 'lucide-react';
import {
  formatResponseTime,
  formatLocalTimestamp,
  formatFullTimestampTooltip,
  formatModelDisplayName
} from '../../utils/formatters';
import ResponseIdBadge from './ResponseIdBadge';

/**
 * Unified compact AI response metadata pill displaying:
 * Model · Local Timestamp (full ISO on hover) · Duration [· cached]
 * Optionally renders ResponseIdBadge inline when requestId is provided.
 */
export default function AIResponseMetaBadge({
  model = null,
  generatedAt = null,
  timestamp = null,
  responseTimeMs = null,
  ms = null,
  cached = false,
  requestId = null,
  prefix = '',
  size = 'xs',
  className = '',
  style = {}
}) {
  const displayModel = formatModelDisplayName(model);
  const rawTs = generatedAt || timestamp;
  const displayTimestamp = formatLocalTimestamp(rawTs);
  const fullIso = formatFullTimestampTooltip(rawTs);
  const displayTime = formatResponseTime(responseTimeMs ?? ms);
  const hasId = typeof requestId === 'string' && requestId.trim().length > 0;

  if (!displayModel && !displayTimestamp && !displayTime && !hasId) {
    return null;
  }

  const isSmall = size === 'sm';
  const iconSize = isSmall ? 12 : 11;
  const hasMetaPill = Boolean(displayModel || displayTimestamp || displayTime);

  const tooltipParts = [];
  if (displayModel) tooltipParts.push(`Model: ${displayModel}`);
  if (fullIso) tooltipParts.push(`Generated: ${fullIso}`);
  if (displayTime) tooltipParts.push(`Time taken: ${displayTime}`);
  if (cached) tooltipParts.push('Served from cache (original generation metrics)');

  const pillNode = hasMetaPill ? (
    <span
      className={`ai-response-meta-badge ai-response-time-badge ${className}`.trim()}
      data-testid="ai-response-meta"
      title={tooltipParts.join(' · ')}
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        flexWrap: 'wrap',
        gap: '5px',
        fontSize: isSmall ? '0.73rem' : '0.68rem',
        fontWeight: 600,
        fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
        color: 'var(--text-secondary, #64748b)',
        background: 'rgba(148, 163, 184, 0.12)',
        border: '1px solid rgba(148, 163, 184, 0.24)',
        padding: isSmall ? '2px 8px' : '1px 7px',
        borderRadius: '999px',
        lineHeight: 1.4,
        whiteSpace: 'nowrap',
        flexShrink: 0,
        ...style
      }}
    >
      {displayModel && (
        <span
          data-testid="ai-response-model"
          style={{ display: 'inline-flex', alignItems: 'center', gap: '3px' }}
        >
          <Sparkles size={iconSize} style={{ flexShrink: 0, opacity: 0.85 }} />
          <span>{displayModel}</span>
        </span>
      )}
      {displayModel && (displayTimestamp || displayTime) && (
        <span aria-hidden="true" style={{ opacity: 0.45 }}>·</span>
      )}
      {displayTimestamp && (
        <span
          data-testid="ai-response-timestamp"
          title={fullIso || displayTimestamp}
          style={{ opacity: 0.9 }}
        >
          {displayTimestamp}
        </span>
      )}
      {displayTimestamp && displayTime && (
        <span aria-hidden="true" style={{ opacity: 0.45 }}>·</span>
      )}
      {displayTime && (
        <span
          data-testid="ai-response-time"
          title={`AI response time: ${displayTime}`}
          style={{ display: 'inline-flex', alignItems: 'center', gap: '3px' }}
        >
          <Clock size={iconSize} style={{ flexShrink: 0, opacity: 0.85 }} />
          <span>{prefix ? `${prefix}${displayTime}` : displayTime}</span>
        </span>
      )}
      {cached && (
        <>
          <span aria-hidden="true" style={{ opacity: 0.45 }}>·</span>
          <span
            data-testid="ai-response-cached"
            title="Served from cache with original generation metadata"
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: '2px',
              opacity: 0.78,
              fontWeight: 500
            }}
          >
            <Database size={iconSize - 1} style={{ flexShrink: 0 }} />
            <span>cached</span>
          </span>
        </>
      )}
    </span>
  ) : null;

  if (!hasId) return pillNode;

  return (
    <span
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        flexWrap: 'wrap',
        gap: '5px',
        flexShrink: 0
      }}
    >
      {pillNode}
      <ResponseIdBadge id={requestId} size={size} />
    </span>
  );
}
