import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import ProfileView from '../ProfileView';

describe('ProfileView component', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('loads student profile, hides Teacher Profile tab, and saves student updates with Bearer token', async () => {
    const studentProfile = {
      email: 'alice@college.edu',
      username: 'alice',
      name: 'Alice Student',
      bio: '',
      institution: 'IIIT Dharwad',
      department: 'CSE',
      timezone: 'Asia/Kolkata',
      is_tutor: false,
      has_password: true,
      social_links: {},
      student_profile: { student_id: '2026AI01', program: 'M.Tech AI', semester: 'Sem 2', learning_goals: ['PyTorch'] },
      teacher_profile: {},
      course_roles: { 'ai-healthcare': 'student' }
    };

    global.fetch = vi.fn((url, opts) => {
      if (opts?.method === 'PATCH') {
        const body = JSON.parse(opts.body);
        return Promise.resolve({
          ok: true,
          json: async () => ({
            status: 'success',
            profile: { ...studentProfile, student_profile: { ...studentProfile.student_profile, ...body } }
          })
        });
      }
      return Promise.resolve({
        ok: true,
        json: async () => ({ status: 'success', profile: studentProfile })
      });
    });

    const onProfileSynced = vi.fn();
    render(
      <ProfileView
        sessionToken="signed-token-123"
        googleUser={{ email: 'alice@college.edu', name: 'Alice Student' }}
        onProfileSynced={onProfileSynced}
        onOpenSetPassword={vi.fn()}
        onBackHome={vi.fn()}
      />
    );

    expect(await screen.findByText('Alice Student')).toBeInTheDocument();
    expect(screen.queryByRole('tab', { name: /Teacher Profile/i })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: /Student Profile/i }));
    const programInput = await screen.findByLabelText(/Degree \/ Program/i);
    fireEvent.change(programInput, { target: { value: 'M.Tech AI & Data Science' } });
    fireEvent.click(screen.getByRole('button', { name: /Save Student Profile/i }));

    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledWith(
        expect.stringContaining('/api/profile/me/student'),
        expect.objectContaining({
          method: 'PATCH',
          headers: expect.objectContaining({ Authorization: 'Bearer signed-token-123' })
        })
      );
      expect(onProfileSynced).toHaveBeenCalled();
    });
  });

  it('shows Teacher Profile tab for tutors and submits to /api/profile/me/teacher', async () => {
    const teacherProfile = {
      email: 'prof@college.edu',
      username: 'prof_ada',
      name: 'Prof. Ada',
      is_tutor: true,
      has_password: true,
      social_links: {},
      student_profile: {},
      teacher_profile: { faculty_title: 'Professor', office_hours: 'Tue 3PM', research_interests: ['Clinical AI'] },
      course_roles: {}
    };

    global.fetch = vi.fn((url, opts) =>
      Promise.resolve({
        ok: true,
        json: async () => ({ status: 'success', profile: teacherProfile })
      })
    );

    render(
      <ProfileView
        sessionToken="teacher-token-999"
        googleUser={{ email: 'prof@college.edu', name: 'Prof. Ada' }}
        onProfileSynced={vi.fn()}
        onOpenSetPassword={vi.fn()}
        onBackHome={vi.fn()}
      />
    );

    const teacherTab = await screen.findByRole('tab', { name: /Teacher Profile/i });
    fireEvent.click(teacherTab);

    const officeInput = await screen.findByLabelText(/Office Hours/i);
    fireEvent.change(officeInput, { target: { value: 'Wed 4-6 PM IST' } });
    fireEvent.click(screen.getByRole('button', { name: /Save Teacher Profile/i }));

    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledWith(
        expect.stringContaining('/api/profile/me/teacher'),
        expect.objectContaining({
          method: 'PATCH',
          headers: expect.objectContaining({ Authorization: 'Bearer teacher-token-999' })
        })
      );
    });
  });
});
