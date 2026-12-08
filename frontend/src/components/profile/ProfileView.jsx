import React, { useState } from 'react';
import {
  Alert,
  Avatar,
  Box,
  Button,
  Chip,
  CircularProgress,
  Paper,
  Tab,
  Tabs,
  Typography
} from '@mui/material';
import { ArrowLeft, KeyRound, ShieldCheck, GraduationCap } from 'lucide-react';
import { useUserProfile } from '../../hooks/useUserProfile';
import GeneralProfileForm from './GeneralProfileForm';
import PersonaProfileForm from './PersonaProfileForm';

/**
 * Dedicated Student & Teacher Profile Management page (/profile).
 */
export default function ProfileView({
  sessionToken,
  googleUser,
  onProfileSynced,
  onOpenSetPassword,
  onBackHome
}) {
  const [activeTab, setActiveTab] = useState('general');
  const {
    profile,
    isLoading,
    isSaving,
    errorMessage,
    successMessage,
    setErrorMessage,
    setSuccessMessage,
    saveProfile
  } = useUserProfile(sessionToken, onProfileSynced);

  if (!googleUser) {
    return (
      <Box sx={{ maxWidth: 680, mx: 'auto', p: 4, textAlign: 'center' }}>
        <Typography variant="h6" sx={{ fontWeight: 700, mb: 1 }}>
          Sign in required
        </Typography>
        <Typography variant="body2" sx={{ color: 'var(--text-secondary)', mb: 2 }}>
          Please sign in with your username/password or Google account to manage your profile.
        </Typography>
        <Button variant="contained" onClick={onBackHome} sx={{ textTransform: 'none', borderRadius: 2 }}>
          Back to Home
        </Button>
      </Box>
    );
  }

  const isTeacher = Boolean(profile?.is_tutor);
  const displayName = profile?.name || googleUser.name || googleUser.email;
  const courseEntries = Object.entries(profile?.course_roles || {});

  return (
    <Box sx={{ maxWidth: 880, mx: 'auto', px: { xs: 2, md: 3 }, py: 3 }}>
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 2.5, gap: 1, flexWrap: 'wrap' }}>
        <Button startIcon={<ArrowLeft size={16} />} onClick={onBackHome} sx={{ textTransform: 'none', fontWeight: 600 }}>
          Back to Dashboard
        </Button>
        {typeof onOpenSetPassword === 'function' && (
          <Button
            variant="outlined"
            size="small"
            startIcon={<KeyRound size={15} />}
            onClick={onOpenSetPassword}
            sx={{ textTransform: 'none', fontWeight: 700, borderRadius: 2 }}
          >
            {profile?.has_password ? 'Change Password' : 'Set Password for College Login'}
          </Button>
        )}
      </Box>

      <Paper
        elevation={0}
        sx={{
          p: 2.5,
          mb: 2.5,
          borderRadius: 3,
          bgcolor: 'var(--card-bg)',
          border: '1px solid var(--border-color)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: 2
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
          <Avatar src={profile?.picture_url || googleUser.picture} alt={displayName} sx={{ width: 60, height: 60, fontWeight: 800 }}>
            {(displayName || 'U').charAt(0).toUpperCase()}
          </Avatar>
          <Box>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
              <Typography variant="h6" sx={{ fontWeight: 800 }}>{displayName}</Typography>
              <Chip
                size="small"
                icon={isTeacher ? <ShieldCheck size={14} /> : <GraduationCap size={14} />}
                label={isTeacher ? 'Teacher / Tutor' : 'Student'}
                color={isTeacher ? 'success' : 'primary'}
                sx={{ fontWeight: 700 }}
              />
            </Box>
            <Typography variant="body2" sx={{ color: 'var(--text-secondary)' }}>
              {profile?.email || googleUser.email}
              {profile?.username ? ` • @${profile.username}` : ''}
              {profile?.institution ? ` • ${profile.institution}` : ''}
            </Typography>
          </Box>
        </Box>
        {courseEntries.length > 0 && (
          <Chip label={`${courseEntries.length} Enrolled Course${courseEntries.length === 1 ? '' : 's'}`} size="small" variant="outlined" />
        )}
      </Paper>

      {errorMessage && <Alert severity="error" onClose={() => setErrorMessage('')} sx={{ mb: 2, borderRadius: 2 }}>{errorMessage}</Alert>}
      {successMessage && <Alert severity="success" onClose={() => setSuccessMessage('')} sx={{ mb: 2, borderRadius: 2 }}>{successMessage}</Alert>}

      <Paper elevation={0} sx={{ p: { xs: 2, md: 3 }, borderRadius: 3, bgcolor: 'var(--card-bg)', border: '1px solid var(--border-color)' }}>
        <Tabs
          value={activeTab}
          onChange={(_, next) => {
            setActiveTab(next);
            setErrorMessage('');
            setSuccessMessage('');
          }}
          sx={{ mb: 2.5, borderBottom: '1px solid var(--border-color)' }}
        >
          <Tab label="General & Links" value="general" sx={{ textTransform: 'none', fontWeight: 700 }} />
          <Tab label="Student Profile" value="student" sx={{ textTransform: 'none', fontWeight: 700 }} />
          {isTeacher && <Tab label="Teacher Profile" value="teacher" sx={{ textTransform: 'none', fontWeight: 700 }} />}
        </Tabs>

        {isLoading ? (
          <Box sx={{ display: 'flex', justifyContent: 'center', py: 5 }}>
            <CircularProgress size={28} />
          </Box>
        ) : activeTab === 'general' ? (
          <GeneralProfileForm profile={profile} isSaving={isSaving} onSave={(data) => saveProfile('student', data)} />
        ) : activeTab === 'teacher' && isTeacher ? (
          <PersonaProfileForm persona="teacher" profile={profile} isSaving={isSaving} onSave={(data) => saveProfile('teacher', data)} />
        ) : (
          <PersonaProfileForm persona="student" profile={profile} isSaving={isSaving} onSave={(data) => saveProfile('student', data)} />
        )}
      </Paper>
    </Box>
  );
}
