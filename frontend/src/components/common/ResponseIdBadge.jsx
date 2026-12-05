import React, { useState } from 'react';
import { Copy, Check } from 'lucide-react';

export default function ResponseIdBadge({
  id,
  size = 'xs',
  className = '',
  style = {}
}) {
  const [copied, setCopied] = useState(false);
  const fullId = typeof id === 'string' ? id.trim() : '';
  if (!fullId) return null;

  const shortId = fullId.length > 10 ? fullId.slice(0, 8) : fullId;
  const isSmall = size === 'sm';
  const iconSize = isSmall ? 11 : 10;

  const handleCopy = (e) => {
    e.stopPropagation();
    try {
      if (navigator?.clipboard?.writeText) {
        navigator.clipboard.writeText(fullId);
      }
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } catch {
      // Non-fatal
    }
  };

  return (
    <button
      type="button"
      onClick={handleCopy}
      className={`ai-response-id-badge ${className}`.trim()}
      data-testid="ai-response-id"
      data-request-id={fullId}
      title={copied ? `Copied ${fullId}` : `Response ID: ${fullId} (click to copy)`}
      aria-label={`Copy response ID ${fullId}`}
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: '4px',
        fontSize: isSmall ? '0.7rem' : '0.66rem',
        fontWeight: 600,
        fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
        color: copied ? '#10b981' : 'var(--text-secondary, #64748b)',
        background: copied ? 'rgba(16, 185, 129, 0.12)' : 'rgba(148, 163, 184, 0.1)',
        border: `1px solid ${copied ? 'rgba(16, 185, 129, 0.35)' : 'rgba(148, 163, 184, 0.22)'}`,
        padding: isSmall ? '2px 7px' : '1px 6px',
        borderRadius: '999px',
        lineHeight: 1.4,
        whiteSpace: 'nowrap',
        flexShrink: 0,
        cursor: 'pointer',
        ...style
      }}
    >
      <span>#{shortId}</span>
      {copied ? (
        <Check size={iconSize} style={{ flexShrink: 0 }} />
      ) : (
        <Copy size={iconSize} style={{ flexShrink: 0, opacity: 0.8 }} />
      )}
    </button>
  );
}
