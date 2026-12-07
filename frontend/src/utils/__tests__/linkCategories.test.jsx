import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import {
  countLinksByCategory,
  filterAndGroupLinks,
  formatLinkProvenance,
  isSlideSourceLink
} from '../linkCategories';
import LectureResourcesShelf from '../../components/lecture/LectureResourcesShelf';

const SAMPLE_LINKS = [
  {
    id: 1,
    name: 'CheXNet PyTorch Implementation',
    url: 'https://github.com/stanfordmlgroup/chexnet',
    link_type: 'repo',
    description: 'Reference chest X-ray CNN repository.',
    source_video_id: 'vid_5',
    source_lecture_title: 'Week 5 Slides',
    source_timestamp: 'Slide 14',
    source_type: 'slide_pdf'
  },
  {
    id: 2,
    name: 'Nature Medicine Clinical AI',
    url: 'https://www.nature.com/nm/',
    link_type: 'journal',
    description: 'High-impact clinical AI journal.',
    source_video_id: 'vid_5',
    source_lecture_title: 'Lecture 5',
    source_timestamp: '12:30',
    source_type: 'transcript'
  },
  {
    id: 3,
    name: 'Chest X-Ray Dataset',
    url: 'https://www.kaggle.com/datasets/paultimothymooney/chest-xray-pneumonia',
    link_type: 'dataset',
    description: 'Pediatric chest X-ray dataset.',
    source_video_id: 'vid_6',
    source_lecture_title: 'Week 6 Slides',
    source_timestamp: 'Slide 3',
    source_type: 'slide_ppt'
  },
  {
    id: 4,
    name: 'Live Attention Walkthrough Notebook',
    url: 'https://colab.research.google.com/drive/1AbCdEfGhIjKlMnOp',
    link_type: 'notebook',
    description: 'Interactive Colab demo from Slide 7.',
    source_video_id: 'vid_5',
    source_lecture_title: 'Week 5 Slides',
    source_timestamp: 'Slide 7',
    source_type: 'slide_pdf'
  }
];

describe('linkCategories helpers', () => {
  it('detects slide provenance and formats slide vs transcript labels', () => {
    expect(isSlideSourceLink(SAMPLE_LINKS[0])).toBe(true);
    expect(isSlideSourceLink(SAMPLE_LINKS[1])).toBe(false);
    expect(formatLinkProvenance(SAMPLE_LINKS[0])).toBe('Week 5 Slides · Slide 14');
    expect(formatLinkProvenance(SAMPLE_LINKS[1])).toBe('Lecture 5 @ 12:30');
  });

  it('counts and groups links by category, source deck, and search query', () => {
    const counts = countLinksByCategory(SAMPLE_LINKS);
    expect(counts.all).toBe(4);
    expect(counts.notebook).toBe(1);
    expect(counts.repo).toBe(1);
    expect(counts.journal).toBe(1);
    expect(counts.dataset).toBe(1);

    const byCategory = filterAndGroupLinks(SAMPLE_LINKS, { groupBy: 'category' });
    expect(byCategory.map((g) => g.key)).toEqual(['journal', 'notebook', 'repo', 'dataset']);

    const bySource = filterAndGroupLinks(SAMPLE_LINKS, { groupBy: 'source' });
    expect(bySource.map((g) => g.label)).toEqual(['Week 5 Slides', 'Lecture 5', 'Week 6 Slides']);

    const filtered = filterAndGroupLinks(SAMPLE_LINKS, { categoryFilter: 'repo', searchQuery: 'chexnet', groupBy: 'flat' });
    expect(filtered).toHaveLength(1);
    expect(filtered[0].items).toHaveLength(1);
    expect(filtered[0].items[0].name).toBe('CheXNet PyTorch Implementation');
  });
});

describe('LectureResourcesShelf inline lecture links', () => {
  beforeEach(() => {
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ status: 'success', count: 2, links: SAMPLE_LINKS.slice(0, 2) })
    });
  });

  it('fetches and renders per-lecture slide and transcript links grouped by category', async () => {
    render(
      <LectureResourcesShelf
        lectureResources={[
          { id: 10, title: 'Week 5 Slides', filename: 'week5.pdf', file_type: 'pdf', video_id: 'vid_5' }
        ]}
        activeData={{ videoId: 'vid_5', course_name: 'AI in Healthcare' }}
        selectedCourse="AI in Healthcare"
      />
    );

    await waitFor(() => {
      expect(screen.getByText('CheXNet PyTorch Implementation')).toBeInTheDocument();
      expect(screen.getByText('Nature Medicine Clinical AI')).toBeInTheDocument();
    });

    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining('/api/course/AI%20in%20Healthcare/mentioned-links?video_id=vid_5')
    );
    expect(screen.getByText(/Week 5 Slides · Slide 14/)).toBeInTheDocument();
    expect(screen.getByText(/Lecture 5 @ 12:30/)).toBeInTheDocument();
  });
});
