import React from 'react';
import {
  Box,
  Typography,
  Accordion,
  AccordionSummary,
  AccordionDetails,
  CircularProgress,
  Alert
} from '@mui/material';
import { ChevronDown, CheckCircle2, AlertCircle, Sparkles } from 'lucide-react';

export default function QuizSolverTraceAccordion({
  solverSteps = [],
  isTraceExpanded = true,
  setIsTraceExpanded,
  solverError = null,
  clearSolverError,
  solvingQuiz = false,
  themeStyles = {}
}) {
  if (!solverSteps.length && !solverError) return null;

  const {
    cardBg = '#1e293b',
    cardBorder = 'rgba(255, 255, 255, 0.1)',
    textPrimary = '#f8fafc',
    textSecondary = '#94a3b8'
  } = themeStyles;

  return (
    <Box sx={{ mb: 2.5 }}>
      {solverError && (
        <Alert
          severity="error"
          onClose={typeof clearSolverError === 'function' ? clearSolverError : undefined}
          sx={{ mb: solverSteps.length ? 1.5 : 0, borderRadius: 2 }}
        >
          {solverError}
        </Alert>
      )}

      {solverSteps.length > 0 && (
        <Accordion
          expanded={Boolean(isTraceExpanded)}
          onChange={(_, expanded) => setIsTraceExpanded && setIsTraceExpanded(expanded)}
          slotProps={{ transition: { unmountOnExit: false } }}
          elevation={0}
          sx={{
            borderRadius: '10px !important',
            bgcolor: cardBg,
            border: `1px solid ${cardBorder}`,
            '&:before': { display: 'none' }
          }}
        >
          <AccordionSummary
            expandIcon={<ChevronDown size={16} color={textSecondary} />}
            sx={{ minHeight: 42, px: 2 }}
          >
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              {solvingQuiz ? (
                <CircularProgress size={14} sx={{ color: '#c084fc' }} />
              ) : (
                <Sparkles size={14} color="#c084fc" />
              )}
              <Typography variant="caption" sx={{ fontWeight: 700, color: textPrimary }}>
                Live AI Solver Trace ({solverSteps.length})
              </Typography>
            </Box>
          </AccordionSummary>
          <AccordionDetails sx={{ pt: 0, px: 2, pb: 1.75 }}>
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 0.9 }}>
              {solverSteps.map((step) => (
                <Box
                  key={step.id}
                  sx={{ display: 'flex', alignItems: 'flex-start', gap: 1 }}
                >
                  <Box sx={{ mt: '2px', flexShrink: 0 }}>
                    {step.status === 'running' ? (
                      <CircularProgress size={13} sx={{ color: '#c084fc' }} />
                    ) : step.status === 'error' ? (
                      <AlertCircle size={14} color="#ef4444" />
                    ) : (
                      <CheckCircle2 size={14} color="#22c55e" />
                    )}
                  </Box>
                  <Box sx={{ minWidth: 0 }}>
                    <Typography variant="caption" sx={{ fontWeight: 600, color: textPrimary, display: 'block' }}>
                      {step.label}
                    </Typography>
                    {step.detail && (
                      <Typography variant="caption" sx={{ color: textSecondary, fontSize: '0.7rem' }}>
                        {step.detail}
                      </Typography>
                    )}
                  </Box>
                </Box>
              ))}
            </Box>
          </AccordionDetails>
        </Accordion>
      )}
    </Box>
  );
}
