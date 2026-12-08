import React, { useState, useEffect } from 'react';
import { Box, Button, Grid, TextField, CircularProgress } from '@mui/material';
import { Save } from 'lucide-react';

const parseCommaList = (raw) =>
  String(raw || '')
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);

/**
 * Presentational MUI v7 form for role-specific Student or Teacher/Tutor profile metadata.
 */
export default function PersonaProfileForm({ persona = 'student', profile, isSaving = false, onSave }) {
  const [studentId, setStudentId] = useState('');
  const [program, setProgram] = useState('');
  const [semester, setSemester] = useState('');
  const [graduationYear, setGraduationYear] = useState('');
  const [learningGoals, setLearningGoals] = useState('');

  const [facultyTitle, setFacultyTitle] = useState('');
  const [officeHours, setOfficeHours] = useState('');
  const [officeLocation, setOfficeLocation] = useState('');
  const [researchInterests, setResearchInterests] = useState('');
  const [specializations, setSpecializations] = useState('');

  useEffect(() => {
    if (!profile) return;
    const sp = profile.student_profile || {};
    setStudentId(sp.student_id || '');
    setProgram(sp.program || '');
    setSemester(sp.semester || '');
    setGraduationYear(sp.graduation_year ? String(sp.graduation_year) : '');
    setLearningGoals(Array.isArray(sp.learning_goals) ? sp.learning_goals.join(', ') : '');

    const tp = profile.teacher_profile || {};
    setFacultyTitle(tp.faculty_title || '');
    setOfficeHours(tp.office_hours || '');
    setOfficeLocation(tp.office_location || '');
    setResearchInterests(Array.isArray(tp.research_interests) ? tp.research_interests.join(', ') : '');
    setSpecializations(Array.isArray(tp.specializations) ? tp.specializations.join(', ') : '');
  }, [profile]);

  const handleSubmit = (e) => {
    e.preventDefault();
    if (persona === 'teacher') {
      onSave?.({
        faculty_title: facultyTitle.trim(),
        office_hours: officeHours.trim(),
        office_location: officeLocation.trim(),
        research_interests: parseCommaList(researchInterests),
        specializations: parseCommaList(specializations)
      });
      return;
    }
    const parsedYear = graduationYear.trim() ? Number(graduationYear.trim()) : null;
    onSave?.({
      student_id: studentId.trim(),
      program: program.trim(),
      semester: semester.trim(),
      ...(parsedYear && Number.isFinite(parsedYear) ? { graduation_year: parsedYear } : {}),
      learning_goals: parseCommaList(learningGoals)
    });
  };

  return (
    <Box component="form" onSubmit={handleSubmit} sx={{ display: 'flex', flexDirection: 'column', gap: 2.5 }}>
      {persona === 'teacher' ? (
        <Grid container spacing={2}>
          <Grid size={{ xs: 12, md: 6 }}>
            <TextField label="Faculty Title" size="small" fullWidth value={facultyTitle} onChange={(e) => setFacultyTitle(e.target.value)} placeholder="e.g. Assistant Professor" />
          </Grid>
          <Grid size={{ xs: 12, md: 6 }}>
            <TextField label="Office Location" size="small" fullWidth value={officeLocation} onChange={(e) => setOfficeLocation(e.target.value)} placeholder="e.g. CS Building Room 304" />
          </Grid>
          <Grid size={{ xs: 12 }}>
            <TextField label="Office Hours" size="small" fullWidth value={officeHours} onChange={(e) => setOfficeHours(e.target.value)} placeholder="e.g. Tue/Thu 3:00 PM - 5:00 PM IST" />
          </Grid>
          <Grid size={{ xs: 12, md: 6 }}>
            <TextField label="Research Interests (comma-separated)" size="small" fullWidth value={researchInterests} onChange={(e) => setResearchInterests(e.target.value)} placeholder="Clinical AI, NLP, Vision" />
          </Grid>
          <Grid size={{ xs: 12, md: 6 }}>
            <TextField label="Teaching Specializations (comma-separated)" size="small" fullWidth value={specializations} onChange={(e) => setSpecializations(e.target.value)} placeholder="Deep Learning, Statistics" />
          </Grid>
        </Grid>
      ) : (
        <Grid container spacing={2}>
          <Grid size={{ xs: 12, md: 6 }}>
            <TextField label="Student ID / Roll Number" size="small" fullWidth value={studentId} onChange={(e) => setStudentId(e.target.value)} />
          </Grid>
          <Grid size={{ xs: 12, md: 6 }}>
            <TextField label="Degree / Program" size="small" fullWidth value={program} onChange={(e) => setProgram(e.target.value)} placeholder="e.g. M.Tech AI & Data Science" />
          </Grid>
          <Grid size={{ xs: 12, md: 6 }}>
            <TextField label="Current Semester / Term" size="small" fullWidth value={semester} onChange={(e) => setSemester(e.target.value)} placeholder="e.g. Semester 2" />
          </Grid>
          <Grid size={{ xs: 12, md: 6 }}>
            <TextField label="Expected Graduation Year" type="number" size="small" fullWidth value={graduationYear} onChange={(e) => setGraduationYear(e.target.value)} placeholder="2027" />
          </Grid>
          <Grid size={{ xs: 12 }}>
            <TextField label="Learning Goals (comma-separated)" size="small" fullWidth value={learningGoals} onChange={(e) => setLearningGoals(e.target.value)} placeholder="Healthcare AI, PyTorch, Exam Mastery" />
          </Grid>
        </Grid>
      )}

      <Box sx={{ display: 'flex', justifyContent: 'flex-end' }}>
        <Button
          type="submit"
          variant="contained"
          disabled={isSaving}
          startIcon={isSaving ? <CircularProgress size={16} color="inherit" /> : <Save size={16} />}
          sx={{ textTransform: 'none', fontWeight: 700, borderRadius: 2, px: 2.5 }}
        >
          {isSaving ? 'Saving...' : persona === 'teacher' ? 'Save Teacher Profile' : 'Save Student Profile'}
        </Button>
      </Box>
    </Box>
  );
}
