import { useState, useEffect, useCallback } from 'react';
import { API_BASE } from '../utils/constants';

/**
 * Custom hook encapsulating Student & Teacher profile fetch/update API calls
 * with Bearer session authentication and local user-state synchronization.
 */
export function useUserProfile(sessionToken, onProfileSynced) {
  const [profile, setProfile] = useState(null);
  const [isLoading, setIsLoading] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [errorMessage, setErrorMessage] = useState('');
  const [successMessage, setSuccessMessage] = useState('');

  const fetchProfile = useCallback(async () => {
    if (!sessionToken) {
      setProfile(null);
      return null;
    }
    setIsLoading(true);
    setErrorMessage('');
    try {
      const res = await fetch(`${API_BASE}/api/profile/me`, {
        headers: { Authorization: `Bearer ${sessionToken}` }
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || 'Could not load profile.');
      }
      setProfile(data.profile || null);
      return data.profile || null;
    } catch (err) {
      setErrorMessage(err.message || 'Could not load profile.');
      return null;
    } finally {
      setIsLoading(false);
    }
  }, [sessionToken]);

  useEffect(() => {
    fetchProfile();
  }, [fetchProfile]);

  const saveProfile = useCallback(
    async (persona, payload) => {
      if (!sessionToken) {
        setErrorMessage('Please sign in to save profile changes.');
        return null;
      }
      const endpoint = persona === 'teacher' ? '/api/profile/me/teacher' : '/api/profile/me/student';
      setIsSaving(true);
      setErrorMessage('');
      setSuccessMessage('');
      try {
        const res = await fetch(`${API_BASE}${endpoint}`, {
          method: 'PATCH',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${sessionToken}`
          },
          body: JSON.stringify(payload)
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          throw new Error(data.detail || 'Could not save profile changes.');
        }
        if (data.profile) {
          setProfile(data.profile);
          onProfileSynced?.(data.profile);
        }
        setSuccessMessage('Profile updated successfully.');
        return data.profile || null;
      } catch (err) {
        setErrorMessage(err.message || 'Could not save profile changes.');
        return null;
      } finally {
        setIsSaving(false);
      }
    },
    [sessionToken, onProfileSynced]
  );

  return {
    profile,
    isLoading,
    isSaving,
    errorMessage,
    successMessage,
    setErrorMessage,
    setSuccessMessage,
    fetchProfile,
    saveProfile
  };
}
