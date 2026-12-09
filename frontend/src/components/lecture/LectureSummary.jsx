import React, { useState } from 'react';
import {
  FileText,
  BookOpen,
  Copy,
  Check,
  RefreshCw,
  Sparkles,
  AlertCircle,
  Maximize2,
  Minimize2,
  ExternalLink,
  Headphones,
  Pencil,
  Save,
  X
} from 'lucide-react';
import MarkdownWithTimestamps from '../common/MarkdownWithTimestamps';
import MathRenderer, { hasLatexMath } from '../common/MathRenderer';
import ResponseTimeBadge from '../common/ResponseTimeBadge';
import LecturePodcastPlayer from './LecturePodcastPlayer';

export default function LectureSummary({
  summaryHook,
  activeData,
  handleCueClick,
  handleCrossLectureClick,
  isExpanded = false,
  onToggleExpand
}) {
  const [isPodcastOpen, setIsPodcastOpen] = useState(false);
  const [isEditingSummary, setIsEditingSummary] = useState(false);
  const [editMarkdownText, setEditMarkdownText] = useState('');
  const [editSubmissionText, setEditSubmissionText] = useState('');
  const [isSavingCustom, setIsSavingCustom] = useState(false);

  const {
    currentSummary,
    currentSummaryResponseTimeMs,
    viewMode,
    setViewMode,
    loading,
    generating,
    generatingShortSubmission = false,
    error,
    copiedField,
    copyText,
    generateSummary,
    generateShortSubmission,
    saveCustomSummary,
    transcriptAvailable
  } = summaryHook;

  const currentSubmissionText = currentSummary?.submissionText || '';
  const wordCount = currentSummary?.wordCount || (
    currentSubmissionText ? currentSubmissionText.trim().split(/\s+/).filter(Boolean).length : 0
  );
  const currentShortSubmission = (
    currentSummary?.submissionSummary100 ||
    currentSummary?.submission_summary_100 ||
    ''
  ).trim();
  const shortWordCount = currentShortSubmission
    ? currentShortSubmission.split(/\s+/).filter(Boolean).length
    : 0;

  const handleOpenEditor = () => {
    setEditMarkdownText(currentSummary?.markdownText || '');
    setEditSubmissionText(currentSummary?.submissionText || '');
    setIsEditingSummary(true);
  };

  const handleSaveEditor = async () => {
    setIsSavingCustom(true);
    try {
      if (typeof saveCustomSummary === 'function') {
        await saveCustomSummary({
          markdownText: editMarkdownText,
          submissionText: editSubmissionText,
          summaryType: 'comprehensive'
        });
      }
      setIsEditingSummary(false);
    } finally {
      setIsSavingCustom(false);
    }
  };

  const handlePopOutWindow = () => {
    if (typeof window === 'undefined') return;
    const title = activeData?.title ? `${activeData.title} — Summary Notes` : 'Lecture Summary';
    const popup = window.open('', '_blank', 'width=920,height=880,menubar=no,toolbar=no,location=no,status=no,resizable=yes,scrollbars=yes');
    if (!popup) {
      alert('Pop-up window was blocked by your browser. Please allow popups for this site.');
      return;
    }

    const currentStyles = Array.from(document.querySelectorAll('style, link[rel="stylesheet"]'))
      .map(el => el.outerHTML)
      .join('\n');

    const contentHtml = document.querySelector('.summary-markdown-container, .summary-submission-container')?.innerHTML ||
      (currentSummary ? (viewMode === 'submission' ? currentSubmissionText : currentSummary.markdownText) : 'No summary content available.');

    popup.document.write(`<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>${title}</title>
  ${currentStyles}
  <style>
    body {
      background: var(--bg-dark, #0d1117);
      color: var(--text-primary, #e6edf3);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
      margin: 0;
      padding: 32px 20px;
      display: flex;
      justify-content: center;
      -webkit-font-smoothing: antialiased;
    }
    .popout-reader-wrap {
      max-width: 880px;
      width: 100%;
      background: var(--card-bg, #161b22);
      border: 1px solid var(--border-color, rgba(255, 255, 255, 0.12));
      border-radius: 12px;
      padding: 36px 44px;
      box-shadow: 0 8px 30px rgba(0, 0, 0, 0.25);
      line-height: 1.8;
    }
    .popout-topbar {
      border-bottom: 1px solid var(--border-color, rgba(255, 255, 255, 0.12));
      padding-bottom: 18px;
      margin-bottom: 24px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: 12px;
    }
    .popout-title {
      font-size: 1.25rem;
      font-weight: 700;
      margin: 0;
      color: var(--text-primary, #e6edf3);
    }
    .popout-subtitle {
      font-size: 0.8rem;
      color: var(--text-secondary, #8b949e);
      margin-top: 4px;
    }
    .popout-print-btn {
      background: var(--panel-bg, #21262d);
      border: 1px solid var(--border-color, rgba(255, 255, 255, 0.15));
      color: var(--text-primary, #e6edf3);
      padding: 6px 14px;
      border-radius: 6px;
      font-size: 0.8rem;
      cursor: pointer;
      font-weight: 600;
      transition: background 0.15s ease;
    }
    .popout-print-btn:hover {
      background: var(--theme-primary, #1f6feb);
      color: #ffffff;
    }
  </style>
</head>
<body>
  <div class="popout-reader-wrap">
    <div class="popout-topbar">
      <div>
        <h1 class="popout-title">${title}</h1>
        <div class="popout-subtitle">
          ${viewMode === 'submission' ? 'Assignment Submission Prose' : 'Study Notes'} • Detached Reading Window
        </div>
      </div>
      <button class="popout-print-btn" onclick="window.print()">Print / PDF</button>
    </div>
    <div class="popout-body">
      ${contentHtml}
    </div>
  </div>
  <script>
    document.addEventListener('click', function(e) {
      const btn = e.target.closest('button[data-timestamp], a[data-timestamp]');
      if (btn && window.opener) {
        const time = btn.getAttribute('data-timestamp') || btn.textContent.replace(/[^0-9:]/g, '').trim();
        if (time) {
          window.opener.postMessage({ type: 'LECTURESCRIBE_SEEK', timestamp: time }, '*');
        }
      }
    });
  </script>
</body>
</html>`);
    popup.document.close();
  };

  return (
    <div style={{
      flex: 1,
      minWidth: 0,
      minHeight: 0,
      background: 'var(--panel-bg)',
      display: 'flex',
      flexDirection: 'column',
      height: '100%',
      maxHeight: '100%',
      overflow: 'hidden',
      position: 'relative'
    }}>
      {/* Top Header */}
      <div className="summary-header-wrap" style={{
        padding: '12px 18px',
        borderBottom: '1px solid var(--border-color)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        flexWrap: 'wrap',
        gap: '10px',
        background: 'var(--card-bg)',
        flexShrink: 0
      }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
          <div style={{
            width: '32px',
            height: '32px',
            borderRadius: '50%',
            background: 'var(--highlight-bg)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            flexShrink: 0
          }}>
            <FileText size={18} color="var(--theme-primary)" />
          </div>
          <div>
            <h3 style={{ fontSize: '0.92rem', fontWeight: 700, margin: 0, color: 'var(--text-primary)' }}>
              Summary & Submissions
            </h3>
            <p style={{ fontSize: '0.72rem', color: 'var(--text-secondary)', margin: 0 }}>
              Structured Study Notes & Academic Assignment Prose
            </p>
          </div>
        </div>

        {/* Action Buttons: Podcast Audio, Pop-out, Expand/Restore, and Regenerate */}
        <div className="summary-actions-wrap" style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
          {currentSummary && (
            <button
              type="button"
              onClick={() => setIsPodcastOpen((prev) => !prev)}
              title={isPodcastOpen ? "Hide podcast audio player" : "Listen to single-narrator podcast recap (Google TTS)"}
              aria-label={isPodcastOpen ? "Hide podcast player" : "Listen to lecture summary podcast"}
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '6px',
                padding: '6px 12px',
                borderRadius: '8px',
                fontSize: '0.75rem',
                fontWeight: 600,
                cursor: 'pointer',
                border: isPodcastOpen ? '1px solid var(--theme-primary)' : '1px solid var(--border-color)',
                background: isPodcastOpen ? 'var(--highlight-bg)' : 'var(--panel-bg)',
                color: isPodcastOpen ? 'var(--theme-primary)' : 'var(--text-secondary)',
                transition: 'all 0.2s ease'
              }}
            >
              <Headphones size={13} />
              <span>{isPodcastOpen ? 'Hide Podcast' : 'Audio Podcast'}</span>
            </button>
          )}

          {currentSummary && (
            <button
              type="button"
              onClick={handlePopOutWindow}
              title="Pop out summary into a detached window"
              aria-label="Pop out summary into detached window"
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '6px',
                padding: '6px 12px',
                borderRadius: '8px',
                fontSize: '0.75rem',
                fontWeight: 600,
                cursor: 'pointer',
                border: '1px solid var(--border-color)',
                background: 'var(--panel-bg)',
                color: 'var(--text-secondary)',
                transition: 'all 0.2s ease'
              }}
            >
              <ExternalLink size={13} />
              <span>Pop Out</span>
            </button>
          )}

          {typeof onToggleExpand === 'function' && (
            <button
              type="button"
              onClick={onToggleExpand}
              title={isExpanded ? "Collapse back to split view (Esc)" : "Expand summary to full workspace (like VS Code)"}
              aria-label={isExpanded ? "Collapse reading view" : "Expand reading view"}
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '6px',
                padding: '6px 12px',
                borderRadius: '8px',
                fontSize: '0.75rem',
                fontWeight: 600,
                cursor: 'pointer',
                border: isExpanded ? '1px solid var(--theme-primary)' : '1px solid var(--border-color)',
                background: isExpanded ? 'var(--highlight-bg)' : 'var(--panel-bg)',
                color: isExpanded ? 'var(--theme-primary)' : 'var(--text-secondary)',
                transition: 'all 0.2s ease'
              }}
            >
              {isExpanded ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
              <span>{isExpanded ? 'Restore (Esc)' : 'Expand'}</span>
            </button>
          )}

          {/* Action: Edit / Paste Custom Summary */}
          <button
            type="button"
            data-testid="edit-paste-summary-btn"
            onClick={() => {
              if (isEditingSummary) {
                setIsEditingSummary(false);
              } else {
                handleOpenEditor();
              }
            }}
            title="Edit summary or paste from external AI"
            aria-label="Edit or Paste summary"
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: '6px',
              padding: '6px 12px',
              borderRadius: '8px',
              fontSize: '0.75rem',
              fontWeight: 600,
              cursor: 'pointer',
              border: isEditingSummary ? '1px solid var(--theme-primary)' : '1px solid var(--border-color)',
              background: isEditingSummary ? 'var(--highlight-bg)' : 'var(--panel-bg)',
              color: isEditingSummary ? 'var(--theme-primary)' : 'var(--text-secondary)',
              transition: 'all 0.2s ease'
            }}
          >
            <Pencil size={13} />
            <span>{isEditingSummary ? 'Cancel Edit' : 'Edit / Paste'}</span>
          </button>

          {/* Action: Regenerate */}
          <button
            type="button"
            onClick={() => generateSummary('comprehensive', true)}
            disabled={generating || !transcriptAvailable}
            title="Regenerate this summary from transcript"
            aria-label="Regenerate summary"
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: '6px',
              padding: '6px 12px',
              borderRadius: '8px',
              fontSize: '0.75rem',
              fontWeight: 600,
              cursor: generating || !transcriptAvailable ? 'not-allowed' : 'pointer',
              border: '1px solid var(--border-color)',
              background: 'var(--panel-bg)',
              color: 'var(--text-secondary)',
              opacity: generating || !transcriptAvailable ? 0.6 : 1,
              transition: 'all 0.2s ease'
            }}
          >
            <RefreshCw size={13} className={generating ? 'loading-pulse' : ''} />
            <span>{generating ? 'Generating...' : 'Regenerate'}</span>
          </button>
        </div>
      </div>

      {/* Outdated Summary Alert Banner */}
      {summaryHook.isOutdated && (
        <div style={{
          padding: '10px 18px',
          background: 'rgba(245, 158, 11, 0.12)',
          borderBottom: '1px solid rgba(245, 158, 11, 0.35)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: '10px'
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <AlertCircle size={16} color="#d97706" style={{ flexShrink: 0 }} />
            <span style={{ fontSize: '0.8rem', color: 'var(--text-primary)', fontWeight: 600 }}>
              Transcript Modified — Summary May Be Outdated
            </span>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <button
              type="button"
              onClick={() => {
                if (typeof summaryHook.clearOutdated === 'function') {
                  summaryHook.clearOutdated();
                } else if (typeof summaryHook.setIsOutdated === 'function') {
                  summaryHook.setIsOutdated(false);
                }
              }}
              title="Dismiss warning and keep current summary"
              aria-label="Dismiss outdated summary warning"
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '4px',
                padding: '4px 10px',
                borderRadius: '6px',
                fontSize: '0.74rem',
                fontWeight: 600,
                background: 'var(--card-bg)',
                color: 'var(--text-secondary)',
                border: '1px solid var(--border-color)',
                cursor: 'pointer'
              }}
            >
              <Check size={12} color="#10b981" />
              <span>Dismiss & Keep Current</span>
            </button>
            <button
              type="button"
              onClick={() => generateSummary('comprehensive', true)}
              disabled={generating || !transcriptAvailable}
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '6px',
                padding: '4px 10px',
                borderRadius: '6px',
                fontSize: '0.74rem',
                fontWeight: 700,
                background: '#d97706',
                color: '#ffffff',
                border: 'none',
                cursor: generating || !transcriptAvailable ? 'not-allowed' : 'pointer'
              }}
            >
              <RefreshCw size={12} className={generating ? 'loading-pulse' : ''} />
              <span>Regenerate Summary Now</span>
            </button>
          </div>
        </div>
      )}

      {/* Error Alert Banner with Paste Fallback */}
      {error && !isEditingSummary && (
        <div style={{
          padding: '10px 18px',
          background: 'rgba(239, 68, 68, 0.1)',
          borderBottom: '1px solid rgba(239, 68, 68, 0.3)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: '10px'
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <AlertCircle size={16} color="#ef4444" style={{ flexShrink: 0 }} />
            <span style={{ fontSize: '0.8rem', color: 'var(--text-primary)' }}>
              {error}
            </span>
          </div>
          <button
            type="button"
            onClick={handleOpenEditor}
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: '6px',
              padding: '4px 10px',
              borderRadius: '6px',
              fontSize: '0.74rem',
              fontWeight: 600,
              background: 'var(--theme-primary)',
              color: '#ffffff',
              border: 'none',
              cursor: 'pointer'
            }}
          >
            <Pencil size={12} />
            <span>Paste Custom Summary Instead</span>
          </button>
        </div>
      )}

      {/* Sub-bar: View Mode Selector & Word Count */}
      <div className="summary-sub-bar" style={{
        padding: '8px 18px',
        borderBottom: '1px solid var(--border-color)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        flexWrap: 'wrap',
        gap: '8px',
        background: 'var(--panel-bg)'
      }}>
        <div style={{
          display: 'inline-flex',
          background: 'var(--card-bg)',
          border: '1px solid var(--border-color)',
          borderRadius: '6px',
          padding: '2px',
          gap: '2px'
        }}>
          <button
            type="button"
            onClick={() => setViewMode('study')}
            aria-label="Study Notes View"
            style={{
              background: viewMode === 'study' ? 'var(--theme-primary)' : 'transparent',
              color: viewMode === 'study' ? '#ffffff' : 'var(--text-secondary)',
              border: 'none',
              padding: '4px 10px',
              borderRadius: '5px',
              fontSize: '0.74rem',
              fontWeight: viewMode === 'study' ? 700 : 500,
              cursor: 'pointer',
              display: 'inline-flex',
              alignItems: 'center',
              gap: '4px'
            }}
          >
            <BookOpen size={12} /> Study Notes
          </button>
          <button
            type="button"
            onClick={() => setViewMode('submission')}
            aria-label="Assignment Submission View"
            style={{
              background: viewMode === 'submission' ? 'var(--theme-primary)' : 'transparent',
              color: viewMode === 'submission' ? '#ffffff' : 'var(--text-secondary)',
              border: 'none',
              padding: '4px 10px',
              borderRadius: '5px',
              fontSize: '0.74rem',
              fontWeight: viewMode === 'submission' ? 700 : 500,
              cursor: 'pointer',
              display: 'inline-flex',
              alignItems: 'center',
              gap: '4px'
            }}
          >
            <FileText size={12} /> Submission Prose
          </button>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
          {isExpanded && (
            <span style={{
              fontSize: '0.72rem',
              color: 'var(--text-secondary)',
              background: 'var(--card-bg)',
              border: '1px solid var(--border-color)',
              padding: '2px 8px',
              borderRadius: '6px',
              display: 'inline-flex',
              alignItems: 'center',
              gap: '4px'
            }}>
              Press <kbd style={{ padding: '0 4px', background: 'var(--panel-bg)', borderRadius: '3px', border: '1px solid var(--border-color)', fontSize: '0.7rem' }}>Esc</kbd> to restore
            </span>
          )}

          {viewMode === 'submission' && Boolean(currentSubmissionText) && (
            <span style={{
              fontSize: '0.74rem',
              color: 'var(--text-secondary)',
              fontWeight: 600,
              display: 'inline-flex',
              alignItems: 'center',
              gap: '4px',
              padding: '2px 8px',
              borderRadius: '12px',
              background: 'var(--card-bg)',
              border: '1px solid var(--border-color)'
            }}>
              • {wordCount} words
            </span>
          )}

          <ResponseTimeBadge
            model={currentSummary?.model}
            generatedAt={currentSummary?.generated_at || currentSummary?.updatedAt || currentSummary?.createdAt}
            ms={currentSummary?.responseTimeMs ?? currentSummary?.response_time_ms ?? currentSummaryResponseTimeMs}
            cached={Boolean(currentSummary?.cached)}
            requestId={currentSummary?.request_id || currentSummary?.requestId}
          />

          {currentSummary && (
            <button
              type="button"
              onClick={() => {
                const textToCopy = viewMode === 'submission'
                  ? currentSummary.submissionText
                  : currentSummary.markdownText;
                copyText(textToCopy, viewMode);
              }}
              aria-label={viewMode === 'submission' ? 'Copy for Submission' : 'Copy Markdown'}
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '5px',
                padding: '4px 10px',
                borderRadius: '6px',
                fontSize: '0.75rem',
                fontWeight: 600,
                cursor: 'pointer',
                border: '1px solid var(--border-color)',
                background: copiedField === viewMode ? 'rgba(16, 185, 129, 0.15)' : 'var(--card-bg)',
                color: copiedField === viewMode ? '#10b981' : 'var(--text-primary)',
                transition: 'all 0.15s ease'
              }}
            >
              {copiedField === viewMode ? <Check size={13} color="#10b981" /> : <Copy size={13} />}
              <span>{copiedField === viewMode ? 'Copied!' : (viewMode === 'submission' ? 'Copy Submission' : 'Copy Markdown')}</span>
            </button>
          )}
        </div>
      </div>

      {/* Pinned Podcast Audio Player Dock (Visible when scrolling summary) */}
      {isPodcastOpen && (
        <div
          data-testid="lecture-podcast-dock"
          style={{
            borderBottom: '1px solid var(--border-color)',
            background: 'var(--panel-bg)',
            padding: isExpanded ? '12px 36px' : '10px 18px',
            flexShrink: 0,
            zIndex: 10
          }}
        >
          <div style={{
            maxWidth: isExpanded ? '920px' : '100%',
            margin: isExpanded ? '0 auto' : '0',
            width: '100%'
          }}>
            <LecturePodcastPlayer
              videoId={activeData?.videoId || currentSummary?.videoId || ''}
              title={activeData?.title || 'Lecture Summary'}
              mode={viewMode}
              summaryText={viewMode === 'submission' ? (currentSubmissionText || currentSummary?.submissionText || currentSummary?.submission_text || '') : (currentSummary?.markdownText || currentSummary?.markdown_text || '')}
              courseName={activeData?.courseName || activeData?.course_name || currentSummary?.courseName || currentSummary?.course_name || ''}
              autoPlay={true}
              onClose={() => setIsPodcastOpen(false)}
            />
          </div>
        </div>
      )}

      {/* Main Content Area */}
      <div className={`summary-scroll-area ${isExpanded ? 'is-expanded' : ''}`}>
        {isEditingSummary ? (
          <div style={{
            background: 'var(--card-bg)',
            border: '1px solid var(--border-color)',
            borderRadius: '10px',
            padding: '20px',
            display: 'flex',
            flexDirection: 'column',
            gap: '14px'
          }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '8px' }}>
              <div>
                <h4 style={{ margin: '0 0 4px', fontSize: '0.94rem', fontWeight: 700, color: 'var(--text-primary)' }}>
                  {viewMode === 'submission' ? 'Edit / Paste Assignment Submission Prose' : 'Edit / Paste Study Notes Summary'}
                </h4>
                <p style={{ margin: 0, fontSize: '0.76rem', color: 'var(--text-secondary)' }}>
                  Paste markdown from another AI or customize your summary notes directly. Switch between Study Notes and Submission Prose tabs above to edit both.
                </p>
              </div>
              <div style={{ display: 'flex', gap: '8px' }}>
                <button
                  type="button"
                  onClick={() => setIsEditingSummary(false)}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '4px',
                    padding: '6px 12px',
                    borderRadius: '6px',
                    border: '1px solid var(--border-color)',
                    background: 'transparent',
                    color: 'var(--text-secondary)',
                    fontSize: '0.78rem',
                    fontWeight: 600,
                    cursor: 'pointer'
                  }}
                >
                  <X size={13} /> Cancel
                </button>
                <button
                  type="button"
                  data-testid="save-custom-summary-btn"
                  disabled={isSavingCustom || (!editMarkdownText.trim() && !editSubmissionText.trim())}
                  onClick={handleSaveEditor}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '5px',
                    padding: '6px 14px',
                    borderRadius: '6px',
                    border: 'none',
                    background: 'var(--theme-primary)',
                    color: '#fff',
                    fontSize: '0.78rem',
                    fontWeight: 700,
                    cursor: 'pointer'
                  }}
                >
                  <Save size={13} /> {isSavingCustom ? 'Saving...' : 'Save Summary'}
                </button>
              </div>
            </div>

            {viewMode === 'study' ? (
              <textarea
                data-testid="custom-summary-textarea"
                aria-label="Edit Study Notes Markdown"
                value={editMarkdownText}
                onChange={(e) => setEditMarkdownText(e.target.value)}
                rows={16}
                placeholder="Paste or edit your Study Notes markdown here (supports # headings, bullet points, [MM:SS] timestamps, and LaTeX math)..."
                style={{
                  width: '100%',
                  boxSizing: 'border-box',
                  padding: '12px 14px',
                  borderRadius: '8px',
                  border: '1px solid var(--border-color)',
                  background: 'var(--panel-bg)',
                  color: 'var(--text-primary)',
                  fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
                  fontSize: '0.84rem',
                  lineHeight: 1.6,
                  resize: 'vertical',
                  outline: 'none'
                }}
              />
            ) : (
              <textarea
                data-testid="custom-submission-textarea"
                aria-label="Edit Assignment Submission Prose"
                value={editSubmissionText}
                onChange={(e) => setEditSubmissionText(e.target.value)}
                rows={12}
                placeholder="Paste or edit your concise Assignment Submission essay here..."
                style={{
                  width: '100%',
                  boxSizing: 'border-box',
                  padding: '12px 14px',
                  borderRadius: '8px',
                  border: '1px solid var(--border-color)',
                  background: 'var(--panel-bg)',
                  color: 'var(--text-primary)',
                  fontFamily: 'inherit',
                  fontSize: '0.88rem',
                  lineHeight: 1.65,
                  resize: 'vertical',
                  outline: 'none'
                }}
              />
            )}
            {hasLatexMath(viewMode === 'study' ? editMarkdownText : editSubmissionText) && (
              <div
                data-testid="custom-summary-math-preview"
                style={{
                  padding: '10px 14px',
                  borderRadius: '8px',
                  background: 'rgba(59, 130, 246, 0.06)',
                  border: '1px solid rgba(59, 130, 246, 0.2)',
                  maxHeight: '220px',
                  overflowY: 'auto',
                  color: 'var(--text-primary)',
                  fontSize: '0.86rem',
                  lineHeight: 1.6
                }}
              >
                <div style={{ fontSize: '0.68rem', fontWeight: 700, textTransform: 'uppercase', color: 'var(--theme-primary)', marginBottom: '4px' }}>
                  Live LaTeX & Markdown Preview
                </div>
                <MarkdownWithTimestamps
                  content={viewMode === 'study' ? editMarkdownText : editSubmissionText}
                  onCueClick={handleCueClick}
                  onCrossLectureClick={handleCrossLectureClick}
                />
              </div>
            )}
          </div>
        ) : !transcriptAvailable ? (
          <div style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            flexWrap: 'wrap',
            gap: '10px',
            padding: '16px',
            borderRadius: '8px',
            background: 'rgba(234, 179, 8, 0.1)',
            border: '1px solid rgba(234, 179, 8, 0.3)',
            color: 'var(--text-primary)'
          }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
              <AlertCircle size={20} color="#eab308" />
              <span style={{ fontSize: '0.86rem' }}>
                This video was imported without a transcript. AI summaries cannot be generated for this lecture.
              </span>
            </div>
            <button
              type="button"
              onClick={handleOpenEditor}
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '6px',
                padding: '6px 12px',
                borderRadius: '6px',
                background: 'var(--theme-primary)',
                color: '#fff',
                border: 'none',
                fontSize: '0.78rem',
                fontWeight: 600,
                cursor: 'pointer'
              }}
            >
              <Pencil size={13} /> Paste External Summary
            </button>
          </div>
        ) : loading ? (
          <div style={{
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            padding: '60px 20px',
            color: 'var(--text-secondary)'
          }}>
            <RefreshCw className="loading-pulse" size={24} color="var(--theme-primary)" />
            <p style={{ marginTop: '12px', fontSize: '0.88rem' }}>Loading lecture summaries...</p>
          </div>
        ) : generating ? (
          <div style={{
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            padding: '60px 20px',
            color: 'var(--text-secondary)'
          }}>
            <Sparkles className="loading-pulse" size={26} color="var(--theme-primary)" />
            <h4 style={{ margin: '14px 0 4px', color: 'var(--text-primary)', fontSize: '0.98rem' }}>
              Synthesizing Full Summary...
            </h4>
            <p style={{ margin: 0, fontSize: '0.82rem' }}>
              Extracting core topics, timestamp references, and academic prose from transcript cues.
            </p>
          </div>
        ) : !currentSummary ? (
          (Array.isArray(activeData?.summarySections) && activeData.summarySections.length > 0) ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
              <div style={{
                padding: '14px 18px',
                borderRadius: '8px',
                background: 'rgba(0, 117, 237, 0.08)',
                border: '1px solid rgba(0, 117, 237, 0.25)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                flexWrap: 'wrap',
                gap: '12px'
              }}>
                <div>
                  <h4 style={{ margin: '0 0 4px', fontSize: '0.92rem', fontWeight: 700, color: 'var(--text-primary)' }}>
                    Executive Lecture Overview
                  </h4>
                  <p style={{ margin: 0, fontSize: '0.78rem', color: 'var(--text-secondary)' }}>
                    Structured chapter breakdown generated during video ingestion. You can also generate an exhaustive academic study guide and assignment prose.
                  </p>
                </div>
                <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
                  <button
                    type="button"
                    onClick={handleOpenEditor}
                    style={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: '6px',
                      padding: '6px 12px',
                      borderRadius: '6px',
                      background: 'var(--card-bg)',
                      color: 'var(--text-primary)',
                      border: '1px solid var(--border-color)',
                      fontSize: '0.78rem',
                      fontWeight: 600,
                      cursor: 'pointer'
                    }}
                  >
                    <Pencil size={13} />
                    <span>Paste External Summary</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => generateSummary('comprehensive', true)}
                    disabled={generating}
                    style={{
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: '6px',
                      padding: '6px 14px',
                      borderRadius: '6px',
                      background: 'var(--theme-primary)',
                      color: '#ffffff',
                      border: 'none',
                      fontSize: '0.78rem',
                      fontWeight: 700,
                      cursor: generating ? 'not-allowed' : 'pointer'
                    }}
                  >
                    <Sparkles size={14} />
                    <span>Generate Full Study Notes</span>
                  </button>
                </div>
              </div>

              <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
                {activeData.summarySections.map((sec, idx) => (
                  <div
                    key={idx}
                    style={{
                      background: 'var(--card-bg)',
                      border: '1px solid var(--border-color)',
                      borderRadius: '8px',
                      padding: '16px 20px'
                    }}
                  >
                    <h5 style={{ margin: '0 0 10px', fontSize: '0.9rem', color: 'var(--text-primary)', fontWeight: 700 }}>
                      <MathRenderer text={sec.title} />
                    </h5>
                    <ul style={{ margin: 0, paddingLeft: '20px', color: 'var(--text-secondary)', fontSize: '0.84rem', lineHeight: '1.6' }}>
                      {(sec.points || []).map((pt, pIdx) => {
                        const timeMatch = pt.match(/^\[(\d{1,2}:\d{2}(?::\d{2})?)\]\s*(.*)/);
                        if (timeMatch) {
                          const [, timeStr, body] = timeMatch;
                          return (
                            <li key={pIdx} style={{ marginBottom: '6px' }}>
                              <button
                                type="button"
                                onClick={() => handleCueClick && handleCueClick(timeStr)}
                                style={{
                                  background: 'none',
                                  border: 'none',
                                  color: 'var(--theme-primary)',
                                  fontWeight: 600,
                                  cursor: 'pointer',
                                  padding: 0,
                                  marginRight: '6px',
                                  textDecoration: 'underline'
                                }}
                              >
                                [{timeStr}]
                              </button>
                              <span><MathRenderer text={body} /></span>
                            </li>
                          );
                        }
                        return <li key={pIdx} style={{ marginBottom: '6px' }}><MathRenderer text={pt} /></li>;
                      })}
                    </ul>
                  </div>
                ))}
              </div>
            </div>
          ) : (
            <div style={{
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              justifyContent: 'center',
              padding: '60px 20px',
              textAlign: 'center',
              color: 'var(--text-secondary)'
            }}>
              <div style={{
                width: '44px',
                height: '44px',
                borderRadius: '50%',
                background: 'var(--highlight-bg)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                marginBottom: '14px'
              }}>
                <FileText size={22} color="var(--theme-primary)" />
              </div>
              <h4 style={{ margin: '0 0 8px', color: 'var(--text-primary)', fontSize: '1rem', fontWeight: 700 }}>
                No Summary Generated Yet
              </h4>
              <p style={{ margin: '0 0 18px', maxWidth: '420px', fontSize: '0.84rem', lineHeight: '1.5' }}>
                Click below to generate a comprehensive academic summary and submission-ready prose from this lecture, or paste a summary from an external AI.
              </p>
              <div style={{ display: 'flex', gap: '10px', flexWrap: 'wrap', justifyContent: 'center' }}>
                <button
                  type="button"
                  onClick={() => generateSummary('comprehensive', true)}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '8px',
                    padding: '9px 18px',
                    borderRadius: '8px',
                    background: 'var(--theme-primary)',
                    color: '#ffffff',
                    border: 'none',
                    fontWeight: 600,
                    fontSize: '0.86rem',
                    cursor: 'pointer',
                    boxShadow: '0 2px 8px rgba(0, 117, 237, 0.25)'
                  }}
                >
                  <Sparkles size={16} />
                  <span>Generate Full Summary</span>
                </button>
                <button
                  type="button"
                  onClick={handleOpenEditor}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '8px',
                    padding: '9px 16px',
                    borderRadius: '8px',
                    background: 'var(--card-bg)',
                    color: 'var(--text-primary)',
                    border: '1px solid var(--border-color)',
                    fontWeight: 600,
                    fontSize: '0.86rem',
                    cursor: 'pointer'
                  }}
                >
                  <Pencil size={15} />
                  <span>Paste External Summary</span>
                </button>
              </div>
            </div>
          )
        ) : (
          <div style={{
            maxWidth: isExpanded ? '920px' : '100%',
            margin: isExpanded ? '0 auto' : '0',
            width: '100%'
          }}>
            {viewMode === 'study' ? (
              <div
                className={`summary-markdown-container ${isExpanded ? 'expanded-reader' : ''}`}
                style={{
                  background: 'var(--card-bg)',
                  border: '1px solid var(--border-color)',
                  borderRadius: '10px',
                  color: 'var(--text-primary)',
                  lineHeight: '1.75',
                  boxShadow: isExpanded ? '0 4px 20px rgba(0, 0, 0, 0.12)' : '0 1px 3px rgba(0, 0, 0, 0.05)',
                  transition: 'all 0.25s ease'
                }}
              >
                <MarkdownWithTimestamps
                  content={currentSummary.markdownText}
                  citations={currentSummary.citations}
                  onCueClick={handleCueClick}
                  onCrossLectureClick={handleCrossLectureClick}
                />
              </div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
                {/* Compact 100-Word Key Concepts Summary Card */}
                <div
                  data-testid="short-submission-card"
                  style={{
                    background: 'var(--card-bg)',
                    border: '1px solid var(--border-color)',
                    borderLeft: '3px solid var(--theme-primary)',
                    borderRadius: '10px',
                    padding: '16px 20px',
                    color: 'var(--text-primary)',
                    boxShadow: isExpanded ? '0 4px 16px rgba(0, 0, 0, 0.1)' : '0 1px 3px rgba(0, 0, 0, 0.05)'
                  }}
                >
                  <div style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    flexWrap: 'wrap',
                    gap: '8px',
                    marginBottom: currentShortSubmission || generatingShortSubmission ? '10px' : '8px'
                  }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                      <span style={{
                        fontSize: '0.8rem',
                        fontWeight: 700,
                        color: 'var(--text-primary)',
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: '6px'
                      }}>
                        <Sparkles size={13} color="var(--theme-primary)" />
                        100-Word Key Concepts Summary
                      </span>
                      {Boolean(currentShortSubmission) && (
                        <span
                          data-testid="short-submission-word-count"
                          style={{
                            fontSize: '0.72rem',
                            color: 'var(--text-secondary)',
                            fontWeight: 600,
                            padding: '2px 8px',
                            borderRadius: '12px',
                            background: 'var(--panel-bg)',
                            border: '1px solid var(--border-color)'
                          }}
                        >
                          • {shortWordCount} words
                        </span>
                      )}
                    </div>

                    {Boolean(currentShortSubmission) && (
                      <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                        {typeof generateShortSubmission === 'function' && (
                          <button
                            type="button"
                            onClick={() => generateShortSubmission(true)}
                            disabled={generatingShortSubmission}
                            aria-label="Regenerate 100-Word Summary"
                            title="Regenerate 100-Word Summary"
                            style={{
                              display: 'inline-flex',
                              alignItems: 'center',
                              justifyContent: 'center',
                              padding: '4px 7px',
                              borderRadius: '6px',
                              fontSize: '0.72rem',
                              cursor: generatingShortSubmission ? 'not-allowed' : 'pointer',
                              border: '1px solid var(--border-color)',
                              background: 'var(--panel-bg)',
                              color: 'var(--text-secondary)',
                              opacity: generatingShortSubmission ? 0.6 : 1
                            }}
                          >
                            <RefreshCw size={12} className={generatingShortSubmission ? 'loading-pulse' : ''} />
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => copyText(currentShortSubmission, 'submission_100')}
                          aria-label="Copy 100-Word Summary"
                          style={{
                            display: 'inline-flex',
                            alignItems: 'center',
                            gap: '5px',
                            padding: '4px 10px',
                            borderRadius: '6px',
                            fontSize: '0.73rem',
                            fontWeight: 600,
                            cursor: 'pointer',
                            border: '1px solid var(--border-color)',
                            background: copiedField === 'submission_100' ? 'rgba(16, 185, 129, 0.15)' : 'var(--panel-bg)',
                            color: copiedField === 'submission_100' ? '#10b981' : 'var(--text-primary)',
                            transition: 'all 0.15s ease'
                          }}
                        >
                          {copiedField === 'submission_100' ? <Check size={12} color="#10b981" /> : <Copy size={12} />}
                          <span>{copiedField === 'submission_100' ? 'Copied!' : 'Copy 100-Word'}</span>
                        </button>
                      </div>
                    )}
                  </div>

                  {generatingShortSubmission ? (
                    <div style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: '8px',
                      fontSize: '0.82rem',
                      color: 'var(--text-secondary)',
                      padding: '6px 0'
                    }}>
                      <RefreshCw size={14} className="loading-pulse" color="var(--theme-primary)" />
                      <span>Distilling key concepts into a ~100-word summary...</span>
                    </div>
                  ) : currentShortSubmission ? (
                    <div style={{ lineHeight: '1.75', fontSize: '0.9rem' }}>
                      <MarkdownWithTimestamps
                        content={currentShortSubmission}
                        citations={currentSummary?.citations || []}
                        onCueClick={handleCueClick}
                        onCrossLectureClick={handleCrossLectureClick}
                      />
                    </div>
                  ) : (
                    <div style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      flexWrap: 'wrap',
                      gap: '10px'
                    }}>
                      <span style={{ fontSize: '0.8rem', color: 'var(--text-secondary)' }}>
                        Capture the lecture&apos;s key technical concepts in a concise ~100-word plain-text paragraph.
                      </span>
                      {typeof generateShortSubmission === 'function' && (
                        <button
                          type="button"
                          onClick={() => generateShortSubmission(false)}
                          aria-label="Generate 100-Word Summary"
                          style={{
                            display: 'inline-flex',
                            alignItems: 'center',
                            gap: '6px',
                            padding: '5px 12px',
                            borderRadius: '6px',
                            background: 'var(--theme-primary)',
                            color: '#ffffff',
                            border: 'none',
                            fontSize: '0.75rem',
                            fontWeight: 600,
                            cursor: 'pointer'
                          }}
                        >
                          <Sparkles size={13} />
                          <span>Generate 100-Word Summary</span>
                        </button>
                      )}
                    </div>
                  )}
                </div>

                {/* Full Submission Prose Container */}
                <div
                  className={`summary-submission-container ${isExpanded ? 'expanded-reader' : ''}`}
                  style={{
                    background: 'var(--card-bg)',
                    border: '1px solid var(--border-color)',
                    borderRadius: '10px',
                    lineHeight: '1.8',
                    color: 'var(--text-primary)',
                    boxShadow: isExpanded ? '0 4px 20px rgba(0, 0, 0, 0.12)' : '0 1px 3px rgba(0, 0, 0, 0.05)',
                    transition: 'all 0.25s ease'
                  }}
                >
                  {currentSubmissionText ? (
                    <MarkdownWithTimestamps
                      content={currentSubmissionText}
                      citations={currentSummary?.citations || []}
                      onCueClick={handleCueClick}
                      onCrossLectureClick={handleCrossLectureClick}
                    />
                  ) : (
                    <p style={{ margin: 0, color: 'var(--text-secondary)' }}>No submission prose available.</p>
                  )}
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

