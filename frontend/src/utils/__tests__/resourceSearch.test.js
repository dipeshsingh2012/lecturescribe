import { describe, it, expect } from 'vitest';
import {
  filterCourseResources,
  filterCourseReadings,
  filterCourseAssignments,
  filterCourseNotes,
  isNotebookAssignment
} from '../resourceSearch';

describe('resourceSearch utilities', () => {
  it('filters slides/resources with multi-token matching across title, filename, type, and lecture title', () => {
    const slides = [
      { id: 1, title: 'Week 4 Convolutional Networks', filename: 'lec04_cnn.pdf', file_type: 'pdf', video_id: 'v1' },
      { id: 2, title: 'Week 5 Transformers', filename: 'lec05_attn.pptx', file_type: 'pptx', video_id: 'v2' }
    ];
    const lectureMap = new Map([['v1', 'ResNet & Skip Connections']]);

    expect(filterCourseResources(slides, '')).toHaveLength(2);
    expect(filterCourseResources(slides, 'cnn pdf')).toEqual([slides[0]]);
    expect(filterCourseResources(slides, 'resnet week 4', lectureMap)).toEqual([slides[0]]);
    expect(filterCourseResources(slides, 'pptx')).toEqual([slides[1]]);
    expect(filterCourseResources(slides, 'nonexistent')).toEqual([]);
  });

  it('filters readings across title, author, category, and source context', () => {
    const readings = [
      { id: 1, title: 'Deep Learning', author: 'Ian Goodfellow', category: 'core', reading_type: 'book' },
      { id: 2, title: 'Attention Is All You Need', author: 'Vaswani et al.', category: 'recommended', reading_type: 'paper' }
    ];

    expect(filterCourseReadings(readings, 'goodfellow core')).toEqual([readings[0]]);
    expect(filterCourseReadings(readings, 'vaswani paper')).toEqual([readings[1]]);
  });

  it('filters assignments & notebooks by search query and typeFilter (all | notebook | studio)', () => {
    const items = [
      { assignment_id: 'asgn_studio_nb_1', title: 'WattWatch.ipynb', assignment_type: 'notebook', status: 'drafting' },
      { assignment_id: 'asgn_studio_2', title: 'Homework 3 Proofs', assignment_type: 'studio', status: 'completed', problem_statement: 'Derive SGD bound' }
    ];

    expect(isNotebookAssignment(items[0])).toBe(true);
    expect(isNotebookAssignment(items[1])).toBe(false);
    expect(filterCourseAssignments(items, '', 'notebook')).toEqual([items[0]]);
    expect(filterCourseAssignments(items, '', 'studio')).toEqual([items[1]]);
    expect(filterCourseAssignments(items, 'sgd proof')).toEqual([items[1]]);
    expect(filterCourseAssignments(items, 'wattwatch notebook')).toEqual([items[0]]);
  });

  it('filters course notes by title and metadata', () => {
    const notes = [
      { note_id: 'n1', title: 'Exam 1 Formula Sheet' },
      { note_id: 'n2', title: 'Lab 2 Observations' }
    ];
    expect(filterCourseNotes(notes, 'formula exam')).toEqual([notes[0]]);
    expect(filterCourseNotes(notes, 'lab 2')).toEqual([notes[1]]);
  });
});
