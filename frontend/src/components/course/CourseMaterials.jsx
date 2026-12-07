import React from 'react';
import CourseLibrary from './CourseLibrary';

// @deprecated-unused [Audit: 2026-12-07] [Confidence: High] - Scheduled for removal. Reason: Legacy compatibility wrapper for CourseLibrary with zero imports across frontend or extension.
/**
 * @deprecated Scheduled for removal (unused audit)
 */
export default function CourseMaterials(props) {
  return <CourseLibrary {...props} />;
}
