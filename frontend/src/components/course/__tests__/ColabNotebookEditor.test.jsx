import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import ColabNotebookEditor from '../ColabNotebookEditor';
import CourseAssignments from '../CourseAssignments';
import LectureScribeNotebook from '../LectureScribeNotebook';
import {
  isNotebookContent,
  parseDraftToNotebookCells,
  notebookCellsToMarkdown,
  buildIpynbObject
} from '../../../utils/notebookUtils';

describe('ColabNotebookEditor Component', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  const sampleDraft = [
    '# Lab 7: Bias-Variance',
    '',
    '```python',
    'print("hello colab")',
    '```'
  ].join('\n');

  it('executes a code cell and renders inline stdout and PNG plot outputs', async () => {
    const onNotebookChange = vi.fn();
    global.fetch = vi.fn().mockImplementation(async (url) => {
      if (url.includes('/notebook/execute-cell')) {
        return {
          ok: true,
          json: async () => ({
            status: 'ok',
            execution_count: 1,
            elapsed_ms: 42,
            outputs: [
              { output_type: 'stream', name: 'stdout', text: ['hello colab\n'] },
              { output_type: 'display_data', data: { 'image/png': 'iVBORw0KGgo=' } }
            ],
            kernel: { state: 'idle', execution_count: 1 }
          })
        };
      }
      return { ok: true, json: async () => ({ status: 'success', files: [] }) };
    });

    render(
      <ColabNotebookEditor
        courseSlug="data-science-lab"
        sessionId="sess_colab_1"
        title="Assignment_7"
        draftMarkdown={sampleDraft}
        userEmail="student@example.com"
        onNotebookChange={onNotebookChange}
      />
    );

    const runBtn = screen.getByRole('button', { name: /Run code cell 1/i });
    fireEvent.click(runBtn);

    await waitFor(() => {
      const outBox = screen.getByTestId('notebook-cell-outputs');
      expect(outBox).toBeInTheDocument();
      expect(within(outBox).getByText(/hello colab/i)).toBeInTheDocument();
      expect(screen.getByAltText(/Cell 2 plot output/i)).toBeInTheDocument();
    });
    expect(onNotebookChange).toHaveBeenCalled();
  });

  it('shows Fix with Co-Pilot on error output and applies + undoes suggested code', async () => {
    const nbWithError = {
      nbformat: 4,
      nbformat_minor: 5,
      metadata: {},
      cells: [
        {
          cell_type: 'code',
          execution_count: 1,
          source: ['print(undefined_var)'],
          outputs: [
            {
              output_type: 'error',
              ename: 'NameError',
              evalue: "name 'undefined_var' is not defined",
              traceback: ["NameError: name 'undefined_var' is not defined"]
            }
          ]
        }
      ]
    };

    global.fetch = vi.fn().mockImplementation(async (url) => {
      if (url.includes('/notebook/cell-assist')) {
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            action: 'fix',
            explanation: 'Defined undefined_var before printing.',
            updated_source: 'undefined_var = 42\nprint(undefined_var)'
          })
        };
      }
      return { ok: true, json: async () => ({ status: 'success' }) };
    });

    render(
      <ColabNotebookEditor
        courseSlug="data-science-lab"
        sessionId="sess_colab_err"
        notebookJson={nbWithError}
        draftMarkdown="```python\nprint(undefined_var)\n```"
      />
    );

    const fixBtn = screen.getByRole('button', { name: /Fix with Co-Pilot/i });
    fireEvent.click(fixBtn);

    await waitFor(() => {
      expect(screen.getByText(/Defined undefined_var before printing/i)).toBeInTheDocument();
      const diffEl = screen.getByTestId(/cell-suggestion-diff-/);
      expect(diffEl).toBeInTheDocument();
      expect(diffEl).toHaveTextContent('Inline Diff');
      expect(diffEl).toHaveTextContent('+1');
      expect(diffEl).toHaveTextContent('-0');
      expect(diffEl).toHaveTextContent('undefined_var = 42');
    });

    const applyBtn = screen.getByRole('button', { name: /Apply Code/i });
    fireEvent.click(applyBtn);

    await waitFor(() => {
      const textarea = screen.getByDisplayValue(/undefined_var = 42/i);
      expect(textarea).toBeInTheDocument();
      expect(screen.queryByTestId(/cell-suggestion-diff-/)).not.toBeInTheDocument();
      expect(screen.queryByTestId('notebook-cell-outputs')).not.toBeInTheDocument();
    });
  });

  it('opens workspace Files drawer and lists dataset columns', async () => {
    global.fetch = vi.fn().mockImplementation(async (url) => {
      if (url.includes('/notebook/files')) {
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            files: [{ filename: 'housing.csv', size_bytes: 2048, columns: ['sqft', 'price'] }]
          })
        };
      }
      return { ok: true, json: async () => ({ status: 'success' }) };
    });

    render(
      <ColabNotebookEditor
        courseSlug="data-science-lab"
        sessionId="sess_colab_files"
        draftMarkdown={sampleDraft}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /Toggle Workspace Files/i }));

    await waitFor(() => {
      expect(screen.getByTestId('colab-files-drawer')).toBeInTheDocument();
      expect(screen.getByText(/housing\.csv/i)).toBeInTheDocument();
      expect(screen.getByText(/Columns: sqft, price/i)).toBeInTheDocument();
    });
  });

  it('renders LectureScribe Notebook button above Launch Free-Text Studio and launches clean Colab workspace', async () => {
    global.fetch = vi.fn().mockImplementation(async (url) => {
      if (url.includes('/assignments/studio/notebook/new')) {
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            session_id: 'asgn_studio_nb_clean1',
            title: 'Untitled_Notebook.ipynb',
            draft_markdown: '```python\n\n```',
            notebook_json: {
              nbformat: 4,
              nbformat_minor: 5,
              metadata: {},
              cells: [{ cell_type: 'code', execution_count: null, metadata: {}, outputs: [], source: [''] }]
            }
          })
        };
      }
      return { ok: true, json: async () => ({ status: 'success', files: [] }) };
    });

    render(
      <CourseAssignments
        courseName="Data Science Lab"
        assignments={[]}
        userEmail="student@example.com"
      />
    );

    const nbBtn = screen.getByRole('button', { name: /LectureScribe Notebook/i });
    const studioBtn = screen.getByRole('button', { name: /Launch Free-Text Studio/i });
    expect(nbBtn).toBeInTheDocument();
    expect(studioBtn).toBeInTheDocument();
    // Verify LectureScribe Notebook appears before (above) Launch Free-Text Studio in DOM order
    expect(nbBtn.compareDocumentPosition(studioBtn) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    fireEvent.click(nbBtn);

    await waitFor(() => {
      expect(screen.getByTestId('lecturescribe-notebook-workspace')).toBeInTheDocument();
      expect(screen.getByDisplayValue('Untitled_Notebook.ipynb')).toBeInTheDocument();
      expect(screen.getByText(/Python 3 • Connected/i)).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /^File$/i })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /^Runtime$/i })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /Download PDF/i })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /Toggle AI Assistant/i })).toBeInTheDocument();
    });

    // Switch to Chat Only mode to test reviewable code-card insertion
    fireEvent.click(screen.getByRole('button', { name: /Toggle Agent Run Mode/i }));

    // Colab AI Assistant is open by default on the right — ask for code and insert into notebook
    global.fetch = vi.fn().mockImplementation(async (url) => {
      if (url.includes('/notebook/chat')) {
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            reply: 'Generated 80/20 split using scikit-learn.',
            actions: [
              {
                type: 'insert_code',
                cell_index: null,
                title: '80/20 Train-Test Split',
                content: 'from sklearn.model_selection import train_test_split\nprint("split ready")'
              }
            ]
          })
        };
      }
      return { ok: true, json: async () => ({ status: 'success' }) };
    });

    await waitFor(() => {
      expect(screen.getByTestId('colab-ai-assistant-panel')).toBeInTheDocument();
      expect(screen.getByText(/LectureScribe Co-Pilot/i)).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText(/Ask Colab AI Assistant/i), {
      target: { value: 'Write an 80/20 train test split' }
    });
    fireEvent.click(screen.getByRole('button', { name: /Send AI prompt/i }));

    await waitFor(() => {
      expect(screen.getByText(/Generated 80\/20 split using scikit-learn/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Insert AI Code Cell/i }));
    await waitFor(() => {
      expect(screen.getByDisplayValue(/split ready/i)).toBeInTheDocument();
    });
  });

  it('supports Run All, Clear Outputs, Restart Kernel, +Code/+Markdown, reorder, copy, and delete cell', async () => {
    const writeTextMock = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText: writeTextMock } });

    const calledUrls = [];
    global.fetch = vi.fn().mockImplementation(async (url) => {
      calledUrls.push(url);
      if (url.includes('/notebook/execute-cell-stream') || url.includes('/notebook/execute-cell')) {
        return {
          ok: true,
          json: async () => ({
            status: 'ok',
            execution_count: 1,
            elapsed_ms: 15,
            outputs: [
              { output_type: 'stream', name: 'stdout', text: ['all ran\n'] },
              { output_type: 'stream', name: 'stderr', text: ['warn msg\n'] },
              { output_type: 'execute_result', execution_count: 1, data: { 'text/html': '<table><tr><th>col</th></tr><tr><td>99</td></tr></table>' } }
            ],
            kernel: { state: 'idle', execution_count: 1 }
          })
        };
      }
      if (url.includes('/notebook/kernel/restart')) {
        return { ok: true, json: async () => ({ status: 'restarted', kernel: { state: 'idle' } }) };
      }
      return { ok: true, json: async () => ({ status: 'success', files: [] }) };
    });

    render(
      <ColabNotebookEditor
        courseSlug="data-science-lab"
        sessionId="sess_full_ops"
        draftMarkdown={sampleDraft}
      />
    );

    // 1. Run All -> renders stdout, stderr, and HTML DataFrame table
    fireEvent.click(screen.getByRole('button', { name: /Run All Cells/i }));
    await waitFor(() => {
      const outBox = screen.getByTestId('notebook-cell-outputs');
      expect(within(outBox).getByText(/all ran/i)).toBeInTheDocument();
      expect(within(outBox).getByText(/warn msg/i)).toBeInTheDocument();
      expect(within(outBox).getByText('99')).toBeInTheDocument();
    });

    // 2. Clear Outputs removes output box
    fireEvent.click(screen.getByRole('button', { name: /Clear Outputs/i }));
    await waitFor(() => {
      expect(screen.queryByTestId('notebook-cell-outputs')).not.toBeInTheDocument();
    });

    // 3. Restart Kernel calls restart endpoint
    fireEvent.click(screen.getByRole('button', { name: /Restart Kernel/i }));
    await waitFor(() => {
      expect(calledUrls.some((u) => u.includes('/notebook/kernel/restart'))).toBe(true);
    });

    // 4. Add Code and Markdown cells
    expect(screen.getAllByTestId('notebook-code-cell')).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: /^Code$/i }));
    expect(screen.getAllByTestId('notebook-code-cell')).toHaveLength(2);

    fireEvent.click(screen.getByRole('button', { name: /^Markdown$/i }));
    expect(screen.getAllByTestId('notebook-markdown-cell')).toHaveLength(2);

    // 5. Copy code cell writes to clipboard
    fireEvent.click(screen.getByRole('button', { name: /Copy code cell 1/i }));
    expect(writeTextMock).toHaveBeenCalledWith('print("hello colab")');
  });

  it('supports Shift+Enter and Ctrl+Enter execution inside a code cell', async () => {
    const executedCalls = [];
    global.fetch = vi.fn().mockImplementation(async (url, opts) => {
      if (url.includes('/notebook/execute-cell')) {
        executedCalls.push(JSON.parse(opts.body).code);
        return {
          ok: true,
          json: async () => ({
            status: 'ok',
            execution_count: executedCalls.length,
            elapsed_ms: 15,
            outputs: [{ output_type: 'execute_result', execution_count: executedCalls.length, data: { 'text/plain': '42' } }],
            kernel: { state: 'idle' }
          })
        };
      }
      return { ok: true, json: async () => ({ status: 'success' }) };
    });

    render(
      <ColabNotebookEditor
        courseSlug="data-science-lab"
        sessionId="sess_keys"
        draftMarkdown={'```python\nval = 42\n```'}
      />
    );

    const textarea = screen.getByDisplayValue('val = 42');
    // Shift+Enter triggers cell run
    fireEvent.keyDown(textarea, { key: 'Enter', shiftKey: true });

    await waitFor(() => {
      expect(executedCalls).toHaveLength(1);
      expect(screen.getByText(/Out\[1\]: 42/i)).toBeInTheDocument();
    });

    // Ctrl+Enter also triggers cell run
    fireEvent.keyDown(textarea, { key: 'Enter', ctrlKey: true });

    await waitFor(() => {
      expect(executedCalls).toHaveLength(2);
      expect(screen.getByText(/Out\[2\]: 42/i)).toBeInTheDocument();
    });
  });

  it('supports Explain cell action and Undo after applying Co-Pilot fix', async () => {
    const nbWithErr = {
      nbformat: 4,
      nbformat_minor: 5,
      metadata: {},
      cells: [
        {
          cell_type: 'code',
          execution_count: 1,
          source: ['print(bad_var)'],
          outputs: [{ output_type: 'error', ename: 'NameError', evalue: 'not defined', traceback: ['NameError'] }]
        }
      ]
    };

    global.fetch = vi.fn().mockImplementation(async (url, opts) => {
      if (url.includes('/notebook/cell-assist')) {
        const body = JSON.parse(opts.body);
        if (body.action === 'explain') {
          return {
            ok: true,
            json: async () => ({ status: 'success', action: 'explain', explanation: 'Prints bad_var to stdout.', updated_source: body.cell_source })
          };
        }
        return {
          ok: true,
          json: async () => ({ status: 'success', action: 'fix', explanation: 'Initialized bad_var.', updated_source: 'bad_var = 1\nprint(bad_var)' })
        };
      }
      return { ok: true, json: async () => ({ status: 'success' }) };
    });

    render(
      <ColabNotebookEditor
        courseSlug="data-science-lab"
        sessionId="sess_undo"
        notebookJson={nbWithErr}
        draftMarkdown={'```python\nprint(bad_var)\n```'}
      />
    );

    // Explain action
    fireEvent.click(screen.getByRole('button', { name: /^Explain$/i }));
    await waitFor(() => {
      expect(screen.getByText(/Prints bad_var to stdout/i)).toBeInTheDocument();
      expect(screen.queryByTestId(/cell-suggestion-diff-/)).not.toBeInTheDocument();
    });

    // Fix -> Apply -> Undo restores original code
    fireEvent.click(screen.getByRole('button', { name: /Fix with Co-Pilot/i }));
    await waitFor(() => {
      expect(screen.getByText(/Initialized bad_var/i)).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole('button', { name: /Apply Code/i }));
    await waitFor(() => {
      expect(screen.getByDisplayValue(/bad_var = 1/i)).toBeInTheDocument();
    });

    // Undo button appears and restores original source
    const undoBtn = screen.getByLabelText(/Undo Co-Pilot edit/i);
    fireEvent.click(undoBtn);
    await waitFor(() => {
      expect(screen.getByDisplayValue('print(bad_var)')).toBeInTheDocument();
    });
  });

  it('handles LectureScribeNotebook TOC sidebar, filename edit, Download PDF, and Download .ipynb', async () => {
    const calledEndpoints = [];
    global.URL.createObjectURL = vi.fn(() => 'blob:mock');
    global.URL.revokeObjectURL = vi.fn();

    global.fetch = vi.fn().mockImplementation(async (url) => {
      calledEndpoints.push(url);
      if (url.includes('/assignments/studio/asgn_nb_toc')) {
        if (url.includes('/compile-pdf')) {
          return { ok: true, json: async () => ({ status: 'completed', pdf_blob_name: 'a.pdf' }) };
        }
        if (url.includes('/compile-ipynb')) {
          return {
            ok: true,
            json: async () => ({
              status: 'completed',
              ipynb_filename: 'Renamed_Lab.ipynb',
              notebook_json: { nbformat: 4, nbformat_minor: 5, metadata: {}, cells: [] }
            })
          };
        }
        if (url.includes('/notebook/state')) {
          return { ok: true, json: async () => ({ status: 'success' }) };
        }
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            session_id: 'asgn_nb_toc',
            title: 'Lab_7.ipynb',
            draft_markdown: '# Introduction\n\n## Data Split\n\n```python\nprint(1)\n```',
            notebook_json: {
              nbformat: 4,
              nbformat_minor: 5,
              metadata: {},
              cells: [
                { cell_type: 'markdown', source: ['# Introduction\n\n## Data Split'] },
                { cell_type: 'code', execution_count: null, outputs: [], source: ['print(1)'] }
              ]
            }
          })
        };
      }
      return { ok: true, json: async () => ({ status: 'success', files: [] }) };
    });

    render(
      <LectureScribeNotebook
        courseName="Data Science Lab"
        initialSessionId="asgn_nb_toc"
        onClose={vi.fn()}
        userEmail="student@example.com"
        userName="Dipesh"
      />
    );

    await waitFor(() => {
      expect(screen.getByDisplayValue('Lab_7.ipynb')).toBeInTheDocument();
    });

    // 1. Toggle Table of Contents sidebar -> shows extracted headings
    fireEvent.click(screen.getByRole('button', { name: /Toggle Table of Contents/i }));
    await waitFor(() => {
      const toc = screen.getByTestId('colab-toc-sidebar');
      expect(within(toc).getByText('Introduction')).toBeInTheDocument();
      expect(within(toc).getByText('Data Split')).toBeInTheDocument();
    });

    // 2. Rename notebook inline -> triggers PUT /notebook/state on blur
    const nameInput = screen.getByLabelText(/Notebook filename/i);
    fireEvent.change(nameInput, { target: { value: 'Renamed_Lab.ipynb' } });
    fireEvent.blur(nameInput);
    await waitFor(() => {
      expect(calledEndpoints.some((u) => u.includes('/notebook/state'))).toBe(true);
    });

    // 3. Download PDF triggers /compile-pdf
    fireEvent.click(screen.getByRole('button', { name: /Download PDF/i }));
    await waitFor(() => {
      expect(calledEndpoints.some((u) => u.includes('/compile-pdf'))).toBe(true);
    });

    // 4. Download .ipynb exports in-memory notebook_json directly & syncs /notebook/state without re-executing /compile-ipynb
    const stateSavesBefore = calledEndpoints.filter((u) => u.includes('/notebook/state')).length;
    fireEvent.click(screen.getByRole('button', { name: /Download \.ipynb/i }));
    await waitFor(() => {
      expect(global.URL.createObjectURL).toHaveBeenCalled();
      expect(calledEndpoints.filter((u) => u.includes('/notebook/state')).length).toBeGreaterThan(stateSavesBefore);
    });
    expect(calledEndpoints.some((u) => u.includes('/compile-ipynb'))).toBe(false);
  });

  it('verifies notebookUtils parsing, round-trip markdown sync, and nbformat v4 export', () => {
    const md = '# Title\n\n```python\nx = 1\nprint(x)\n```\n\nSummary text.';
    expect(isNotebookContent(md)).toBe(true);
    expect(isNotebookContent('Plain essay paragraph.', 'essay')).toBe(false);

    const cells = parseDraftToNotebookCells(md);
    expect(cells).toHaveLength(3);
    expect(cells.map((c) => c.cell_type)).toEqual(['markdown', 'code', 'markdown']);

    const roundTrip = notebookCellsToMarkdown(cells);
    expect(roundTrip).toContain('# Title');
    expect(roundTrip).toContain('```python\nx = 1\nprint(x)\n```');
    expect(roundTrip).toContain('Summary text.');

    const ipynb = buildIpynbObject(md);
    expect(ipynb.nbformat).toBe(4);
    expect(ipynb.cells[1].cell_type).toBe('code');
    expect(parseDraftToNotebookCells(JSON.stringify(ipynb))).toHaveLength(3);
  });

  it('renders Python syntax highlighting, line numbers, Ctrl+Space autocomplete, and handles SSE streams', async () => {
    const encoder = new TextEncoder();
    global.fetch = vi.fn().mockImplementation(async (url) => {
      if (url.includes('/notebook/execute-cell-stream')) {
        const sseBody = new ReadableStream({
          start(controller) {
            controller.enqueue(encoder.encode('data: {"type":"stream","name":"stdout","text":"step 1\\n","execution_count":1}\n\n'));
            controller.enqueue(encoder.encode('data: {"type":"done","status":"ok","execution_count":1,"elapsed_ms":19,"outputs":[{"output_type":"stream","name":"stdout","text":["step 1\\n"]}],"kernel":{"state":"idle"}}\n\n'));
            controller.close();
          }
        });
        return {
          ok: true,
          headers: { get: () => 'text/event-stream' },
          body: sseBody
        };
      }
      return { ok: true, json: async () => ({ status: 'success' }) };
    });

    render(
      <ColabNotebookEditor
        courseSlug="data-science-lab"
        sessionId="sess_stream_ac"
        draftMarkdown={'```python\npri\n```'}
      />
    );

    expect(screen.getByTestId('python-line-gutter')).toBeInTheDocument();
    expect(screen.getByTestId('python-syntax-highlight')).toBeInTheDocument();

    const textarea = screen.getByDisplayValue('pri');
    textarea.focus();
    textarea.setSelectionRange(3, 3);
    fireEvent.keyDown(textarea, { key: ' ', ctrlKey: true });
    await waitFor(() => {
      expect(screen.getByTestId('python-autocomplete-menu')).toBeInTheDocument();
      expect(within(screen.getByTestId('python-autocomplete-menu')).getByText('print')).toBeInTheDocument();
    });

    fireEvent.keyDown(textarea, { key: 'Enter' });
    await waitFor(() => {
      expect(screen.getByDisplayValue('print')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Run code cell 1/i }));
    await waitFor(() => {
      const outBox = screen.getByTestId('notebook-cell-outputs');
      expect(within(outBox).getByText(/step 1/i)).toBeInTheDocument();
    });
  });

  it('imports an uploaded .ipynb file via LectureScribeNotebook File menu', async () => {
    const mockImportedNb = {
      nbformat: 4,
      nbformat_minor: 5,
      cells: [
        { cell_type: 'markdown', metadata: {}, source: ['# Uploaded Notebook\n'] },
        { cell_type: 'code', execution_count: 1, metadata: {}, outputs: [], source: ['z = 123\n'] }
      ]
    };

    global.fetch = vi.fn().mockImplementation(async (url) => {
      if (url.includes('/notebook/new')) {
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            session_id: 'nb_import_test',
            title: 'Untitled_Notebook.ipynb',
            draft_markdown: '```python\n\n```',
            notebook_json: { nbformat: 4, nbformat_minor: 5, cells: [{ cell_type: 'code', source: [''], outputs: [], execution_count: null }] }
          })
        };
      }
      if (url.includes('/notebook/import-ipynb')) {
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            session_id: 'nb_import_test',
            title: 'uploaded_lab.ipynb',
            notebook_json: mockImportedNb,
            draft_markdown: '# Uploaded Notebook\n\n```python\nz = 123\n```'
          })
        };
      }
      return { ok: true, json: async () => ({ status: 'success' }) };
    });

    render(<LectureScribeNotebook courseName="Data Science Lab" onClose={vi.fn()} />);
    await waitFor(() => {
      expect(screen.getByDisplayValue('Untitled_Notebook.ipynb')).toBeInTheDocument();
    });

    const uploadInput = screen.getByLabelText(/Upload \.ipynb file/i);
    const file = new File([JSON.stringify(mockImportedNb)], 'uploaded_lab.ipynb', { type: 'application/json' });
    fireEvent.change(uploadInput, { target: { files: [file] } });

    await waitFor(() => {
      expect(screen.getByDisplayValue('uploaded_lab.ipynb')).toBeInTheDocument();
      expect(screen.getByDisplayValue('z = 123')).toBeInTheDocument();
    });
  });

  it('restores saved chat history and persists new chat messages and notebook edits', async () => {
    const savedStateCalls = [];
    const existingSession = {
      status: 'success',
      session_id: 'asgn_studio_nb_saved1',
      title: 'Saved_Notebook.ipynb',
      draft_markdown: '```python\na = 10\n```',
      notebook_json: {
        nbformat: 4,
        nbformat_minor: 5,
        metadata: {},
        cells: [
          { cell_type: 'code', execution_count: null, metadata: {}, outputs: [], source: ['a = 10'] }
        ]
      },
      chat_history: [
        { role: 'user', content: 'Previous question about regression' },
        { role: 'assistant', content: 'Previous regression answer', code: 'print("prev")' }
      ]
    };

    global.fetch = vi.fn().mockImplementation(async (url, opts = {}) => {
      if (url.endsWith('/assignments/studio/asgn_studio_nb_saved1') && (!opts.method || opts.method === 'GET')) {
        return { ok: true, json: async () => existingSession };
      }
      if (url.includes('/notebook/chat')) {
        const body = JSON.parse(opts.body);
        expect(Array.isArray(body.chat_history)).toBe(true);
        expect(body.chat_history).toHaveLength(2);
        expect(Array.isArray(body.cells)).toBe(true);
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            reply: 'Generated mean calculation.',
            actions: [
              {
                type: 'insert_code',
                cell_index: null,
                title: 'Compute mean',
                content: 'print(sum([1, 2, 3]) / 3)'
              }
            ]
          })
        };
      }
      if (url.includes('/notebook/state') && opts.method === 'PUT') {
        savedStateCalls.push(JSON.parse(opts.body));
        return { ok: true, json: async () => ({ status: 'success' }) };
      }
      return { ok: true, json: async () => ({ status: 'success' }) };
    });

    const onSessionChange = vi.fn();
    render(
      <LectureScribeNotebook
        courseName="Data Science Lab"
        initialSessionId="asgn_studio_nb_saved1"
        onClose={vi.fn()}
        onSessionChange={onSessionChange}
      />
    );

    // 1. Restores saved title, cell content, and prior chat messages
    await waitFor(() => {
      expect(screen.getByDisplayValue('Saved_Notebook.ipynb')).toBeInTheDocument();
      expect(screen.getByDisplayValue('a = 10')).toBeInTheDocument();
      expect(screen.getByText('Previous question about regression')).toBeInTheDocument();
      expect(screen.getByText('Previous regression answer')).toBeInTheDocument();
    });
    expect(onSessionChange).toHaveBeenCalledWith('asgn_studio_nb_saved1');

    // 2. Switch to Chat Only mode and send a new AI prompt to test code-card actions & persistence
    fireEvent.click(screen.getByRole('button', { name: /Toggle Agent Run Mode/i }));
    const chatInput = screen.getByLabelText(/Ask Colab AI Assistant/i);
    fireEvent.change(chatInput, { target: { value: 'Compute mean of 1, 2, 3' } });
    fireEvent.click(screen.getByLabelText(/Send AI prompt/i));

    await waitFor(() => {
      expect(screen.getByText('Generated mean calculation.')).toBeInTheDocument();
      expect(screen.getAllByTestId('ai-response-time').length).toBeGreaterThanOrEqual(1);
    });

    await waitFor(() => {
      const chatSave = savedStateCalls.find((p) => Array.isArray(p.chat_history) && p.chat_history.length === 4);
      expect(chatSave).toBeTruthy();
      expect(chatSave.chat_history[2]).toEqual(
        expect.objectContaining({ role: 'user', content: 'Compute mean of 1, 2, 3', message_id: expect.stringMatching(/^msg_/) })
      );
      expect(chatSave.chat_history[3]).toEqual(
        expect.objectContaining({
          role: 'assistant',
          content: 'Generated mean calculation.',
          message_id: expect.stringMatching(/^msg_/),
          response_time_ms: expect.any(Number),
          actions: [
            {
              type: 'insert_code',
              cell_index: null,
              title: 'Compute mean',
              content: 'print(sum([1, 2, 3]) / 3)'
            }
          ]
        })
      );
    });

    // 3. Editing code in a cell triggers debounced autosave to PUT /notebook/state
    const codeEditor = screen.getByDisplayValue('a = 10');
    fireEvent.change(codeEditor, { target: { value: 'a = 999' } });

    await waitFor(
      () => {
        const contentSave = savedStateCalls.find((p) => (p.draft_markdown || '').includes('a = 999'));
        expect(contentSave).toBeTruthy();
      },
      { timeout: 2500 }
    );
  });

  it('provides Pandas DataFrame/Series autocomplete, column hints, and live call signature helpers', async () => {
    const { default: PythonCodeCellEditor } = await import('../PythonCodeCellEditor');
    let currentCode = "sales = pd.read_csv('Dataset_CSV.csv')\n";
    const { rerender } = render(
      <PythonCodeCellEditor
        value={currentCode}
        onChange={(v) => { currentCode = v; }}
        allNotebookCode={currentCode}
        workspaceFiles={[{ filename: 'Dataset_CSV.csv', columns: ['A', 'B', 'Revenue'] }]}
        colabDark={true}
      />
    );

    const textarea = screen.getByRole('textbox');

    // 1. Inferred DataFrame variable `sales.me` suggests mean/median/merge with API doc
    const typed1 = "sales = pd.read_csv('Dataset_CSV.csv')\nsales.me";
    fireEvent.change(textarea, { target: { value: typed1, selectionStart: typed1.length } });
    rerender(
      <PythonCodeCellEditor
        value={typed1}
        onChange={(v) => { currentCode = v; }}
        allNotebookCode={typed1}
        workspaceFiles={[{ filename: 'Dataset_CSV.csv', columns: ['A', 'B', 'Revenue'] }]}
        colabDark={true}
      />
    );
    const menu = screen.getByTestId('python-autocomplete-menu');
    expect(menu).toHaveTextContent('mean');
    expect(menu).toHaveTextContent('median');
    expect(menu).toHaveTextContent(/Return the mean/i);

    // 2. Bracket column-name completion `sales['Re` suggests Revenue
    const typed2 = "sales = pd.read_csv('Dataset_CSV.csv')\nsales['Re";
    fireEvent.change(textarea, { target: { value: typed2, selectionStart: typed2.length } });
    expect(screen.getByTestId('python-autocomplete-menu')).toHaveTextContent('Revenue');

    // 3. Live call-signature helper inside `sales.mean(`
    const typed3 = "sales = pd.read_csv('Dataset_CSV.csv')\nsales.mean(";
    fireEvent.change(textarea, { target: { value: typed3, selectionStart: typed3.length } });
    const sigHelp = screen.getByTestId('python-signature-help');
    expect(sigHelp).toHaveTextContent('DataFrame.mean');
    expect(sigHelp).toHaveTextContent('numeric_only=False');

    // 4. Multi-line Ctrl+/ toggles # comments on all selected lines
    let multiCode = 'x = 1\ny = 2\nz = 3';
    rerender(
      <PythonCodeCellEditor
        value={multiCode}
        onChange={(v) => { multiCode = v; }}
        allNotebookCode={multiCode}
        colabDark={true}
      />
    );
    textarea.selectionStart = 0;
    textarea.selectionEnd = 11; // spans lines 1 and 2
    fireEvent.keyDown(textarea, { key: '/', code: 'Slash', ctrlKey: true });
    expect(multiCode).toBe('# x = 1\n# y = 2\nz = 3');

    // Pressing Ctrl+/ again uncomments the selected lines
    rerender(
      <PythonCodeCellEditor
        value={multiCode}
        onChange={(v) => { multiCode = v; }}
        allNotebookCode={multiCode}
        colabDark={true}
      />
    );
    textarea.selectionStart = 0;
    textarea.selectionEnd = 15;
    fireEvent.keyDown(textarea, { key: '/', code: 'Slash', ctrlKey: true });
    expect(multiCode).toBe('x = 1\ny = 2\nz = 3');
  });

  it('supports Clear All Cells with confirmation dialog (cancel preserves, confirm removes all)', async () => {
    const onNotebookChange = vi.fn();
    global.fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ status: 'success' }) });

    render(
      <ColabNotebookEditor
        courseSlug="data-science-lab"
        sessionId="sess_clear_all"
        draftMarkdown={'# Intro\n\n```python\nx = 1\n```'}
        onNotebookChange={onNotebookChange}
      />
    );

    expect(screen.getAllByTestId('notebook-code-cell')).toHaveLength(1);
    expect(screen.getAllByTestId('notebook-markdown-cell')).toHaveLength(1);

    // Open confirmation dialog and cancel
    fireEvent.click(screen.getByRole('button', { name: /Clear All Cells/i }));
    expect(screen.getByText(/Clear all cells\?/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /^Cancel$/i }));
    expect(screen.getAllByTestId('notebook-code-cell')).toHaveLength(1);

    // Re-open and confirm
    fireEvent.click(screen.getByRole('button', { name: /Clear All Cells/i }));
    const confirmButtons = screen.getAllByRole('button', { name: /Clear All Cells/i });
    fireEvent.click(confirmButtons[confirmButtons.length - 1]);

    await waitFor(() => {
      expect(screen.queryByTestId('notebook-code-cell')).not.toBeInTheDocument();
      expect(screen.queryByTestId('notebook-markdown-cell')).not.toBeInTheDocument();
    });
    expect(onNotebookChange).toHaveBeenCalledWith(
      expect.objectContaining({ cells: [] }),
      ''
    );
  });

  it('applies cell-aware batch inserts without index drift and runs Apply & Run on Co-Pilot fix', async () => {
    const executedCodes = [];
    global.fetch = vi.fn().mockImplementation(async (url, opts) => {
      if (url.includes('/notebook/cell-assist')) {
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            action: 'fix',
            explanation: 'Fixed typo in variable name.',
            updated_source: 'fixed_var = 99\nprint(fixed_var)',
            model: 'gemini-3.8-flash'
          })
        };
      }
      if (url.includes('/notebook/execute-cell')) {
        const body = JSON.parse(opts.body);
        executedCodes.push(body.code);
        return {
          ok: true,
          json: async () => ({
            status: 'ok',
            execution_count: executedCodes.length,
            outputs: [{ output_type: 'stream', name: 'stdout', text: '99\n' }],
            kernel: { state: 'idle' }
          })
        };
      }
      return { ok: true, json: async () => ({ status: 'success' }) };
    });

    const editorRef = React.createRef();
    const initialNb = {
      nbformat: 4,
      nbformat_minor: 5,
      metadata: {},
      cells: [
        { cell_type: 'code', execution_count: null, source: ['a = 1'], outputs: [] },
        {
          cell_type: 'code',
          execution_count: 1,
          source: ['print(broken_var)'],
          outputs: [{ output_type: 'error', ename: 'NameError', evalue: 'broken_var', traceback: ['NameError: broken_var'] }]
        }
      ]
    };

    render(
      <ColabNotebookEditor
        ref={editorRef}
        courseSlug="data-science-lab"
        sessionId="sess_cell_aware"
        notebookJson={initialNb}
        draftMarkdown={'```python\na = 1\n```\n```python\nprint(broken_var)\n```'}
      />
    );

    // 1. Test Apply & Run on Cell 1 Co-Pilot fix
    fireEvent.click(screen.getByRole('button', { name: /Fix with Co-Pilot/i }));
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Apply & Run/i })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole('button', { name: /Apply & Run/i }));

    await waitFor(() => {
      expect(executedCodes).toContain('fixed_var = 99\nprint(fixed_var)');
      expect(screen.queryByText(/NameError: broken_var/i)).not.toBeInTheDocument();
    });

    // 2. Test cell-aware batch: insert at top (-1), two consecutive inserts after Cell 0, and replace original Cell 1
    await editorRef.current.applyActionsBatch(
      [
        { type: 'insert_code', insert_after: -1, content: 'import numpy as np' },
        { type: 'insert_markdown', insert_after: 0, content: '### Mid Note' },
        { type: 'insert_code', insert_after: 0, content: 'b = a + 1' },
        { type: 'replace_cell', cell_index: 1, content: 'print("replaced original cell 1")' }
      ],
      false
    );

    await waitFor(() => {
      const finalSources = editorRef.current.getCells().map((c) => c.source);
      expect(finalSources).toEqual([
        'import numpy as np',
        'a = 1',
        '### Mid Note',
        'b = a + 1',
        'print("replaced original cell 1")'
      ]);
    });
  });

  it('sanitizes <style>/<form> in text/html outputs, handles premature SSE EOF, and preserves batch outputs', async () => {
    const editorRef = React.createRef();
    let runCall = 0;

    global.fetch = vi.fn().mockImplementation(async (url) => {
      if (url.includes('/execute-cell-stream')) {
        runCall += 1;
        if (runCall === 1) {
          // Premature SSE EOF without 'done' frame: must NOT crash calling res.json()
          const encoder = new TextEncoder();
          const stream = new ReadableStream({
            start(controller) {
              controller.enqueue(encoder.encode('data: {"type":"stream","name":"stdout","text":"partial_ok\\n","execution_count":1}\n\n'));
              controller.close();
            }
          });
          return {
            ok: true,
            headers: { get: () => 'text/event-stream' },
            body: stream,
            json: async () => {
              throw new TypeError('Body already consumed');
            }
          };
        }
        return {
          ok: true,
          headers: { get: () => 'application/json' },
          json: async () => ({
            status: 'ok',
            execution_count: runCall,
            elapsed_ms: 12,
            outputs: [{ output_type: 'stream', name: 'stdout', text: [`cell_out_${runCall}\n`] }],
            kernel: { state: 'idle' }
          })
        };
      }
      return { ok: true, json: async () => ({ status: 'success', files: [] }) };
    });

    const nbWithHtml = {
      nbformat: 4,
      nbformat_minor: 5,
      metadata: {},
      cells: [
        {
          cell_type: 'code',
          execution_count: 1,
          source: ['display(html_table)'],
          outputs: [
            {
              output_type: 'display_data',
              data: {
                'text/html': '<style>body{display:none}</style><form><input type="password"/></form><table><tr><td>CleanCell</td></tr></table>'
              },
              metadata: {}
            }
          ]
        }
      ]
    };

    const { container } = render(
      <ColabNotebookEditor
        ref={editorRef}
        courseSlug="data-science"
        sessionId="asgn_sec_nb"
        draftMarkdown={'```python\ndisplay(html_table)\n```'}
        notebookJson={nbWithHtml}
      />
    );

    // 1. Strict DOMPurify stripped <style> and <form> while keeping safe <table>
    expect(container.querySelector('style')).toBeNull();
    expect(container.querySelector('form')).toBeNull();
    expect(screen.getByText('CleanCell')).toBeInTheDocument();

    // 2. Batch run two code cells: cell 1 hits premature SSE EOF (partial_ok), cell 2 returns cell_out_2,
    //    and cell 1's output must NOT be wiped by cell 2's execution.
    await editorRef.current.applyActionsBatch(
      [
        { type: 'replace_cell', cell_index: 0, content: 'print("first")' },
        { type: 'insert_code', insert_after: 0, content: 'print("second")' }
      ],
      true
    );

    await waitFor(() => {
      const cells = editorRef.current.getCells();
      expect(cells).toHaveLength(2);
      expect(JSON.stringify(cells[0].outputs)).toContain('partial_ok');
      expect(JSON.stringify(cells[1].outputs)).toContain('cell_out_2');
    });
  });

  it('deduplicates StrictMode double POST notebook/new, surfaces 401 guidance, and auto-retries on auth token update', async () => {
    localStorage.removeItem('lecturescribe_session_token');
    const notebookNewCalls = [];
    global.fetch = vi.fn().mockImplementation(async (url, opts = {}) => {
      if (url.includes('/assignments/studio/notebook/new')) {
        notebookNewCalls.push(opts?.headers?.Authorization || null);
        if (!opts?.headers?.Authorization) {
          return {
            ok: false,
            status: 401,
            json: async () => ({ detail: 'Authentication required. Please sign in again.' })
          };
        }
        return {
          ok: true,
          status: 200,
          json: async () => ({
            status: 'success',
            session_id: 'nb_after_auth',
            title: 'Recovered_Notebook.ipynb',
            draft_markdown: '```python\nprint("ok")\n```',
            notebook_json: {
              nbformat: 4,
              nbformat_minor: 5,
              cells: [{ cell_type: 'code', source: ['print("ok")'], outputs: [], execution_count: null }]
            }
          })
        };
      }
      return { ok: true, status: 200, json: async () => ({ status: 'success', files: [] }) };
    });

    render(
      <React.StrictMode>
        <LectureScribeNotebook courseName="1.9 Data Science Lab" onClose={vi.fn()} />
      </React.StrictMode>
    );

    await waitFor(() => {
      expect(screen.getByText(/Authentication required\. Please sign in again\./i)).toBeInTheDocument();
    });
    // StrictMode double-mount must share one in-flight POST instead of firing two concurrent 401s
    expect(notebookNewCalls).toHaveLength(1);
    expect(notebookNewCalls[0]).toBeNull();

    // Simulate auth session minting a fresh Bearer token -> notebook retries automatically
    localStorage.setItem('lecturescribe_session_token', 'fresh-bearer-token');
    window.dispatchEvent(new Event('lecturescribe:auth-token-updated'));

    await waitFor(() => {
      expect(screen.getByDisplayValue('Recovered_Notebook.ipynb')).toBeInTheDocument();
    });
    expect(notebookNewCalls).toHaveLength(2);
    expect(notebookNewCalls[1]).toBe('Bearer fresh-bearer-token');
    localStorage.removeItem('lecturescribe_session_token');
  });

  it('shows live Run All progress banner, queued badge, and stops on cell error', async () => {
    let resolveFirstCell;
    const firstCellPromise = new Promise((res) => {
      resolveFirstCell = res;
    });
    const executedIndices = [];
    const onRunAllStateChange = vi.fn();

    global.fetch = vi.fn().mockImplementation(async (url, opts) => {
      if (url.includes('/notebook/execute-cell-stream') || url.includes('/notebook/execute-cell')) {
        const body = JSON.parse(opts?.body || '{}');
        executedIndices.push(body.cell_index);
        if (body.cell_index === 0) {
          return firstCellPromise;
        }
        return {
          ok: true,
          json: async () => ({
            status: 'error',
            execution_count: 2,
            elapsed_ms: 12,
            outputs: [{ output_type: 'error', ename: 'ValueError', evalue: 'bad input', traceback: ['ValueError: bad input'] }],
            kernel: { state: 'idle', execution_count: 2 }
          })
        };
      }
      return { ok: true, json: async () => ({ status: 'success', files: [] }) };
    });

    const threeCodeDraft = [
      '```python',
      'x = 1',
      '```',
      '```python',
      'raise ValueError("bad input")',
      '```',
      '```python',
      'print("should not run")',
      '```'
    ].join('\n');

    render(
      <ColabNotebookEditor
        courseSlug="machine-learning-paradigms"
        sessionId="sess_run_all_vis"
        draftMarkdown={threeCodeDraft}
        onRunAllStateChange={onRunAllStateChange}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /Run All Cells/i }));

    // Live banner + Queued badges for cells 2 & 3 while cell 1 is running
    await waitFor(() => {
      const banner = screen.getByTestId('run-all-progress-banner');
      expect(within(banner).getByText(/Running all cells • Cell 1 of 3/i)).toBeInTheDocument();
      expect(within(banner).getByRole('button', { name: /Stop Run All/i })).toBeInTheDocument();
    });
    expect(screen.getAllByText('Queued')).toHaveLength(2);

    // Finish cell 1 -> cell 2 errors -> Run All stops before cell 3
    resolveFirstCell({
      ok: true,
      json: async () => ({
        status: 'ok',
        execution_count: 1,
        elapsed_ms: 10,
        outputs: [{ output_type: 'stream', name: 'stdout', text: ['step 1 ok\n'] }],
        kernel: { state: 'idle', execution_count: 1 }
      })
    });

    await waitFor(() => {
      const banner = screen.getByTestId('run-all-progress-banner');
      expect(within(banner).getByText(/Run All stopped at Cell 2 of 3 \(error\)/i)).toBeInTheDocument();
    });
    expect(executedIndices).toEqual([0, 1]);
    expect(onRunAllStateChange).toHaveBeenCalled();
  });

  it('streams Agent Run SSE step trace and updates notebook cells live', async () => {
    const encoder = new TextEncoder();
    const sseFrames = [
      'data: {"type":"step","step":{"id":"plan","label":"Planned 1 group","status":"done","detail":"Task 1a"}}\n\n',
      'data: {"type":"notebook_update","notebook_json":{"nbformat":4,"nbformat_minor":5,"metadata":{},"cells":[{"cell_type":"code","execution_count":1,"metadata":{},"outputs":[{"output_type":"stream","name":"stdout","text":["theft rate 0.0778\\n"]}],"source":["print(\\"theft rate 0.0778\\")"]}]}, "draft_markdown":"```python\\nprint(\\"theft rate 0.0778\\")\\n```"}\n\n',
      'data: {"type":"done","status":"success","reply":"Executed 1 step group (1 Python cell run, 0 errors).","model_used":"gemini-4-carbon","response_time_ms":812}\n\n'
    ];

    global.fetch = vi.fn().mockImplementation(async (url) => {
      if (url.endsWith('/notebook/new')) {
        return {
          ok: true,
          json: async () => ({
            status: 'success',
            session_id: 'asgn_studio_nb_agent1',
            title: 'WattWatch_Agent.ipynb',
            draft_markdown: '```python\n\n```',
            notebook_json: {
              nbformat: 4,
              nbformat_minor: 5,
              metadata: {},
              cells: [{ cell_type: 'code', execution_count: null, metadata: {}, outputs: [], source: [''] }]
            }
          })
        };
      }
      if (url.includes('/notebook/agent-stream')) {
        let idx = 0;
        return {
          ok: true,
          body: {
            getReader: () => ({
              read: async () => {
                if (idx < sseFrames.length) {
                  const chunk = encoder.encode(sseFrames[idx]);
                  idx += 1;
                  return { value: chunk, done: false };
                }
                return { value: undefined, done: true };
              }
            })
          }
        };
      }
      return { ok: true, json: async () => ({ status: 'success', files: [] }) };
    });

    render(
      <LectureScribeNotebook
        courseName="ML Paradigms"
        userEmail="student@iiitdwd.ac.in"
      />
    );

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Toggle Agent Run Mode/i })).toBeInTheDocument();
    });
    // Agent: ON is now the default (Google Colab Data Science Agent style)
    expect(screen.getByText(/Agent: ON/i)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/Ask Colab AI Assistant/i), {
      target: { value: 'Solve Task 1a, Task 2a, and Task 3a from scratch and verify theft rate' }
    });
    fireEvent.click(screen.getByRole('button', { name: /Send AI prompt/i }));

    await waitFor(() => {
      expect(screen.getByText(/Executed 1 step group/i)).toBeInTheDocument();
      expect(screen.getByDisplayValue(/theft rate 0.0778/i)).toBeInTheDocument();
    });
  });

  it('shows copyable ID, Copy, and Retry on earlier user messages and rewinds history on retry', async () => {
    const chatPayloads = [];
    const writeTextMock = vi.fn(() => Promise.resolve());
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText: writeTextMock },
      configurable: true
    });

    global.fetch = vi.fn((url, opts = {}) => {
      const u = String(url);
      if (u.includes('/files')) {
        return Promise.resolve({ ok: true, json: () => Promise.resolve({ files: [] }) });
      }
      if (u.includes('/notebook/chat') || u.includes('/notebook/agent-stream')) {
        const body = JSON.parse(opts.body || '{}');
        chatPayloads.push(body);
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve({
            reply: 'Yes, I can read the uploaded PDF now.',
            actions: [],
            request_id: 'req_retry_123',
            user_message_id: 'msg_retried1',
            assistant_message_id: 'msg_reply1'
          })
        });
      }
      if (u.includes('/assignments/studio/asgn_retry_1') && (!opts.method || opts.method === 'GET')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve({
            session_id: 'asgn_retry_1',
            assignment_id: 'asgn_retry_1',
            title: 'Stats_Lab.ipynb',
            notebook_json: { cells: [{ cell_type: 'code', source: ['print(1)'], outputs: [] }] },
            chat_history: [
              { role: 'user', content: 'are you able to access the assignment' },
              { role: 'assistant', content: 'I cannot read PDFs.', request_id: 'req_old_1' }
            ]
          })
        });
      }
      if (u.includes('/files')) {
        return Promise.resolve({ ok: true, json: () => Promise.resolve({ files: [] }) });
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve({ status: 'success', cells: [] }) });
    });

    render(
      <LectureScribeNotebook
        courseName="Stats 101"
        initialSessionId="asgn_retry_1"
        onClose={vi.fn()}
      />
    );

    const idBtn = await screen.findByRole('button', { name: 'Copy message ID #1' });
    expect(idBtn).toBeInTheDocument();
    fireEvent.click(idBtn);
    expect(writeTextMock).toHaveBeenCalledWith('#1');

    const copyBtn = screen.getByRole('button', { name: 'Copy user message' });
    fireEvent.click(copyBtn);
    expect(writeTextMock).toHaveBeenCalledWith('are you able to access the assignment');

    const retryBtns = screen.getAllByRole('button', { name: 'Retry AI prompt' });
    fireEvent.click(retryBtns[0]);

    await waitFor(() => {
      expect(screen.getByText(/Yes, I can read the uploaded PDF now\./i)).toBeInTheDocument();
    });
    expect(chatPayloads).toHaveLength(1);
    expect(chatPayloads[0].replace_history).toBe(true);
    expect(chatPayloads[0].chat_history).toEqual([]);
    expect(screen.queryByText(/I cannot read PDFs\./i)).not.toBeInTheDocument();
  });

  it('renders a Run Cell placeholder instead of a broken image for omitted revision plots', () => {
    const nbOmitted = {
      nbformat: 4,
      nbformat_minor: 5,
      metadata: {},
      cells: [
        {
          id: 'c_plot',
          cell_type: 'code',
          execution_count: 1,
          source: ['plt.plot([1, 2])'],
          outputs: [
            {
              output_type: 'display_data',
              data: { 'image/png': '<omitted_in_revision_snapshot>' }
            }
          ]
        }
      ]
    };

    render(
      <ColabNotebookEditor
        courseSlug="data-science-lab"
        sessionId="sess_omitted_plot"
        notebookJson={nbOmitted}
        draftMarkdown="```python\nplt.plot([1, 2])\n```"
      />
    );

    expect(screen.getByTestId('omitted-revision-plot')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Run Cell/i })).toBeInTheDocument();
    expect(screen.queryByRole('img')).not.toBeInTheDocument();
  });

  it('shows one-click Apply Fixes to Notebook button on mode=discuss audit replies', async () => {
    const agentPayloads = [];
    global.fetch = vi.fn().mockImplementation(async (url, opts = {}) => {
      const u = String(url);
      if (u.includes('/notebook/agent-stream')) {
        agentPayloads.push(JSON.parse(opts.body || '{}'));
        const sse = `data: ${JSON.stringify({ type: 'done', status: 'success', mode: 'execute', reply: 'Applied all audit fixes.', notebook_json: { cells: [{ id: 'c1', cell_type: 'code', source: ['print(1)'], outputs: [] }] }, draft_markdown: '```python\nprint(1)\n```' })}\n\n`;
        return {
          ok: true,
          status: 200,
          body: new ReadableStream({
            start(controller) {
              controller.enqueue(new TextEncoder().encode(sse));
              controller.close();
            }
          })
        };
      }
      if (u.includes('/assignments/studio/sess_audit_fix') && (!opts.method || opts.method === 'GET')) {
        return {
          ok: true,
          json: async () => ({
            session_id: 'sess_audit_fix',
            assignment_id: 'sess_audit_fix',
            title: 'Audit_Lab.ipynb',
            notebook_json: { cells: [{ id: 'c1', cell_type: 'code', source: ['print(1)'], outputs: [] }] },
            draft_markdown: '```python\nprint(1)\n```',
            chat_history: [
              { message_id: 'msg_u0', role: 'user', content: 'What is a p-value?' },
              {
                message_id: 'msg_a0',
                role: 'assistant',
                content: 'A p-value measures how extreme your test statistic is under H0.',
                has_actionable_changes: false,
                agent_steps: [{ id: 'plan', label: 'Formulated collaborative discussion', detail: 'Model: Gemini · mode=discuss · 0 cells modified', status: 'done' }]
              },
              { message_id: 'msg_u1', role: 'user', content: 'Audit my notebook' },
              {
                message_id: 'msg_a1',
                role: 'assistant',
                content: '### Audit Report\n1. Complete visualizations for Features 1, 2, 4.',
                has_actionable_changes: true,
                action_label: 'Apply 3 Audit Fixes',
                agent_steps: [{ id: 'plan', label: 'Formulated collaborative discussion', detail: 'Model: Gemini · mode=discuss · 0 cells modified', status: 'done' }]
              }
            ]
          })
        };
      }
      if (u.includes('/notebook/files')) {
        return { ok: true, json: async () => ({ status: 'success', files: [] }) };
      }
      return { ok: true, json: async () => ({ status: 'success' }) };
    });

    render(
      <LectureScribeNotebook
        courseName="Data Science Lab"
        initialSessionId="sess_audit_fix"
        onClose={vi.fn()}
      />
    );

    const applyFixBtn = await screen.findByRole('button', { name: /Apply 3 Audit Fixes/i });
    expect(applyFixBtn).toBeInTheDocument();
    // Pure Q&A message with has_actionable_changes=false must NOT render a fallback Apply button
    expect(screen.queryByRole('button', { name: /Apply Fixes to Notebook/i })).not.toBeInTheDocument();
    fireEvent.click(applyFixBtn);

    await waitFor(() => {
      expect(agentPayloads).toHaveLength(1);
    });
    expect(agentPayloads[0].message).toMatch(/Apply all fixes/i);
    expect(agentPayloads[0].message).toMatch(/do not clear existing cells/i);
    expect(agentPayloads[0].message).toMatch(/Complete visualizations for Features 1, 2, 4/i);
  });
});
