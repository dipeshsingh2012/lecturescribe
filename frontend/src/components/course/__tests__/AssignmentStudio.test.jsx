import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import AssignmentStudio from '../AssignmentStudio';
import { buildIpynbObject, parseDraftToNotebookCells } from '../../../utils/notebookUtils';

describe('AssignmentStudio Component', () => {
  const mockTheme = {
    palette: {
      primary: '#3b82f6',
      cardBg: '#ffffff',
      cardBorder: '#e2e8f0',
      textPrimary: '#0f172a',
      textSecondary: '#64748b'
    }
  };

  const mockModelsData = {
    status: 'success',
    models: [
      { id: 'gemini-3.8-flash', displayName: 'Gemini 3.8 Flash (Recommended)', provider: 'Google Gemini', contextWindow: 1048576, isRecommended: true },
      { id: 'openai/gpt-oss-120b', displayName: 'Groq GPT-OSS 120B', provider: 'Groq', contextWindow: 131072, isRecommended: false }
    ],
    recommended_model: 'gemini-3.8-flash'
  };

  beforeEach(() => {
    vi.restoreAllMocks();
    global.fetch = vi.fn().mockImplementation(async (url) => {
      if (url.includes('/api/llm/available-models')) {
        return {
          ok: true,
          json: async () => mockModelsData
        };
      }
      return {
        ok: true,
        json: async () => ({ status: 'success' })
      };
    });
  });

  it('renders initial setup form when no initialSessionId is provided', async () => {
    render(
      <AssignmentStudio
        courseName="CS 229"
        initialSessionId={null}
        onClose={vi.fn()}
        currentTheme={mockTheme}
      />
    );

    expect(screen.getByText(/Co-Create Grounded Assignment & Research Solutions/i)).toBeInTheDocument();
    expect(screen.getByText(/Launch Studio Co-Pilot/i)).toBeInTheDocument();
    expect(screen.getByPlaceholderText(/Paste or type the problem statement/i)).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText(/AI Model \(Discovered dynamically via Redis\):/i)).toBeInTheDocument();
    });
  });

  it('submits a free-text problem prompt and transitions to split studio layout', async () => {
    global.fetch = vi.fn().mockImplementation(async (url) => {
      if (url.includes('/api/llm/available-models')) {
        return {
          ok: true,
          json: async () => mockModelsData
        };
      }
      if (url.includes('/assignments/studio/start')) {
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            session_id: 'asgn_studio_test1',
            title: 'Attention Analysis',
            selected_model: 'gemini-3.8-flash',
            chat_history: [
              { role: 'user', content: 'Compare Bahdanau vs Luong attention.', timestamp: '2026-10-31T06:00:00Z' },
              { role: 'assistant', content: 'Here is the proposed outline for Attention Analysis.', timestamp: '2026-10-31T06:00:01Z' }
            ],
            draft_markdown: '',
            citations: [{ video_title: 'Lecture 6', timestamp: '14:20', text: 'Attention models' }]
          })
        };
      }
      return { ok: true, json: async () => ({ status: 'success' }) };
    });

    render(
      <AssignmentStudio
        courseName="CS 229"
        initialSessionId={null}
        onClose={vi.fn()}
        currentTheme={mockTheme}
      />
    );

    const promptInput = screen.getByPlaceholderText(/Paste or type the problem statement/i);
    fireEvent.change(promptInput, { target: { value: 'Compare Bahdanau vs Luong attention.' } });

    const launchBtn = screen.getByText(/Launch Studio Co-Pilot/i);
    fireEvent.click(launchBtn);

    await waitFor(() => {
      expect(screen.getAllByText(/Attention Analysis/i).length).toBeGreaterThanOrEqual(1);
      expect(screen.getByText(/Studio Co-Pilot/i)).toBeInTheDocument();
      expect(screen.getByText(/Live Document Preview/i)).toBeInTheDocument();
      expect(screen.getAllByRole('button', { name: /Preview/i }).length).toBeGreaterThanOrEqual(1);
    });
  });

  it('renders active session with draft preview and allows toggling to Edit Raw mode', async () => {
    global.fetch = vi.fn().mockImplementation(async (url) => {
      if (url.includes('/api/llm/available-models')) {
        return {
          ok: true,
          json: async () => mockModelsData
        };
      }
      if (url.includes('/assignments/studio/asgn_studio_active')) {
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            session_id: 'asgn_studio_active',
            title: 'Transformer Research',
            selected_model: 'gemini-3.8-flash',
            problem_statement: 'Research on Self-Attention',
            chat_history: [
              { role: 'user', content: 'Research on Self-Attention', timestamp: '2026-10-31T06:00:00Z' },
              { role: 'assistant', content: 'First draft synthesized.', timestamp: '2026-10-31T06:00:01Z' }
            ],
            draft_markdown: '# Self-Attention\n\n$$A = \\text{softmax}(QK^T)V$$\n\nSelf-attention connects all pairs.',
            citations: [],
            studio_status: 'drafting',
            download_pdf_url: null
          })
        };
      }
      return { ok: true, json: async () => ({ status: 'success' }) };
    });

    render(
      <AssignmentStudio
        courseName="CS 229"
        initialSessionId="asgn_studio_active"
        onClose={vi.fn()}
        currentTheme={mockTheme}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/Transformer Research/i)).toBeInTheDocument();
      expect(screen.getByText(/Self-attention connects all pairs/i)).toBeInTheDocument();
    });

    // Toggle to Edit Raw mode
    const editBtn = screen.getByText(/Edit Raw/i);
    fireEvent.click(editBtn);

    expect(screen.getByText(/Raw Markdown Editor/i)).toBeInTheDocument();
    const rawEditor = screen.getByDisplayValue(/# Self-Attention/i);
    expect(rawEditor).toBeInTheDocument();
  });

  it('compiles PDF and renders Download PDF button', async () => {
    global.fetch = vi.fn().mockImplementation(async (url) => {
      if (url.includes('/api/llm/available-models')) {
        return {
          ok: true,
          json: async () => mockModelsData
        };
      }
      if (url.includes('/compile-pdf')) {
        return {
          ok: true,
          json: async () => ({
            status: 'completed',
            session_id: 'asgn_studio_compile',
            title: 'Optimization Convexity',
            pdf_blob_name: 'asgn_studio_compile.pdf',
            pdf_filename: 'optimization_convexity.pdf',
            pdf_url: '/api/course/cs-229/assignments/asgn_studio_compile/download/pdf'
          })
        };
      }
      if (url.includes('/assignments/studio/asgn_studio_compile')) {
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            session_id: 'asgn_studio_compile',
            title: 'Optimization Convexity',
            selected_model: 'gemini-3.8-flash',
            problem_statement: 'Show Hessian is positive semi-definite',
            chat_history: [
              { role: 'user', content: 'Show Hessian is positive semi-definite', timestamp: '2026-10-31T06:00:00Z' }
            ],
            draft_markdown: '# Convexity\n\nProof of convexity.',
            citations: [],
            studio_status: 'drafting'
          })
        };
      }
      return { ok: true, json: async () => ({ status: 'success' }) };
    });

    render(
      <AssignmentStudio
        courseName="CS 229"
        initialSessionId="asgn_studio_compile"
        onClose={vi.fn()}
        currentTheme={mockTheme}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/Optimization Convexity/i)).toBeInTheDocument();
    });

    const compileBtn = screen.getByText(/Compile to PDF/i);
    fireEvent.click(compileBtn);

    await waitFor(() => {
      expect(screen.getByText(/Download PDF/i)).toBeInTheDocument();
    });
  });

  it('restores unsaved problem prompt and title from localStorage on setup form', async () => {
    localStorage.setItem(
      'lecturescribe_studio_draft_setup_cs-229',
      JSON.stringify({
        title: 'Unsaved Proof of SGD Convergence',
        problemPrompt: 'Derive the learning rate bound for non-convex functions.'
      })
    );

    render(
      <AssignmentStudio
        courseName="CS 229"
        initialSessionId={null}
        onClose={vi.fn()}
        currentTheme={mockTheme}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/Restored unsaved problem prompt from your previous tab\/session/i)).toBeInTheDocument();
      expect(screen.getByDisplayValue(/Unsaved Proof of SGD Convergence/i)).toBeInTheDocument();
      expect(screen.getByDisplayValue(/Derive the learning rate bound for non-convex functions/i)).toBeInTheDocument();
    });

    // Clicking "Clear & Start Fresh" clears the restored prompt
    const clearBtn = screen.getByText(/Clear & Start Fresh/i);
    fireEvent.click(clearBtn);

    expect(screen.queryByText(/Restored unsaved problem prompt/i)).not.toBeInTheDocument();
    expect(screen.getAllByDisplayValue('').length).toBeGreaterThanOrEqual(2);
  });

  it('auto-saves raw draft edits immediately to localStorage and calls draft update endpoint', async () => {
    let putDraftCalled = false;
    global.fetch = vi.fn().mockImplementation(async (url, opts) => {
      if (url.includes('/api/llm/available-models')) {
        return { ok: true, json: async () => mockModelsData };
      }
      if (url.includes('/draft') && opts?.method === 'PUT') {
        putDraftCalled = true;
        return { ok: true, json: async () => ({ status: 'success' }) };
      }
      if (url.includes('/assignments/studio/asgn_studio_persist')) {
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            session_id: 'asgn_studio_persist',
            title: 'Neural ODEs',
            selected_model: 'gemini-3.8-flash',
            problem_statement: 'ODE Solvers',
            chat_history: [{ role: 'user', content: 'ODE Solvers', timestamp: '2026-10-31T06:00:00Z' }],
            draft_markdown: '# Neural ODE\nInitial text.',
            citations: [],
            studio_status: 'drafting'
          })
        };
      }
      return { ok: true, json: async () => ({ status: 'success' }) };
    });

    render(
      <AssignmentStudio
        courseName="CS 229"
        initialSessionId="asgn_studio_persist"
        onClose={vi.fn()}
        currentTheme={mockTheme}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/Neural ODEs/i)).toBeInTheDocument();
    });

    // Switch to Edit Raw
    fireEvent.click(screen.getByText(/Edit Raw/i));
    const textarea = screen.getByDisplayValue(/# Neural ODE/i);

    fireEvent.change(textarea, { target: { value: '# Neural ODE\nUpdated with adjoint sensitivity method.' } });

    // Local storage should immediately contain the keystrokes
    const cached = JSON.parse(localStorage.getItem('lecturescribe_studio_draft_cs-229_asgn_studio_persist') || '{}');
    expect(cached.content).toContain('adjoint sensitivity method');

    // Trigger blur to flush save
    fireEvent.blur(textarea);

    await waitFor(() => {
      expect(putDraftCalled).toBe(true);
    });
  });

  it('clicking preview button triggers generate_draft chat action instead of copying scoping message', async () => {
    let chatRequestPayload = null;
    let putDraftCalled = false;

    global.fetch = vi.fn().mockImplementation(async (url, opts) => {
      if (url.includes('/api/llm/available-models')) {
        return { ok: true, json: async () => mockModelsData };
      }
      if (url.includes('/assignments/studio/asgn_studio_preview_reuse/draft')) {
        putDraftCalled = true;
        return { ok: true, json: async () => ({ status: 'success' }) };
      }
      if (url.includes('/assignments/studio/asgn_studio_preview_reuse/chat')) {
        chatRequestPayload = JSON.parse(opts.body);
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            reply: 'I have synthesized the First Draft of your document.',
            draft_markdown: '# Multi-Head Attention Notebook\n\nComplete generated draft solution.',
            studio_status: 'drafting',
            chat_history: [
              { role: 'user', content: 'Design an attention layer.', timestamp: '2026-10-31T06:00:00Z' },
              { role: 'assistant', content: 'Fantastic! Whenever you are ready, simply say Generate First Draft.', timestamp: '2026-10-31T06:00:01Z' },
              { role: 'user', content: 'Generate First Draft', timestamp: '2026-10-31T06:00:02Z' },
              { role: 'assistant', content: 'I have synthesized the First Draft of your document.', timestamp: '2026-10-31T06:00:03Z' }
            ]
          })
        };
      }
      if (url.includes('/assignments/studio/asgn_studio_preview_reuse')) {
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            session_id: 'asgn_studio_preview_reuse',
            title: 'Multi-Head Attention Studio',
            selected_model: 'gemini-3.8-flash',
            problem_statement: 'Design an attention layer.',
            chat_history: [
              { role: 'user', content: 'Design an attention layer.', timestamp: '2026-10-31T06:00:00Z' },
              { role: 'assistant', content: 'Fantastic! Whenever you are ready, simply say Generate First Draft.', timestamp: '2026-10-31T06:00:01Z' }
            ],
            draft_markdown: '',
            citations: [],
            studio_status: 'discussing'
          })
        };
      }
      return { ok: true, json: async () => ({ status: 'success' }) };
    });

    render(
      <AssignmentStudio
        courseName="CS 229"
        initialSessionId="asgn_studio_preview_reuse"
        onClose={vi.fn()}
        currentTheme={mockTheme}
      />
    );

    // Verify session loaded with existing data from backend
    await waitFor(() => {
      expect(screen.getByText(/Multi-Head Attention Studio/i)).toBeInTheDocument();
      expect(screen.getByText(/Live Document Preview/i)).toBeInTheDocument();
    });

    // Find and click the Preview button in the empty placeholder
    const previewBtns = screen.getAllByRole('button', { name: /^Preview$/i });
    fireEvent.click(previewBtns[previewBtns.length - 1]);

    // Verify backend generate_draft was called and synthesized draft is rendered
    await waitFor(() => {
      expect(screen.getByText(/Multi-Head Attention Notebook/i)).toBeInTheDocument();
      expect(screen.getByText(/Complete generated draft solution/i)).toBeInTheDocument();
    });

    expect(chatRequestPayload).not.toBeNull();
    expect(chatRequestPayload.action).toBe('generate_draft');
    expect(putDraftCalled).toBe(false);
  });

  it('toggles to split mode and tightly couples live markdown edits to rendered preview side-by-side', async () => {
    global.fetch = vi.fn().mockImplementation(async (url) => {
      if (url.includes('/api/llm/available-models')) {
        return { ok: true, json: async () => mockModelsData };
      }
      if (url.includes('/assignments/studio/asgn_studio_split')) {
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            session_id: 'asgn_studio_split',
            title: 'Split Sync Studio',
            selected_model: 'gemini-3.8-flash',
            problem_statement: 'Live split testing',
            chat_history: [],
            draft_markdown: '# Live Architecture\nInitial overview.',
            citations: [],
            studio_status: 'drafting'
          })
        };
      }
      return { ok: true, json: async () => ({ status: 'success' }) };
    });

    render(
      <AssignmentStudio
        courseName="CS 229"
        initialSessionId="asgn_studio_split"
        onClose={vi.fn()}
        currentTheme={mockTheme}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/Split Sync Studio/i)).toBeInTheDocument();
      expect(screen.getByText(/Initial overview/i)).toBeInTheDocument();
    });

    // Click Split mode button
    const splitBtn = screen.getByRole('button', { name: /Split/i });
    fireEvent.click(splitBtn);

    // Verify side-by-side panes are visible
    expect(screen.getByText(/MARKDOWN SOURCE/i)).toBeInTheDocument();
    expect(screen.getByText(/LIVE PREVIEW/i)).toBeInTheDocument();

    // Type live into markdown textarea
    const textarea = screen.getByDisplayValue(/Initial overview/i);
    fireEvent.change(textarea, { target: { value: '# Live Architecture\nInstant synchronization test.' } });

    // Verify preview immediately reflects the keystroke
    expect(screen.getAllByText(/Instant synchronization test/i).length).toBeGreaterThanOrEqual(1);
  });

  it('pressing Enter in chat input sends message, while Shift+Enter does not send', async () => {
    let sentMessage = null;

    global.fetch = vi.fn().mockImplementation(async (url, opts) => {
      if (url.includes('/api/llm/available-models')) {
        return { ok: true, json: async () => mockModelsData };
      }
      if (url.includes('/assignments/studio/asgn_studio_enter/chat')) {
        const body = JSON.parse(opts.body);
        sentMessage = body.message;
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            reply: 'Understood, expanding ablation studies.',
            chat_history: [
              { role: 'user', content: body.message, timestamp: '2026-10-31T08:50:00Z' },
              { role: 'assistant', content: 'Understood, expanding ablation studies.', timestamp: '2026-10-31T08:50:01Z' }
            ],
            draft_markdown: '# Updated with ablations',
            studio_status: 'refining'
          })
        };
      }
      if (url.includes('/assignments/studio/asgn_studio_enter')) {
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            session_id: 'asgn_studio_enter',
            title: 'Enter Key Studio',
            selected_model: 'gemini-3.8-flash',
            problem_statement: 'Testing Enter key submission',
            chat_history: [],
            draft_markdown: '# Baseline Draft',
            citations: [],
            studio_status: 'drafting'
          })
        };
      }
      return { ok: true, json: async () => ({ status: 'success' }) };
    });

    render(
      <AssignmentStudio
        courseName="CS 229"
        initialSessionId="asgn_studio_enter"
        onClose={vi.fn()}
        currentTheme={mockTheme}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/Enter Key Studio/i)).toBeInTheDocument();
    });

    const chatInput = screen.getByPlaceholderText(/Ask Co-Pilot to refine or expand draft/i);

    // 1. Shift+Enter should NOT send
    fireEvent.change(chatInput, { target: { value: 'Draft multi-line message' } });
    fireEvent.keyDown(chatInput, { key: 'Enter', shiftKey: true });
    expect(sentMessage).toBeNull();

    // 2. Plain Enter should send the message
    fireEvent.keyDown(chatInput, { key: 'Enter', shiftKey: false });

    await waitFor(() => {
      expect(sentMessage).toBe('Draft multi-line message');
      expect(screen.getByText(/Understood, expanding ablation studies/i)).toBeInTheDocument();
    });
  });

  it('auto-renders Jupyter Notebook cell view with Download .ipynb when draft contains Python code cells', async () => {
    const notebookDraft = [
      '# Assignment 7: Bias-Variance Tradeoff',
      '',
      'We use an 80/20 train-test split to evaluate polynomial regression.',
      '',
      '```python',
      'from sklearn.model_selection import train_test_split',
      'X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)',
      '```',
      '',
      '## Discussion',
      'Higher degree polynomials reduce bias while increasing variance.'
    ].join('\n');

    global.fetch = vi.fn().mockImplementation(async (url) => {
      if (url.includes('/api/llm/available-models')) {
        return { ok: true, json: async () => mockModelsData };
      }
      if (url.includes('/assignments/studio/asgn_studio_nb')) {
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            session_id: 'asgn_studio_nb',
            title: 'Assignment_7_26mda017',
            selected_model: 'gemini-3.8-flash',
            problem_statement: 'Produce a Jupyter Notebook with 80/20 split.',
            chat_history: [],
            draft_markdown: notebookDraft,
            citations: [],
            studio_status: 'drafting'
          })
        };
      }
      return { ok: true, json: async () => ({ status: 'success' }) };
    });

    render(
      <AssignmentStudio
        courseName="Data Science Lab"
        initialSessionId="asgn_studio_nb"
        onClose={vi.fn()}
        currentTheme={mockTheme}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/Rendered Jupyter Notebook \(\.ipynb\)/i)).toBeInTheDocument();
      expect(screen.getByTestId('jupyter-notebook-preview')).toBeInTheDocument();
    });

    expect(screen.getAllByTestId('notebook-markdown-cell').length).toBe(2);
    expect(screen.getAllByTestId('notebook-code-cell').length).toBe(1);
    expect(screen.getByText(/In \[1\]:/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Download Jupyter Notebook/i })).toBeInTheDocument();

    const cells = parseDraftToNotebookCells(notebookDraft);
    expect(cells.map((c) => c.cell_type)).toEqual(['markdown', 'code', 'markdown']);
    const nb = buildIpynbObject(notebookDraft);
    expect(nb.nbformat).toBe(4);
    expect(nb.cells).toHaveLength(3);
    expect(nb.cells[1].cell_type).toBe('code');
  });

  it('refreshes available models list when clicking refresh button', async () => {
    const refreshedModelsData = {
      status: 'success',
      models: [
        ...mockModelsData.models,
        { id: 'gemini-4-hydrogen', displayName: 'Gemini 4 Hydrogen', provider: 'Google Gemini', contextWindow: 1048576, isRecommended: false }
      ],
      recommended_model: 'gemini-3.8-flash',
      refreshed: true
    };

    global.fetch = vi.fn().mockImplementation(async (url) => {
      if (url.includes('/api/llm/available-models?refresh=true')) {
        return { ok: true, json: async () => refreshedModelsData };
      }
      if (url.includes('/api/llm/available-models')) {
        return { ok: true, json: async () => mockModelsData };
      }
      return { ok: true, json: async () => ({ status: 'success' }) };
    });

    render(
      <AssignmentStudio
        courseName="Machine Learning"
        onClose={vi.fn()}
        currentTheme={mockTheme}
      />
    );

    const refreshBtn = await screen.findByRole('button', { name: /Refresh available models/i });
    fireEvent.click(refreshBtn);

    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledWith(
        expect.stringContaining('/api/llm/available-models?refresh=true'),
        expect.objectContaining({ headers: expect.any(Object) })
      );
    });
  });

  it('runs content authenticity verification and renders verification report panel', async () => {
    global.fetch = vi.fn().mockImplementation(async (url, opts) => {
      if (url.includes('/api/llm/available-models')) {
        return { ok: true, json: async () => mockModelsData };
      }
      if (url.includes('/assignments/studio/asgn_studio_verify/verify')) {
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            overall_status: 'issues_found',
            authenticity_score: 73,
            summary: {
              inline_citations_count: 2,
              references_count: 1,
              verified_references_count: 1,
              unverified_references_count: 0,
              orphan_citations_count: 1,
              unused_references_count: 0,
              flagged_claims_count: 1,
              total_claims_checked: 2
            },
            references: [
              {
                index: 1,
                status: 'verified',
                matched_title: 'Attention Is All You Need',
                matched_year: '2017',
                verified_url: 'https://doi.org/10.48550/arXiv.1706.03762'
              }
            ],
            orphan_citations: [{ raw: 'Booth et al., 2016', type: 'author_year' }],
            unused_references: [],
            structural_issues: [],
            claims: [
              {
                claim: 'Booth et al. (2016) is cited without a bibliography entry.',
                verdict: 'needs_review',
                evidence: 'Missing from ## References',
                suggested_fix: 'Add verified bibliographic entry for Booth et al. (2016).'
              }
            ]
          })
        };
      }
      if (url.includes('/assignments/studio/asgn_studio_verify')) {
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            session_id: 'asgn_studio_verify',
            title: 'GenAI Research Guide',
            selected_model: 'gemini-3.8-flash',
            problem_statement: 'Write a guide on GenAI tools.',
            chat_history: [],
            draft_markdown: '# GenAI Research Guide\n\nSee (Booth et al., 2016).',
            citations: [],
            studio_status: 'drafting'
          })
        };
      }
      return { ok: true, json: async () => ({ status: 'success' }) };
    });

    render(
      <AssignmentStudio
        courseName="Research Methods"
        initialSessionId="asgn_studio_verify"
        onClose={vi.fn()}
        currentTheme={mockTheme}
      />
    );

    const verifyBtn = await screen.findByRole('button', { name: /Verify Content/i });
    fireEvent.click(verifyBtn);

    await waitFor(() => {
      expect(screen.getByTestId('verification-report-panel')).toBeInTheDocument();
      expect(screen.getByText(/Score: 73\/100/i)).toBeInTheDocument();
      expect(screen.getByText(/Attention Is All You Need/i)).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /Ask Co-Pilot to Fix Issues/i })).toBeInTheDocument();
    });
  });

  it('blocks javascript: verified_url XSS, rolls back failed chat turns, and ignores stale localStorage for new sessions', async () => {
    localStorage.setItem('lecturescribe_active_studio_session_research-methods', 'stale_session_old');

    global.fetch = vi.fn().mockImplementation(async (url) => {
      if (url.includes('/api/llm/available-models')) {
        return { ok: true, json: async () => mockModelsData };
      }
      if (url.includes('/verify')) {
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            overall_status: 'issues_found',
            authenticity_score: 50,
            summary: { verified_references_count: 0, unverified_references_count: 1, orphan_citations_count: 0, flagged_claims_count: 0 },
            references: [
              { raw: 'Bad Ref', title_hint: 'Bad Ref', status: 'unverified', verified_url: 'javascript:alert(1)' }
            ],
            orphan_citations: [],
            structural_issues: [],
            claims: []
          })
        };
      }
      if (url.includes('/chat')) {
        return { ok: false, status: 500, json: async () => ({ detail: 'Simulated outage' }) };
      }
      return {
        ok: true,
        json: async () => ({
          status: 'success',
          session_id: 'asgn_xss_test',
          title: 'XSS Check',
          selected_model: 'gemini-3.8-flash',
          problem_statement: 'Test',
          chat_history: [],
          draft_markdown: '# Draft\n\nBody text.',
          citations: [],
          studio_status: 'drafting'
        })
      };
    });

    // 1. initialSessionId="new" must NOT restore stale_session_old from localStorage
    const { unmount } = render(
      <AssignmentStudio
        courseName="Research Methods"
        initialSessionId="new"
        onClose={vi.fn()}
        currentTheme={mockTheme}
      />
    );
    expect(screen.getByText(/Co-Create Grounded Assignment/i)).toBeInTheDocument();
    unmount();

    // 2. Render active session, verify javascript: URL is not rendered as an anchor, and chat rollback works
    render(
      <AssignmentStudio
        courseName="Research Methods"
        initialSessionId="asgn_xss_test"
        onClose={vi.fn()}
        currentTheme={mockTheme}
      />
    );

    const verifyBtn = await screen.findByRole('button', { name: /Verify Content/i });
    fireEvent.click(verifyBtn);
    await waitFor(() => {
      expect(screen.getByText(/Bad Ref/i)).toBeInTheDocument();
    });
    expect(document.querySelector('a[href^="javascript:"]')).toBeNull();

    // 3. Send a chat message that fails -> optimistic bubble rolled back & input restored
    const chatBox = screen.getByPlaceholderText(/Ask Co-Pilot to refine/i);
    fireEvent.change(chatBox, { target: { value: 'Please expand section 2' } });
    fireEvent.click(screen.getByRole('button', { name: /Send message to Studio Co-Pilot/i }));

    await waitFor(() => {
      expect(screen.getByText(/Simulated outage/i)).toBeInTheDocument();
      expect(chatBox.value).toBe('Please expand section 2');
    });
  });

  it('supports full-page preview toggle (and Esc exit) plus per-message IDs and copy buttons for user and AI', async () => {
    const writeTextMock = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText: writeTextMock },
      configurable: true
    });

    global.fetch = vi.fn().mockImplementation(async (url) => {
      if (url.includes('/api/llm/available-models')) {
        return { ok: true, json: async () => mockModelsData };
      }
      return {
        ok: true,
        json: async () => ({
          status: 'success',
          session_id: 'asgn_fullpage_copy',
          title: 'Speech & NLP Essay',
          selected_model: 'gemini-3.8-flash',
          problem_statement: 'Compare HMM and Transformer ASR.',
          chat_history: [
            { message_id: 'msg_u1111111', role: 'user', content: 'Compare HMM and Transformer ASR.' },
            { message_id: 'msg_a2222222', role: 'assistant', content: 'Here is a proposed outline for your ASR study.' }
          ],
          draft_markdown: '# Speech & NLP Essay\n\nDetailed comparison.',
          citations: [],
          studio_status: 'drafting'
        })
      };
    });

    render(
      <AssignmentStudio
        courseName="Speech and NLP"
        initialSessionId="asgn_fullpage_copy"
        onClose={vi.fn()}
        currentTheme={mockTheme}
      />
    );

    // 1. Both user and AI messages show message IDs and copy buttons
    const idBadges = await screen.findAllByTestId('chat-message-id');
    expect(idBadges).toHaveLength(2);
    expect(idBadges[0]).toHaveTextContent('#1 · msg_u1111111');
    expect(idBadges[1]).toHaveTextContent('#2 · msg_a2222222');

    // Click copy on user message and AI message
    fireEvent.click(screen.getByRole('button', { name: /Copy user message 1/i }));
    expect(writeTextMock).toHaveBeenCalledWith('Compare HMM and Transformer ASR.');

    fireEvent.click(screen.getByRole('button', { name: /Copy AI message 2/i }));
    expect(writeTextMock).toHaveBeenCalledWith('Here is a proposed outline for your ASR study.');

    // Click ID badge copies the message ID
    fireEvent.click(idBadges[1]);
    expect(writeTextMock).toHaveBeenCalledWith('msg_a2222222');

    // 2. Toggle Full Page Preview -> chat pane hides; Escape restores split view
    expect(screen.getByTestId('studio-chat-pane')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Toggle full-page preview/i }));
    expect(screen.queryByTestId('studio-chat-pane')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Toggle full-page preview/i })).toHaveTextContent(/Exit Full Page/i);

    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => {
      expect(screen.getByTestId('studio-chat-pane')).toBeInTheDocument();
    });
  });

  it('appends delta user_message and assistant_message even when chat_history array is omitted', async () => {
    global.fetch = vi.fn().mockImplementation(async (url) => {
      if (url.includes('/api/llm/available-models')) {
        return { ok: true, json: async () => mockModelsData };
      }
      if (url.includes('/chat')) {
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            reply: 'Delta reply content',
            user_message: { message_id: 'msg_u99', role: 'user', content: 'Delta question?' },
            assistant_message: { message_id: 'msg_a99', role: 'assistant', content: 'Delta reply content', response_time_ms: 42 }
          })
        };
      }
      return {
        ok: true,
        json: async () => ({
          status: 'success',
          session_id: 'asgn_delta_test',
          title: 'Delta Test',
          selected_model: 'gemini-3.8-flash',
          problem_statement: 'Initial prompt',
          chat_history: [{ message_id: 'msg_init1', role: 'assistant', content: 'Welcome!' }],
          draft_markdown: '# Draft\n\nExisting text.',
          citations: [],
          studio_status: 'drafting'
        })
      };
    });

    render(
      <AssignmentStudio
        courseName="Speech and NLP"
        initialSessionId="asgn_delta_test"
        onClose={vi.fn()}
        currentTheme={mockTheme}
      />
    );

    const chatBox = await screen.findByPlaceholderText(/Ask Co-Pilot to refine/i);
    fireEvent.change(chatBox, { target: { value: 'Delta question?' } });
    fireEvent.click(screen.getByRole('button', { name: /Send message to Studio Co-Pilot/i }));

    await waitFor(() => {
      expect(screen.getByText('Delta reply content')).toBeInTheDocument();
      expect(screen.getByText('#2 · msg_u99')).toBeInTheDocument();
      expect(screen.getByText('#3 · msg_a99')).toBeInTheDocument();
    });
  });
});
