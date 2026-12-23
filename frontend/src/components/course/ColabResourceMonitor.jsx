import React, { useState } from 'react';
import {
  Box,
  Button,
  Chip,
  CircularProgress,
  Divider,
  IconButton,
  LinearProgress,
  Popover,
  Tooltip,
  Typography
} from '@mui/material';
import {
  CheckCircle2,
  Cpu,
  HardDrive,
  MemoryStick,
  RefreshCw,
  RotateCcw,
  Square,
  Zap
} from 'lucide-react';

function barColor(percent) {
  const p = Number(percent) || 0;
  if (p >= 90) return '#f28b82';
  if (p >= 75) return '#fbbf24';
  return '#81c995';
}

function formatStorage(usedMb, usedGb) {
  const mb = Number(usedMb);
  if (Number.isFinite(mb) && mb < 1024) {
    return `${mb.toFixed(mb < 10 ? 1 : 0)} MB`;
  }
  return `${Number(usedGb || 0).toFixed(2)} GB`;
}

function MiniMeter({ label, percent }) {
  const clamped = Math.max(4, Math.min(100, Number(percent) || 0));
  return (
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.4 }}>
      <Typography variant="caption" sx={{ fontSize: '0.62rem', color: '#9aa0a6', fontWeight: 600 }}>
        {label}
      </Typography>
      <Box
        sx={{
          width: 4,
          height: 14,
          borderRadius: 1,
          bgcolor: '#3c4043',
          overflow: 'hidden',
          display: 'flex',
          alignItems: 'flex-end'
        }}
      >
        <Box sx={{ width: '100%', height: `${clamped}%`, bgcolor: barColor(clamped), transition: 'height 0.25s ease' }} />
      </Box>
    </Box>
  );
}

function ResourceRow({ icon, label, valueText, percent, subtext = null }) {
  const clamped = Math.max(0, Math.min(100, Number(percent) || 0));
  const color = barColor(clamped);
  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 0.45 }}>
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.65, color: '#e8eaed' }}>
          {icon}
          <Typography variant="caption" sx={{ fontWeight: 700, fontSize: '0.73rem', color: '#e8eaed' }}>
            {label}
          </Typography>
        </Box>
        <Typography variant="caption" sx={{ fontSize: '0.71rem', color: '#cbd5e1', fontFamily: 'monospace' }}>
          {valueText}
        </Typography>
      </Box>
      <LinearProgress
        variant="determinate"
        value={clamped}
        sx={{
          height: 5,
          borderRadius: 3,
          bgcolor: '#3c4043',
          '& .MuiLinearProgress-bar': { bgcolor: color, borderRadius: 3 }
        }}
      />
      {subtext && (
        <Typography variant="caption" sx={{ fontSize: '0.66rem', color: '#9aa0a6' }}>
          {subtext}
        </Typography>
      )}
    </Box>
  );
}

export default function ColabResourceMonitor({
  kernel = null,
  resources = null,
  runAllState = { active: false, currentStep: 0, totalSteps: 0 },
  loading = false,
  onRefresh = null,
  onRestartKernel = null,
  onInterruptKernel = null
}) {
  const [anchorEl, setAnchorEl] = useState(null);
  const open = Boolean(anchorEl);

  const gpu = resources?.gpu || null;
  const ram = resources?.ram || null;
  const cpu = resources?.cpu || null;
  const disk = resources?.disk || null;
  const hasGpu = Boolean(gpu?.available);
  const cudaReady = Boolean(gpu?.cuda_ready);

  const shortRuntimeLabel = runAllState?.active
    ? `Python 3 • Running ${runAllState.currentStep}/${runAllState.totalSteps}`
    : (resources?.accelerator_label ? `Python 3 • ${resources.accelerator_label}` : 'Python 3 • Connected');

  const handleOpen = (e) => {
    setAnchorEl(e.currentTarget);
    if (typeof onRefresh === 'function') onRefresh();
  };

  return (
    <>
      <Tooltip title="View live CPU, RAM, GPU, and Disk usage">
        <Box
          component="button"
          type="button"
          data-testid="colab-resource-monitor-btn"
          aria-label="Inspect runtime resources"
          aria-expanded={open}
          onClick={handleOpen}
          sx={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: 1,
            px: 1.15,
            py: 0.35,
            borderRadius: '14px',
            bgcolor: runAllState?.active ? 'rgba(245,158,11,0.16)' : '#282a2c',
            border: `1px solid ${open ? '#8ab4f8' : '#3c4043'}`,
            color: '#e8eaed',
            cursor: 'pointer',
            '&:hover': { bgcolor: '#303134', borderColor: '#5f6368' }
          }}
        >
          {runAllState?.active ? (
            <CircularProgress size={12} sx={{ color: '#fbbf24' }} />
          ) : (
            <CheckCircle2 size={13} color={cudaReady ? '#81c995' : '#8ab4f8'} />
          )}
          <Typography variant="caption" sx={{ fontWeight: 600, fontSize: '0.72rem', color: '#e8eaed', whiteSpace: 'nowrap' }}>
            {shortRuntimeLabel}
          </Typography>
          {resources && (
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.85, pl: 0.5, borderLeft: '1px solid #3c4043' }}>
              <MiniMeter label="RAM" percent={ram?.percent} />
              {hasGpu && <MiniMeter label="GPU" percent={gpu?.vram_percent} />}
              <MiniMeter label="Disk" percent={disk?.percent} />
            </Box>
          )}
        </Box>
      </Tooltip>

      <Popover
        open={open}
        anchorEl={anchorEl}
        onClose={() => setAnchorEl(null)}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
        transformOrigin={{ vertical: 'top', horizontal: 'right' }}
        slotProps={{
          paper: {
            sx: {
              mt: 0.75,
              width: 310,
              p: 1.75,
              borderRadius: '12px',
              bgcolor: '#202124',
              color: '#e8eaed',
              border: '1px solid #3c4043',
              boxShadow: '0 10px 28px rgba(0,0,0,0.5)'
            }
          }
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1 }}>
          <Box>
            <Typography variant="subtitle2" sx={{ fontWeight: 700, fontSize: '0.84rem', color: '#e8eaed' }}>
              {resources?.scope === 'notebook' ? 'Notebook Resources' : 'Runtime Resources'}
            </Typography>
            <Typography variant="caption" sx={{ color: '#9aa0a6', fontSize: '0.68rem' }}>
              Python {resources?.python_version || '3'}
              {gpu?.torch_version ? ` · PyTorch ${gpu.torch_version}` : ''}
              {kernel?.state ? ` · Kernel ${kernel.state}` : ''}
            </Typography>
          </Box>
          <IconButton
            size="small"
            aria-label="Refresh runtime resources"
            onClick={() => typeof onRefresh === 'function' && onRefresh()}
            disabled={loading}
            sx={{ color: '#9aa0a6', '&:hover': { color: '#e8eaed', bgcolor: '#303134' } }}
          >
            <RefreshCw size={13} />
          </IconButton>
        </Box>

        <Box sx={{ mb: 1.25 }}>
          <Chip
            size="small"
            icon={<Zap size={12} color={cudaReady ? '#81c995' : (hasGpu ? '#fbbf24' : '#9aa0a6')} />}
            label={resources?.accelerator_label || 'CPU'}
            sx={{
              height: 22,
              fontSize: '0.69rem',
              fontWeight: 700,
              bgcolor: cudaReady ? 'rgba(129,201,149,0.14)' : (hasGpu ? 'rgba(251,191,36,0.14)' : 'rgba(148,163,184,0.12)'),
              color: cudaReady ? '#81c995' : (hasGpu ? '#fbbf24' : '#cbd5e1')
            }}
          />
        </Box>

        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1.25 }}>
          <ResourceRow
            icon={<MemoryStick size={13} color="#8ab4f8" />}
            label={resources?.scope === 'notebook' ? 'Notebook RAM' : 'System RAM'}
            valueText={ram ? `${ram.used_gb} / ${ram.total_gb} GB` : '—'}
            percent={ram?.percent}
            subtext={ram?.host_used_gb != null ? `Machine total: ${ram.host_used_gb} / ${ram.total_gb} GB (${ram.host_percent}%)` : null}
          />
          {hasGpu && (
            <ResourceRow
              icon={<Zap size={13} color="#81c995" />}
              label={resources?.scope === 'notebook' ? 'Notebook GPU RAM' : 'GPU RAM'}
              valueText={`${(gpu.vram_used_mb / 1024).toFixed(2)} / ${(gpu.vram_total_mb / 1024).toFixed(1)} GB`}
              percent={gpu.vram_percent}
              subtext={`${gpu.name}${gpu.host_vram_used_mb != null ? ` · Card ${(gpu.host_vram_used_mb / 1024).toFixed(2)} GB` : ''} · Util ${gpu.util_percent}%${gpu.temperature_c != null ? ` · ${gpu.temperature_c}°C` : ''}`}
            />
          )}
          <ResourceRow
            icon={<Cpu size={13} color="#c084fc" />}
            label={resources?.scope === 'notebook' ? 'Notebook CPU' : 'CPU'}
            valueText={cpu ? `${cpu.percent}%` : '—'}
            percent={cpu?.percent}
            subtext={cpu ? `${cpu.host_percent != null ? `Machine: ${cpu.host_percent}% · ` : ''}${cpu.cores_logical} logical core(s)` : null}
          />
          <ResourceRow
            icon={<HardDrive size={13} color="#9aa0a6" />}
            label={resources?.scope === 'notebook' ? 'Workspace Disk' : 'Disk'}
            valueText={
              disk
                ? (resources?.scope === 'notebook'
                    ? `${formatStorage(disk.used_mb, disk.used_gb)} · ${disk.free_gb ?? disk.total_gb} GB free`
                    : `${disk.used_gb} / ${disk.total_gb} GB`)
                : '—'
            }
            percent={disk?.percent}
          />
        </Box>

        <Divider sx={{ borderColor: '#3c4043', my: 1.4 }} />

        <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 1 }}>
          {typeof onInterruptKernel === 'function' && (
            <Button
              size="small"
              variant="outlined"
              startIcon={<Square size={11} />}
              onClick={() => { setAnchorEl(null); onInterruptKernel(); }}
              sx={{ textTransform: 'none', fontSize: '0.72rem', fontWeight: 600, color: '#f28b82', borderColor: '#3c4043', flex: 1 }}
            >
              Interrupt
            </Button>
          )}
          {typeof onRestartKernel === 'function' && (
            <Button
              size="small"
              variant="outlined"
              startIcon={<RotateCcw size={12} />}
              onClick={() => { setAnchorEl(null); onRestartKernel(); }}
              sx={{ textTransform: 'none', fontSize: '0.72rem', fontWeight: 600, color: '#8ab4f8', borderColor: '#3c4043', flex: 1 }}
            >
              Restart runtime
            </Button>
          )}
        </Box>
      </Popover>
    </>
  );
}
