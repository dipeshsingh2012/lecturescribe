import React from 'react';
import { Box, Button, Checkbox, Chip, Paper, Typography } from '@mui/material';
import { AlertCircle, AlertTriangle, CheckCircle2, ExternalLink, Info, Sparkles } from 'lucide-react';

const VERDICT_META = {
  ready: { label: 'Ready to Submit', color: '#6ee7b7', bg: 'rgba(16, 185, 129, 0.22)' },
  minor_fixes: { label: 'Needs Minor Fixes', color: '#fcd34d', bg: 'rgba(245, 158, 11, 0.22)' },
  major_issues: { label: 'Major Issues Found', color: '#fca5a5', bg: 'rgba(239, 68, 68, 0.22)' },
};

const SEVERITY_META = {
  critical: { label: 'Critical', color: '#fca5a5', bg: 'rgba(239, 68, 68, 0.22)', Icon: AlertCircle },
  warning: { label: 'Warning', color: '#fcd34d', bg: 'rgba(245, 158, 11, 0.22)', Icon: AlertTriangle },
  suggestion: { label: 'Suggestion', color: '#93c5fd', bg: 'rgba(59, 130, 246, 0.22)', Icon: Info },
};

const CHECKLIST_STATUS = {
  met: { label: 'Met', color: '#6ee7b7', bg: 'rgba(16, 185, 129, 0.22)' },
  partial: { label: 'Partial', color: '#fcd34d', bg: 'rgba(245, 158, 11, 0.22)' },
  missing: { label: 'Missing', color: '#fca5a5', bg: 'rgba(239, 68, 68, 0.22)' },
};

export default function SecondOpinionReportView({
  report,
  liveCellIdSet = null,
  selectedIssueIds = null,
  onToggleIssue = null,
  onJumpToCell,
  onFixIssues,
}) {
  if (!report) return null;
  const verdict = VERDICT_META[report.verdict] || VERDICT_META.minor_fixes;
  const checklist = Array.isArray(report.rubric_checklist) ? report.rubric_checklist : [];
  const issues = Array.isArray(report.issues) ? report.issues : [];
  const strengths = Array.isArray(report.strengths) ? report.strengths : [];
  const freshRun = report.fresh_run || {};
  const isCellLive = (cid) => !liveCellIdSet || liveCellIdSet.size === 0 || liveCellIdSet.has(String(cid || '').trim());

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
      <Paper elevation={0} sx={{ p: 2, bgcolor: '#282a2c', border: '1px solid #3c4043', borderRadius: 2 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 1, mb: 1 }}>
          <Box sx={{ display: 'flex', alignItems: 'baseline', gap: 1.25 }}>
            <Typography variant="h4" data-testid="second-opinion-score" sx={{ fontWeight: 800, color: verdict.color }}>
              {report.overall_score ?? 0}/100
            </Typography>
            <Chip size="small" label={verdict.label} sx={{ bgcolor: verdict.bg, color: verdict.color, fontWeight: 700 }} />
          </Box>
          <Box sx={{ display: 'flex', gap: 0.75, flexWrap: 'wrap' }}>
            <Chip
              size="small"
              data-testid="second-opinion-reviewer-badge"
              label={`Reviewed by ${report.reviewer_model}${report.independent_family ? ' (Independent)' : ''}`}
              sx={{ bgcolor: '#334155', color: '#bfdbfe', border: '1px solid #475569', fontWeight: 600 }}
            />
            {freshRun.performed && (
              <Chip
                size="small"
                label={`Fresh Run: ${freshRun.passed_cells}/${freshRun.total_code_cells} passed`}
                sx={{
                  bgcolor: freshRun.failed_cells ? 'rgba(239, 68, 68, 0.22)' : 'rgba(16, 185, 129, 0.22)',
                  color: freshRun.failed_cells ? '#fca5a5' : '#6ee7b7',
                  fontWeight: 600,
                }}
              />
            )}
          </Box>
        </Box>
        <Typography variant="body2" sx={{ color: '#f1f5f9', lineHeight: 1.6 }}>
          {report.summary}
        </Typography>
      </Paper>

      {checklist.length > 0 && (
        <Box>
          <Typography variant="subtitle2" sx={{ fontWeight: 700, mb: 1, color: '#e8eaed' }}>
            Rubric &amp; Brief Checklist ({checklist.filter((c) => c.status === 'met').length}/{checklist.length} met)
          </Typography>
          <Box sx={{ display: 'flex', flexDirection: 'column', gap: 0.75 }}>
            {checklist.map((item, idx) => {
              const st = CHECKLIST_STATUS[item.status] || CHECKLIST_STATUS.partial;
              return (
                <Paper
                  key={`chk-${idx}`}
                  elevation={0}
                  sx={{ p: 1.25, bgcolor: '#282a2c', border: '1px solid #3c4043', borderRadius: 1.5, display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 1 }}
                >
                  <Box sx={{ flex: 1 }}>
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
                      <Chip size="small" label={st.label} sx={{ height: 20, fontSize: '0.7rem', bgcolor: st.bg, color: st.color, fontWeight: 700 }} />
                      <Typography variant="body2" sx={{ fontWeight: 600, color: '#e8eaed' }}>
                        {item.requirement}
                      </Typography>
                    </Box>
                    {item.note && (
                      <Typography variant="caption" sx={{ color: '#cbd5e1', display: 'block', mt: 0.4 }}>
                        {item.note}
                      </Typography>
                    )}
                  </Box>
                  {item.cell_id && (
                    isCellLive(item.cell_id) ? (
                      <Button
                        size="small"
                        variant="text"
                        endIcon={<ExternalLink size={12} />}
                        onClick={() => onJumpToCell?.(item.cell_id)}
                        sx={{ textTransform: 'none', color: '#93c5fd', fontSize: '0.74rem', minWidth: 'fit-content', '&:hover': { bgcolor: 'rgba(147, 197, 253, 0.12)' } }}
                      >
                        {item.cell_id}
                      </Button>
                    ) : (
                      <Chip
                        size="small"
                        data-testid="cell-removed-chip"
                        label={`${item.cell_id} (removed)`}
                        sx={{ height: 22, fontSize: '0.7rem', bgcolor: '#334155', color: '#e2e8f0', border: '1px solid #475569' }}
                      />
                    )
                  )}
                </Paper>
              );
            })}
          </Box>
        </Box>
      )}

      <Box>
        <Typography variant="subtitle2" sx={{ fontWeight: 700, mb: 1, color: '#e8eaed' }}>
          Findings ({issues.length})
        </Typography>
        {issues.length === 0 ? (
          <Paper elevation={0} sx={{ p: 2, bgcolor: 'rgba(16, 185, 129, 0.1)', border: '1px solid rgba(16, 185, 129, 0.3)', borderRadius: 1.5, display: 'flex', alignItems: 'center', gap: 1 }}>
            <CheckCircle2 size={16} color="#34d399" />
            <Typography variant="body2" sx={{ color: '#d1fae5' }}>
              No issues flagged by the independent reviewer.
            </Typography>
          </Paper>
        ) : (
          <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
            {issues.map((iss) => {
              const sev = SEVERITY_META[iss.severity] || SEVERITY_META.warning;
              const SevIcon = sev.Icon;
              return (
                <Paper key={iss.id} elevation={0} sx={{ p: 1.5, bgcolor: '#282a2c', border: '1px solid #3c4043', borderRadius: 1.5 }}>
                  <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 1, mb: 0.5 }}>
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, flexWrap: 'wrap' }}>
                      {selectedIssueIds && typeof onToggleIssue === 'function' && (
                        <Checkbox
                          size="small"
                          checked={selectedIssueIds.has(iss.id)}
                          onChange={() => onToggleIssue(iss.id)}
                          slotProps={{ input: { 'aria-label': `Select issue ${iss.title}` } }}
                          sx={{ p: 0.25, color: '#9aa0a6', '&.Mui-checked': { color: '#8ab4f8' } }}
                        />
                      )}
                      <SevIcon size={15} color={sev.color} />
                      <Chip size="small" label={sev.label} sx={{ height: 20, fontSize: '0.68rem', bgcolor: sev.bg, color: sev.color, fontWeight: 700 }} />
                      <Chip size="small" label={String(iss.category || '').replace('_', ' ')} sx={{ height: 20, fontSize: '0.7rem', bgcolor: '#334155', color: '#e2e8f0' }} />
                      <Typography variant="body2" sx={{ fontWeight: 700, color: '#f8fafc' }}>{iss.title}</Typography>
                    </Box>
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                      {iss.cell_id && (
                        isCellLive(iss.cell_id) ? (
                          <Button
                            size="small"
                            variant="text"
                            endIcon={<ExternalLink size={12} />}
                            onClick={() => onJumpToCell?.(iss.cell_id)}
                            sx={{ textTransform: 'none', color: '#93c5fd', fontSize: '0.74rem', '&:hover': { bgcolor: 'rgba(147, 197, 253, 0.12)' } }}
                          >
                            Jump to {iss.cell_id}
                          </Button>
                        ) : (
                          <Chip
                            size="small"
                            data-testid="cell-removed-chip"
                            label="Cell removed"
                            sx={{ height: 22, fontSize: '0.7rem', bgcolor: '#334155', color: '#e2e8f0', border: '1px solid #475569' }}
                          />
                        )
                      )}
                      <Button
                        size="small"
                        variant="outlined"
                        startIcon={<Sparkles size={12} />}
                        onClick={() => onFixIssues?.([iss])}
                        sx={{ textTransform: 'none', fontSize: '0.74rem', fontWeight: 600, color: '#bfdbfe', borderColor: '#64748b', '&:hover': { bgcolor: 'rgba(147, 197, 253, 0.14)', borderColor: '#93c5fd' } }}
                      >
                        Fix in Co-Pilot
                      </Button>
                    </Box>
                  </Box>
                  {iss.evidence && (
                    <Typography variant="caption" sx={{ color: '#e2e8f0', display: 'block', mt: 0.5, fontSize: '0.76rem' }}>
                      <strong style={{ color: '#f8fafc' }}>Evidence:</strong> {iss.evidence}
                    </Typography>
                  )}
                  {iss.suggested_fix && (
                    <Typography variant="caption" sx={{ color: '#86efac', display: 'block', mt: 0.4, fontSize: '0.76rem' }}>
                      <strong style={{ color: '#bbf7d0' }}>Suggested Fix:</strong> {iss.suggested_fix}
                    </Typography>
                  )}
                </Paper>
              );
            })}
          </Box>
        )}
      </Box>

      {strengths.length > 0 && (
        <Paper elevation={0} sx={{ p: 1.5, bgcolor: '#282a2c', border: '1px solid #3c4043', borderRadius: 1.5 }}>
          <Typography variant="caption" sx={{ fontWeight: 700, color: '#86efac', display: 'block', mb: 0.5 }}>
            Verified Strengths
          </Typography>
          {strengths.map((s, idx) => (
            <Typography key={`str-${idx}`} variant="caption" sx={{ color: '#e2e8f0', display: 'block', fontSize: '0.76rem' }}>
              • {s}
            </Typography>
          ))}
        </Paper>
      )}
    </Box>
  );
}
