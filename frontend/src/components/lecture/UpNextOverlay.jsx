import React from 'react';
import { Box, Button, Typography } from '@mui/material';
import { Play, X } from 'lucide-react';

const RING_SIZE = 54;
const RING_STROKE = 3.5;
const RING_RADIUS = (RING_SIZE - RING_STROKE) / 2;
const RING_CIRCUMFERENCE = 2 * Math.PI * RING_RADIUS;

export default function UpNextOverlay({
  secondsRemaining,
  totalSeconds = 5,
  nextTitle,
  positionLabel,
  onPlayNow,
  onCancel,
  accentColor = '#0075ed'
}) {
  if (secondsRemaining === null || secondsRemaining === undefined) return null;

  const clampedRemaining = Math.max(0, Math.min(totalSeconds, secondsRemaining));
  const progressFraction = totalSeconds > 0 ? clampedRemaining / totalSeconds : 0;
  const strokeDashoffset = RING_CIRCUMFERENCE * (1 - progressFraction);

  return (
    <Box
      role="dialog"
      aria-label="Up Next Auto-Play"
      aria-live="polite"
      onClick={(e) => e.stopPropagation()}
      sx={{
        position: 'absolute',
        inset: 0,
        zIndex: 25,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        bgcolor: 'rgba(9, 11, 16, 0.78)',
        backdropFilter: 'blur(6px)',
        p: 2.5
      }}
    >
      <Box
        sx={{
          width: '100%',
          maxWidth: 420,
          borderRadius: '16px',
          bgcolor: 'rgba(20, 24, 34, 0.94)',
          border: '1px solid rgba(255, 255, 255, 0.14)',
          boxShadow: '0 20px 50px rgba(0, 0, 0, 0.55)',
          p: { xs: 2.25, sm: 3 },
          color: '#fff',
          textAlign: 'center',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          gap: 1.5
        }}
      >
        {/* Circular Countdown Ring */}
        <Box sx={{ position: 'relative', width: RING_SIZE, height: RING_SIZE, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <svg
            width={RING_SIZE}
            height={RING_SIZE}
            style={{ transform: 'rotate(-90deg)', position: 'absolute', inset: 0 }}
            aria-hidden="true"
          >
            <circle
              cx={RING_SIZE / 2}
              cy={RING_SIZE / 2}
              r={RING_RADIUS}
              fill="none"
              stroke="rgba(255, 255, 255, 0.16)"
              strokeWidth={RING_STROKE}
            />
            <circle
              cx={RING_SIZE / 2}
              cy={RING_SIZE / 2}
              r={RING_RADIUS}
              fill="none"
              stroke={accentColor}
              strokeWidth={RING_STROKE}
              strokeLinecap="round"
              strokeDasharray={RING_CIRCUMFERENCE}
              strokeDashoffset={strokeDashoffset}
              style={{ transition: 'stroke-dashoffset 0.35s linear' }}
            />
          </svg>
          <Typography
            component="span"
            sx={{
              fontWeight: 700,
              fontSize: '1.15rem',
              fontVariantNumeric: 'tabular-nums',
              color: '#fff'
            }}
          >
            {clampedRemaining}
          </Typography>
        </Box>

        <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 0.4, maxWidth: '100%' }}>
          <Typography
            variant="caption"
            sx={{
              textTransform: 'uppercase',
              letterSpacing: '0.08em',
              fontWeight: 700,
              color: 'rgba(255, 255, 255, 0.68)',
              fontSize: '0.7rem'
            }}
          >
            Up Next in {clampedRemaining}s{positionLabel ? ` · ${positionLabel}` : ''}
          </Typography>
          <Typography
            variant="subtitle1"
            sx={{
              fontWeight: 600,
              fontSize: { xs: '0.95rem', sm: '1.05rem' },
              lineHeight: 1.35,
              color: '#fff',
              display: '-webkit-box',
              WebkitLineClamp: 2,
              WebkitBoxOrient: 'vertical',
              overflow: 'hidden',
              maxWidth: '100%'
            }}
          >
            {nextTitle}
          </Typography>
        </Box>

        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 1.25, mt: 0.5, width: '100%' }}>
          <Button
            variant="outlined"
            size="small"
            onClick={onCancel}
            startIcon={<X size={15} />}
            sx={{
              color: 'rgba(255, 255, 255, 0.88)',
              borderColor: 'rgba(255, 255, 255, 0.25)',
              textTransform: 'none',
              fontWeight: 600,
              borderRadius: '999px',
              px: 2,
              py: 0.7,
              '&:hover': {
                borderColor: 'rgba(255, 255, 255, 0.5)',
                bgcolor: 'rgba(255, 255, 255, 0.08)'
              }
            }}
          >
            Cancel
          </Button>
          <Button
            variant="contained"
            size="small"
            onClick={onPlayNow}
            startIcon={<Play size={15} fill="currentColor" />}
            sx={{
              bgcolor: accentColor,
              color: '#fff',
              textTransform: 'none',
              fontWeight: 600,
              borderRadius: '999px',
              px: 2.25,
              py: 0.7,
              boxShadow: 'none',
              '&:hover': {
                bgcolor: accentColor,
                filter: 'brightness(1.1)',
                boxShadow: 'none'
              }
            }}
          >
            Play Now
          </Button>
        </Box>
      </Box>
    </Box>
  );
}
