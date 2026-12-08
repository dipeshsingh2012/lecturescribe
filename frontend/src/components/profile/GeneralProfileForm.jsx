import React, { useState, useEffect } from 'react';
import { Box, Button, Grid, TextField, Typography, CircularProgress } from '@mui/material';
import { Save } from 'lucide-react';

/**
 * Presentational MUI v7 form for general profile identity, academic affiliation, and social links.
 */
export default function GeneralProfileForm({ profile, isSaving = false, onSave }) {
  const [name, setName] = useState('');
  const [username, setUsername] = useState('');
  const [bio, setBio] = useState('');
  const [institution, setInstitution] = useState('');
  const [department, setDepartment] = useState('');
  const [timezone, setTimezone] = useState('UTC');
  const [linkedin, setLinkedin] = useState('');
  const [github, setGithub] = useState('');
  const [website, setWebsite] = useState('');

  useEffect(() => {
    if (!profile) return;
    setName(profile.name || '');
    setUsername(profile.username || '');
    setBio(profile.bio || '');
    setInstitution(profile.institution || '');
    setDepartment(profile.department || '');
    setTimezone(profile.timezone || 'UTC');
    setLinkedin(profile.social_links?.linkedin || '');
    setGithub(profile.social_links?.github || '');
    setWebsite(profile.social_links?.website || '');
  }, [profile]);

  const handleSubmit = (e) => {
    e.preventDefault();
    onSave?.({
      name: name.trim(),
      ...(username.trim() ? { username: username.trim() } : {}),
      bio: bio.trim(),
      institution: institution.trim(),
      department: department.trim(),
      timezone: timezone.trim() || 'UTC',
      social_links: {
        linkedin: linkedin.trim(),
        github: github.trim(),
        website: website.trim()
      }
    });
  };

  return (
    <Box component="form" onSubmit={handleSubmit} sx={{ display: 'flex', flexDirection: 'column', gap: 2.5 }}>
      <Grid container spacing={2}>
        <Grid size={{ xs: 12, md: 6 }}>
          <TextField label="Full Name" size="small" fullWidth value={name} onChange={(e) => setName(e.target.value)} />
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <TextField
            label="Username"
            size="small"
            fullWidth
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            helperText="Used for college/offline password login"
          />
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <TextField label="Institution / University" size="small" fullWidth value={institution} onChange={(e) => setInstitution(e.target.value)} />
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <TextField label="Department" size="small" fullWidth value={department} onChange={(e) => setDepartment(e.target.value)} />
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <TextField label="Timezone" size="small" fullWidth value={timezone} onChange={(e) => setTimezone(e.target.value)} placeholder="e.g. Asia/Kolkata" />
        </Grid>
        <Grid size={{ xs: 12 }}>
          <TextField label="Bio" size="small" fullWidth multiline minRows={3} value={bio} onChange={(e) => setBio(e.target.value)} placeholder="Short academic background or focus areas..." />
        </Grid>
      </Grid>

      <Typography variant="subtitle2" sx={{ fontWeight: 700, mt: 0.5 }}>
        Academic &amp; Social Links
      </Typography>
      <Grid container spacing={2}>
        <Grid size={{ xs: 12, md: 4 }}>
          <TextField label="GitHub URL" size="small" fullWidth value={github} onChange={(e) => setGithub(e.target.value)} placeholder="https://github.com/..." />
        </Grid>
        <Grid size={{ xs: 12, md: 4 }}>
          <TextField label="LinkedIn URL" size="small" fullWidth value={linkedin} onChange={(e) => setLinkedin(e.target.value)} placeholder="https://linkedin.com/in/..." />
        </Grid>
        <Grid size={{ xs: 12, md: 4 }}>
          <TextField label="Personal Website" size="small" fullWidth value={website} onChange={(e) => setWebsite(e.target.value)} placeholder="https://..." />
        </Grid>
      </Grid>

      <Box sx={{ display: 'flex', justifyContent: 'flex-end' }}>
        <Button
          type="submit"
          variant="contained"
          disabled={isSaving}
          startIcon={isSaving ? <CircularProgress size={16} color="inherit" /> : <Save size={16} />}
          sx={{ textTransform: 'none', fontWeight: 700, borderRadius: 2, px: 2.5 }}
        >
          {isSaving ? 'Saving...' : 'Save General Profile'}
        </Button>
      </Box>
    </Box>
  );
}
