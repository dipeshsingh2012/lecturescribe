import React from 'react';
import { X } from 'lucide-react';

/**
 * Shared slide-over drawer panel anchored inside a relative transcript/study pane.
 */
export default function SlideOverDrawer({
  icon,
  title,
  countBadge,
  headerBadge,
  headerActions,
  onClose,
  closeAriaLabel = 'Close Panel',
  children
}) {
  return (
    <div style={{
      position: 'absolute',
      inset: 0,
      zIndex: 50,
      background: 'var(--panel-bg)',
      display: 'flex',
      flexDirection: 'column',
      borderLeft: '1px solid var(--border-color)',
      boxShadow: '-4px 0 20px rgba(0, 0, 0, 0.15)',
      overflow: 'hidden'
    }}>
      {/* Header */}
      <div style={{
        padding: '12px 16px',
        borderBottom: '1px solid var(--border-color)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        background: 'var(--card-bg)'
      }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          {icon}
          <span style={{ fontWeight: 700, fontSize: '0.9rem', color: 'var(--text-primary)' }}>
            {title}
          </span>
          {countBadge !== undefined && countBadge !== null && (
            <span style={{
              fontSize: '0.72rem',
              padding: '2px 8px',
              borderRadius: '12px',
              background: 'var(--highlight-bg)',
              color: 'var(--theme-primary)',
              fontWeight: 600
            }}>
              {countBadge}
            </span>
          )}
          {headerBadge}
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          {headerActions}
          <button
            onClick={onClose}
            aria-label={closeAriaLabel}
            style={{
              background: 'transparent',
              border: 'none',
              color: 'var(--text-secondary)',
              cursor: 'pointer',
              padding: '4px',
              borderRadius: '4px',
              display: 'flex',
              alignItems: 'center'
            }}
          >
            <X size={17} />
          </button>
        </div>
      </div>

      {children}
    </div>
  );
}
