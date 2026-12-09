import React from 'react';
import {
  Accordion,
  AccordionSummary,
  AccordionDetails,
  Box,
  Typography,
  Chip,
  Divider,
  CircularProgress
} from '@mui/material';
import { BookOpen, ChevronDown } from 'lucide-react';
import MarkdownWithTimestamps from './MarkdownWithTimestamps';
import AIResponseMetaBadge from './AIResponseMetaBadge';

/**
 * Shared expandable Detailed Explanation accordion used across LectureQuiz and CourseQuiz.
 */
export default function DetailedExplanationAccordion({
  expanded = false,
  onToggle,
  title = 'Detailed Explanation',
  loading = false,
  explanationText = '',
  responseTimeMs = null,
  model = null,
  generatedAt = null,
  cached = false,
  requestId = null,
  loadingMessage = 'Generating detailed explanation...',
  emptyMessage = 'Click to generate a comprehensive explanation.',
  onTimestampClick,
  onCueClick,
  mt = 2,
  primaryColor,
  textPrimary,
  textSecondary,
  cardBorder
}) {
  return (
    <Accordion
      expanded={Boolean(expanded)}
      onChange={onToggle}
      sx={{
        mt,
        bgcolor: 'rgba(99, 102, 241, 0.05)',
        border: `1px solid ${cardBorder}`,
        borderRadius: 1.5,
        '&:before': { display: 'none' },
        boxShadow: 'none'
      }}
    >
      <AccordionSummary
        expandIcon={<ChevronDown size={18} />}
        sx={{
          minHeight: 48,
          '& .MuiAccordionSummary-content': {
            margin: '12px 0',
            alignItems: 'center'
          }
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, flex: 1 }}>
          <BookOpen size={18} color={primaryColor} />
          <Typography
            variant="subtitle2"
            sx={{
              fontWeight: 700,
              color: textPrimary,
              fontSize: '0.9rem'
            }}
          >
            {title}
          </Typography>
          {loading && (
            <CircularProgress size={14} sx={{ color: primaryColor }} />
          )}
          {explanationText && !loading && (
            <>
              <Chip
                label="Ready"
                size="small"
                sx={{
                  height: 20,
                  fontSize: '0.65rem',
                  fontWeight: 700,
                  bgcolor: 'rgba(16, 185, 129, 0.15)',
                  color: '#10b981'
                }}
              />
              <AIResponseMetaBadge
                model={model}
                generatedAt={generatedAt}
                responseTimeMs={responseTimeMs}
                cached={cached}
                requestId={requestId}
              />
            </>
          )}
        </Box>
      </AccordionSummary>
      <AccordionDetails sx={{ pt: 0 }}>
        <Divider sx={{ mb: 2, borderColor: cardBorder }} />
        {loading ? (
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, py: 2 }}>
            <CircularProgress size={20} sx={{ color: primaryColor }} />
            <Typography variant="body2" sx={{ color: textSecondary }}>
              {loadingMessage}
            </Typography>
          </Box>
        ) : explanationText ? (
          <Box sx={{ color: textPrimary, fontSize: '0.9rem', lineHeight: 1.7 }}>
            <MarkdownWithTimestamps
              content={explanationText}
              text={explanationText}
              onTimestampClick={onTimestampClick}
              onCueClick={onCueClick}
            />
          </Box>
        ) : (
          <Typography variant="body2" sx={{ color: textSecondary, fontStyle: 'italic' }}>
            {emptyMessage}
          </Typography>
        )}
      </AccordionDetails>
    </Accordion>
  );
}
