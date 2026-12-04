/* Clean modular HTML view templates for TextTrace AI Web Portal */
window.TT_VIEWS_HTML = `
  <section class="view-panel landing" id="view-overview" aria-labelledby="landing-title">
    <div class="landing-hero">
      <div class="hero-copy">
        <h1 id="landing-title">Your document workspace</h1>
        <p>Draft, review and analyze English writing. TextTrace processes your documents on this device.</p>
        <div class="hero-actions"><button class="btn btn-primary" id="home-editor" data-goto="detector">Open editor</button><button class="btn btn-outline" id="try-demo">Try a sample</button></div>
      </div>
      <aside class="landing-workflow" aria-labelledby="workflow-title">
        <div class="workflow-head"><h2 id="workflow-title">Tools</h2></div>
        <button class="workflow-link" type="button" data-goto="detector"><span data-icon="file" aria-hidden="true"></span><span><strong>AI Detector</strong><small>Write, paste or upload a document.</small></span></button>
        <button class="workflow-link" type="button" data-goto="reports" data-local-tools><span data-icon="report" aria-hidden="true"></span><span><strong>Scan history</strong><small>Review reports and export PDFs.</small></span></button>
        <button class="workflow-link" type="button" data-goto="coach" data-local-tools><span data-icon="pen" aria-hidden="true"></span><span><strong>Writing Coach</strong><small>Review clarity and wording.</small></span></button>
      </aside>
    </div>
    <section id="home-recent" class="home-recent" aria-labelledby="home-recent-title" hidden>
      <h2 id="home-recent-title">Recent saved versions</h2>
      <p>Saved on this browser. Opening a version replaces the current draft after confirmation.</p>
      <ul id="home-version-list"></ul>
    </section>
    <div class="landing-details" id="landing-method">
      <article><h2>Document-level signals</h2><p>TextTrace assesses whole English documents. Results can be Human-like, AI-like, or Uncertain. Consider them alongside drafts and other evidence.</p></article>
      <article data-research-only><h2>Research you can inspect</h2><p>Browse saved benchmark results by evaluation cohort. Performance on an unseen genre or publisher can differ sharply from development validation.</p><button class="btn btn-outline" data-goto="benchmarks" data-research-only>Explore the evidence</button></article>
      <article><h2>Local workflow</h2><p>Uploads and analysis stay on this machine. Recent reports are held in server memory and can be cleared in Settings.</p></article>
    </div>
    <div class="landing-faq"><h2>Frequently asked questions</h2>
      <details><summary>Can a result establish who wrote a document?</summary><p>Authorship requires independent evidence. A classifier can make mistakes, especially on writing outside its development data.</p></details>
      <details data-research-only><summary>What does a model score mean?</summary><p>It summarizes the model’s evidence for its document classification. It cannot quantify the share of AI-written text.</p></details>
      <details data-research-only><summary>Can I compare two models?</summary><p>Select a second engine in the workspace to analyze the same document and see both results together.</p></details>
    </div>
    <footer class="landing-footer">TextTrace AI · Local research software</footer>
  </section>

  <section class="view-panel" id="view-detector" aria-label="Document workspace">
    <header class="scan-header">
      <button class="btn btn-ghost scan-menu" id="scan-navigation" type="button" aria-label="Open navigation" aria-controls="sidebar" aria-expanded="false">Menu</button>
      <span class="scan-file-icon" data-icon="file" aria-hidden="true"></span>
      <span class="session-state">Session draft</span><input id="document-title" aria-label="Document title" maxlength="100" type="text" placeholder="Untitled document">
      <div class="scan-header-actions">
        <details class="document-options"><summary class="btn btn-ghost">View options</summary><div class="document-options-body"><button class="btn btn-ghost" id="open-reader" type="button">Reading view</button>
        <button class="btn btn-ghost" id="workspace-fullscreen" type="button" aria-pressed="false">Full screen</button>
        <button class="btn btn-ghost" id="workspace-focus" type="button" aria-pressed="false">Focus view</button></div></details>
        <button class="btn btn-outline" id="toggle-assessment" type="button" aria-expanded="true" aria-controls="result-card-container">Hide analysis</button>
      </div>
    </header>
    <div class="workspace-split" id="workspace-split">
      <div class="document-pane">
        <div class="document-toolbar">
          <div class="tab-strip" aria-label="Document input">
            <button class="tab-btn active" id="tab-paste-btn" type="button" aria-controls="input-paste-pane" aria-pressed="true">Write</button>
            <button class="tab-btn" id="tab-upload-btn" type="button" aria-controls="input-upload-pane" aria-pressed="false">Upload</button>
          </div>
          <div class="document-toolbar-state"><button class="btn btn-ghost" id="rewrite-editor-selection" type="button" data-research-only aria-keyshortcuts="Control+Shift+Enter Meta+Shift+Enter" hidden>Rewrite selection</button><span id="word-counter-text" class="sr-only"></span><button class="btn btn-ghost" id="coach-from-editor" type="button" data-local-tools>Writing Coach</button></div>
        </div>
        <div class="document-scroll">
        <div id="input-paste-pane">
          <p id="editor-hint" class="editor-hint">Paste or write at least 100 English words, or load a sample below.</p><div class="sample-bar">
            <span style="font-size:0.78rem;color:var(--muted);font-weight:600;">Load sample:</span>
            <button class="chip-btn" type="button" id="sample-human-btn">Literary excerpt · Walden (1854)</button>
            <button class="chip-btn" type="button" id="sample-ai-btn">Synthetic demo prose</button>
          </div>
          <div aria-label="English document text" aria-multiline="true" aria-describedby="editor-hint scan-error-alert" role="textbox" contenteditable="true" id="scan-textarea" class="editor-textarea" data-placeholder="Write or paste your draft…"></div>
        </div>
        <div id="input-upload-pane" style="display:none;">
          <label class="upload-dropzone" for="single-file-input" style="display:block;">
            <div style="font-size:1.6rem;margin-bottom:0.35rem;"><span data-icon="upload" aria-hidden="true"></span></div>
            <strong>Drop or select a TXT, DOCX, or selectable-text PDF</strong>
            <div style="font-size:0.82rem;color:var(--muted);margin-top:0.25rem;">Up to 4 MB · Processed on this device</div>
            <input class="picker-input" type="file" id="single-file-input" accept=".txt,.docx,.pdf" aria-label="Choose document" /><span class="btn btn-outline picker-label">Choose document</span>
          </label>
          <div class="file-tools"><div id="selected-file-caption" role="status" class="file-status"></div><button type="button" class="btn btn-ghost" id="remove-upload" hidden>Remove file</button></div>
          <details id="extract-preview-panel" hidden><summary>Preview extracted text</summary><p id="extract-notes"></p><pre id="extract-preview"></pre></details>

        </div>

        </div>
        <div class="workspace-footer document-actions">
          <button class="btn btn-ghost" id="editor-undo" type="button" aria-label="Undo document edit" disabled><span data-icon="undo" aria-hidden="true"></span></button>
          <button class="btn btn-ghost" id="editor-redo" type="button" aria-label="Redo document edit" disabled><span data-icon="redo" aria-hidden="true"></span></button>
          <span class="format-group" aria-label="Formatting">
            <button class="btn btn-ghost" data-format="bold" type="button" aria-label="Bold" aria-pressed="false"><strong>B</strong></button>
            <button class="btn btn-ghost" data-format="italic" type="button" aria-label="Italic" aria-pressed="false"><em>I</em></button>
            <button class="btn btn-ghost" data-format="underline" type="button" aria-label="Underline" aria-pressed="false"><u>U</u></button>
          </span>
          <button class="btn btn-ghost" id="copy-document" type="button">Copy</button>
          <details class="editor-options"><summary class="btn btn-ghost">Text display</summary><div class="editor-options-body"><label for="editor-type-size" class="size-caption">Text size</label>
          <select id="editor-type-size" aria-label="Text size" class="select-ctrl"><option value="16">16</option><option value="18" selected>18</option><option value="21">21</option></select>
          <select id="editor-font" aria-label="Editor typeface" class="select-ctrl"><option value="sans">Sans serif</option><option value="serif">Serif</option></select>
          <button class="btn btn-ghost" id="editor-spacing" type="button" aria-label="Wide spacing" aria-pressed="false">Spacing</button></div></details>
          <button class="btn btn-ghost" id="clear-scan-btn" type="button">Clear draft</button>
        </div>
      </div>
      <div id="workspace-divider" role="separator" tabindex="0" aria-label="Editor width" aria-orientation="vertical" aria-valuemin="35" aria-valuemax="72" aria-valuenow="58"></div>
      <section class="result-pane" id="result-card-container" aria-label="Document analysis">
        <div class="tab-strip assessment-tabs" aria-label="Analysis views">
          <button class="tab-btn active" data-res-tab="assessment" type="button" aria-pressed="true">Detection</button>
          <button class="tab-btn" data-res-tab="sentences" data-research-only type="button" aria-pressed="false">Sentences</button>
          <button class="tab-btn" data-res-tab="rewrite" data-research-only type="button" aria-pressed="false">Rewrite</button>
          <button class="tab-btn" data-res-tab="comparison" data-research-only type="button" aria-pressed="false">Model comparison</button>
          <button class="tab-btn" data-res-tab="signals" data-research-only type="button" aria-pressed="false">Writing signals</button>
          <button class="tab-btn" data-res-tab="cadence" data-research-only type="button" aria-pressed="false">Feature analysis</button>
          <button class="tab-btn" data-res-tab="methodology" data-research-only type="button" aria-pressed="false">Scope and limits</button>
        </div>
        <div class="assessment-scroll" id="assessment-scroll">
          <div id="result-empty-state" class="empty-placeholder">
            <span class="result-empty-icon" data-icon="report" aria-hidden="true"></span>
            <strong>Ready when you are</strong>
            <p>Enter at least 100 English words for a document-level result.</p>
          </div>
          <div id="result-filled-state" style="display:none;">
            <section data-analysis-panel="assessment" aria-label="Latest document assessment">
              <h2>Document assessment</h2><p id="res-meta-line" data-research-only class="muted"></p>
          <div id="res-verdict-banner" class="verdict-banner verdict-uncertain"><span id="verdict-mark" aria-hidden="true"></span>
            <div>
              <div class="verdict-title" id="standard-verdict" data-standard-only></div>
              <p class="verdict-sub" id="standard-explanation" data-standard-only></p>
              <div class="verdict-title" id="res-verdict-title" data-research-only>Uncertain</div>
              <p class="verdict-sub" id="res-verdict-expl" data-research-only></p>
            </div>
            <div class="risk-box" id="res-risk-box" data-research-only title="Model scale only. Authorship requires independent evidence.">
              <div class="risk-label">Model Risk Score</div>
              <div class="risk-score" id="res-risk-score">—</div><meter id="risk-meter" min="0" max="1" aria-label="Model risk on the model’s score scale"></meter><small id="score-meaning">Model-specific scale</small>
            </div>
          </div>

              <div id="res-exp-warning" data-research-only class="notice-box" style="display:none;"></div>
              <section class="assessment-facts" aria-label="Document measurements"><h3>Document statistics</h3><dl id="assessment-facts"></dl></section>
              <section id="assessment-comparison" data-research-only class="assessment-facts" hidden></section>
              <p class="muted" id="snapshot-notice" hidden>The draft or settings changed after this scan. This result belongs to the earlier snapshot.</p>
              <p class="result-guidance" data-standard-only>Review the result alongside drafts and other evidence before drawing conclusions.</p>
              <details class="assessment-scope" data-standard-only><summary>About this result</summary>
                <p>The scan assesses the whole document. It works best on unedited English prose and does not assess individual sentences, copied material, or writing quality.</p>
              </details>
              <div class="result-export" aria-label="Export analysis">
                <button class="btn btn-outline" type="button" id="download-pdf-btn">Summary PDF</button>
                <button class="btn btn-outline" type="button" id="download-full-btn">Full PDF</button>
                <button class="btn btn-outline" type="button" id="download-json-btn" data-research-only>JSON</button>
              </div><p class="export-status" id="result-export-status" role="status"></p>
            </section>
            <section data-analysis-panel="comparison" data-research-only hidden><h2>Model comparison</h2><div id="result-comparison"></div></section>
            <section data-analysis-panel="signals" data-research-only id="res-tab-signals" hidden><h2>Writing signals</h2><div id="res-signals-body"></div></section>
            <section data-analysis-panel="cadence" data-research-only id="res-tab-cadence" hidden><h2>Feature analysis</h2><div id="res-cadence-body"></div><div id="document-features"></div></section>
            <section data-analysis-panel="methodology" data-research-only id="res-tab-methodology" hidden><h2>Scope and limitations</h2><p id="res-limitation-text"></p><div id="res-provenance-meta" class="muted"></div>
              <p>Benchmarks report development performance. Unseen genres can have different error rates.</p>
              <button class="btn btn-outline" type="button" data-goto="benchmarks" data-research-only>Open Research Lab</button>
            </section>
          </div>
          <section data-analysis-panel="sentences" data-research-only class="next-panel" hidden>
            <h2>Sentence inspection</h2>
            <p class="evidence-unavailable"><strong>Sentence detection unavailable</strong>
              <span>Find the original sentences to read, copy or revise them.</span></p>
            <button class="btn btn-outline" id="next-segment" type="button">Find sentences</button>
            <p id="next-sentence-status" role="status"></p>
            <label for="next-sentence">Sentence</label><select class="select-ctrl" id="next-sentence" disabled></select>
            <div class="tool-actions">
              <button class="btn btn-outline" id="next-sentence-previous" type="button" disabled>Previous</button>
              <button class="btn btn-outline" id="next-sentence-forward" type="button" disabled>Next</button>
              <button class="btn btn-outline" id="next-sentence-copy" type="button" disabled>Copy sentence</button>
              <button class="btn btn-outline" id="next-rewrite-selection" type="button" disabled>Rewrite selected sentence</button>
            </div>
            <p id="next-sentence-position" class="muted" aria-live="polite"></p>
            <p id="next-sentence-copy-status" class="muted" role="status"></p>
            <label class="selection-legend"><input id="next-show-selection" type="checkbox" checked> Show selection outline</label>
            <div id="next-passage-controls" hidden>
              <div class="tool-actions"><button class="btn btn-outline" id="next-assess-passage" type="button">Analyze selected paragraph</button><button class="btn btn-outline" id="next-cancel-passage" type="button" hidden>Cancel passage analysis</button></div>
              <p class="muted">Uses the document model on this passage. Paragraph-level detection is unavailable.</p>
              <p id="next-passage-status" class="muted" role="status"></p>
            </div>
            <div id="next-overlay" class="next-original" role="region" aria-label="Original text"></div>
            <details id="next-paragraph-details" hidden><summary>Paragraph outline</summary><ul id="next-paragraphs"></ul></details>
          </section>
          <section data-analysis-panel="rewrite" data-research-only class="next-panel" hidden>
            <h2>Rewrite Studio</h2>
            <label for="rewrite-passage">Passage</label><select class="select-ctrl" id="rewrite-passage"></select>
            <div class="next-options">
              <label>Method<select class="select-ctrl" id="rewrite-method"><option value="local">Local Qwen</option><option value="rules">Rules copyedit</option></select></label>
              <label>Mode<select class="select-ctrl" id="rewrite-mode"><option value="grammar">Grammar</option><option value="clarity" selected>Clarity</option><option value="academic">Academic</option><option value="natural">Natural</option><option value="concise">Concise</option><option value="professional">Professional</option><option value="simplify">Simplify</option></select></label>
              <label>Strength<select class="select-ctrl" id="rewrite-strength"><option value="light">Light</option><option value="balanced" selected>Balanced</option><option value="full">Full</option></select></label>
            </div>
            <div id="rewrite-instructions-control"><label for="rewrite-instructions">Editing instructions <span class="muted">(optional)</span></label><textarea class="input-ctrl" id="rewrite-instructions" maxlength="400" rows="2" placeholder="E.g. keep the tone formal"></textarea></div>
            <label for="rewrite-terms">Protected terms</label><input class="input-ctrl" id="rewrite-terms" placeholder="Separate terms with commas">
            <div class="tool-actions"><button class="btn btn-primary" id="rewrite-preview" type="button">Preview revision</button><button class="btn btn-outline" id="rewrite-cancel" type="button" hidden>Cancel preview</button></div>
            <p id="rewrite-status" role="status"></p>
            <div id="rewrite-alternatives-control" hidden><label for="rewrite-alternatives">Saved alternatives</label><select class="select-ctrl" id="rewrite-alternatives"></select></div>
            <div id="rewrite-comparison" hidden>
              <div class="next-comparison"><div><h3>Original</h3><div id="rewrite-before" class="next-original"></div></div>
              <div><h3>Proposed</h3><div id="rewrite-after" class="next-original"></div></div></div>
              <details><summary>Show changes</summary><div class="revision-key"><del>Removed</del><ins>Added</ins></div><div id="rewrite-diff" class="next-original"></div></details>
              <div class="tool-actions"><button class="btn btn-primary" id="rewrite-accept" type="button">Accept revision</button><button class="btn btn-outline" id="rewrite-reject" type="button">Reject revision</button><button class="btn btn-outline" id="rewrite-copy" type="button">Copy revision</button></div>
              <p id="rewrite-copy-status" class="muted" role="status"></p>
            </div>
            <details><summary>Revision history</summary><ol id="rewrite-history"></ol><div class="tool-actions"><button class="btn btn-outline" id="rewrite-undo" type="button" disabled>Undo accepted revision</button><button class="btn btn-outline" id="rewrite-redo" type="button" disabled>Redo accepted revision</button></div></details>
            <details class="saved-versions">
              <summary>Saved versions</summary>
              <p class="muted">Save a plain-text copy in this browser. It stays here after reload until you delete it.</p>
              <label for="version-name">Version name</label><input class="input-ctrl" id="version-name" maxlength="80" type="text">
              <div class="tool-actions"><button class="btn btn-outline" id="version-save" type="button">Save current draft</button></div>
              <label for="version-select">Saved version</label><select class="select-ctrl" id="version-select" disabled></select>
              <div class="tool-actions">
                <button class="btn btn-outline" id="version-compare" type="button" disabled>Compare with draft</button>
                <button class="btn btn-outline" id="version-restore" type="button" disabled>Restore version</button>
                <button class="btn btn-outline" id="version-export" type="button" disabled>Export saved TXT</button>
                <button class="btn btn-outline" id="version-delete" type="button" disabled>Delete version</button>
              </div>
              <p id="version-status" role="status"></p>
              <div id="version-comparison" class="next-comparison" hidden>
                <div><h3>Saved version</h3><div id="version-saved-text" class="next-original" role="region" aria-label="Saved version text" tabindex="0"></div></div>
                <div><h3>Current draft</h3><div id="version-current-text" class="next-original" role="region" aria-label="Current draft text" tabindex="0"></div></div>
              </div>
            </details>
          </section>
        </div>
        <div id="scan-error-alert" class="notice-box" role="alert" hidden></div>
        <div class="workspace-footer scan-actions">
          <button class="btn btn-outline" id="open-config" data-research-only type="button"><span data-icon="settings" aria-hidden="true"></span> Analysis settings</button>
          <div class="scan-footer-state"><span id="engine-summary" data-research-only></span><span id="scan-state" role="status">Ready to scan</span><span id="scan-footer-count"></span></div><button class="btn btn-primary" type="button" id="analyze-submit-btn">Analyze document</button>
        </div>
      </section>
    </div>
    <dialog id="scan-config" data-research-only class="sheet" aria-labelledby="config-title"><div class="sheet-head"><h2 id="config-title">Analysis settings</h2><button class="btn btn-ghost" data-close-dialog="scan-config">Close</button></div>
    <div id="scan-engine-slot"></div><p id="mode-description" class="muted"></p>
    <label for="compare-engine-select">Comparison model</label><select id="compare-engine-select" class="select-ctrl"><option value="">No comparison</option></select>
    <fieldset id="extra-comparison-models"><legend>Additional comparison models</legend></fieldset>
    <p class="muted">Models score the same document with their own scoring scales and operating modes.</p>
    <button class="btn btn-primary" data-close-dialog="scan-config">Done</button></dialog>
    <dialog id="reader" class="reader" aria-labelledby="reader-title"><div class="sheet-head"><h2 id="reader-title">Reading view</h2><button class="btn btn-ghost" data-close-dialog="reader">Close</button></div><div id="reader-text" role="document" tabindex="0"></div></dialog>
    <dialog id="workspace-more" class="reader" aria-labelledby="workspace-more-title"><div class="sheet-head"><h2 id="workspace-more-title">More tools</h2><button class="btn btn-ghost" data-close-dialog="workspace-more">Close</button></div>
      <nav class="workspace-more-links" aria-label="More tools"><button class="btn btn-outline" data-goto="overview">Home</button><button class="btn btn-outline" data-goto="batch" data-research-only>Batch analysis</button><button class="btn btn-outline" data-goto="similarity">Local similarity</button></nav>
    </dialog>
  </section>
`;

window.TT_VIEWS_HTML += `
  <section class="view-panel" id="view-reports">
    <div class="page-header">
      <h1>Scan history</h1>
      <p>Review recent local document scans in this session and download a PDF report.</p>
    </div>
    <div class="card"><div id="reports-list-container"></div></div>
  </section>

  <section class="view-panel" id="view-batch">
    <div class="page-header">
      <h1>Batch analysis</h1>
      <p>Analyze up to 8 local TXT, DOCX, or selectable-text PDF files (up to 16 MB total) with the selected engine.</p>
    </div>
    <div class="card">
      <label class="upload-dropzone" for="batch-files-input" style="display:block;">
        <div class="upload-icon"><span data-icon="upload" aria-hidden="true"></span></div>
        <strong>Select 1 to 8 documents (.txt, .docx, .pdf)</strong>
        <div style="font-size:0.82rem;color:var(--muted);margin-top:0.2rem;">Combined summary omits raw prose for privacy</div>
        <input class="picker-input" type="file" id="batch-files-input" accept=".txt,.docx,.pdf" multiple aria-label="Choose batch files" /><span class="btn btn-outline picker-label">Choose files</span>
      </label>
      <ul id="batch-file-list" class="file-list" aria-label="Selected files" hidden></ul>
      <div id="batch-caption" role="status" style="font-size:0.85rem;color:var(--muted);margin-bottom:0.75rem;">No files selected.</div>
      <div id="batch-error-alert" role="alert" class="notice-box" style="display:none;background:#fef2f2;border-color:#fecaca;color:#991b1b;"></div>
      <button class="btn btn-primary" type="button" id="batch-submit-btn" style="max-width:260px;">Analyze files</button>
      <div id="batch-results-box" style="display:none;margin-top:1.35rem;">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.75rem;flex-wrap:wrap;gap:0.5rem;">
          <strong id="batch-result-summary" role="status">Batch results</strong>
          <div style="display:flex;gap:0.5rem;">
            <button class="btn btn-outline" type="button" id="batch-csv-btn">Export CSV</button>
            <button class="btn btn-outline" type="button" id="batch-json-btn">Export JSON</button>
          </div>
        </div>
        <div class="data-table-wrap" id="batch-table-wrap"></div>
      </div>
    </div>
  </section>

  <section class="view-panel" id="view-coach">
    <div class="page-header">
      <h1>Writing Coach</h1>
      <p>Paragraph-by-paragraph clarity diagnostics and protected copyediting. Never optimizes against detector scores.</p>
    </div>
    <div class="detector-grid">
      <div class="card">
        <label for="coach-textarea" style="font-weight:700;font-size:0.9rem;display:block;margin-bottom:0.45rem;">Draft text</label>
        <textarea id="coach-textarea" class="editor-textarea" placeholder="Paste one or more paragraphs to inspect wording clarity, broad claims, and protected copyedits..."></textarea>
        <div style="margin:0.75rem 0;">
          <label for="coach-locked-input" style="font-size:0.83rem;font-weight:600;color:var(--ink-soft);display:block;margin-bottom:0.3rem;">Protected terms (comma-separated)</label>
          <input type="text" id="coach-locked-input" class="input-ctrl" style="width:100%;" placeholder="e.g. ModernBERT, Federal Register" />
        </div>
        <div class="tool-actions"><button class="btn btn-primary" type="button" id="coach-submit-btn">Review draft</button><button class="btn btn-outline" type="button" id="coach-jump" hidden>Go to feedback</button></div><p id="coach-status" class="muted" role="status"></p>
      </div>
      <div class="card coach-feedback-panel"><h2>Draft feedback</h2>
        <div id="coach-results-container" class="coach-empty" tabindex="-1" aria-label="Draft feedback">
          <p>Review a draft to see suggestions grouped by paragraph.</p>
        </div>
      </div>
    </div>
  </section>
`;

window.TT_VIEWS_HTML += `
  <section class="view-panel" id="view-similarity">
    <div class="page-header">
      <h1>Local Similarity</h1>
      <p>Check a document against one reference you provide. Results show exact matches of eight or more words.</p>
    </div>
    <div class="card">
      <div class="detector-grid">
        <div>
          <label for="sim-doc-input" style="font-weight:700;font-size:0.88rem;display:block;margin-bottom:0.35rem;">Submitted Document Text</label>
          <textarea id="sim-doc-input" class="editor-textarea" style="min-height:200px;" placeholder="Paste document text..."></textarea>
        </div>
        <div>
          <label for="sim-ref-input" style="font-weight:700;font-size:0.88rem;display:block;margin-bottom:0.35rem;">Authorized Reference Text</label>
          <textarea id="sim-ref-input" class="editor-textarea" style="min-height:200px;" placeholder="Paste authorized reference text..."></textarea>
        </div>
      </div>
      <div style="display:flex;gap:0.75rem;align-items:center;margin-top:0.85rem;flex-wrap:wrap;">
        <input type="text" id="sim-ref-id" aria-label="Reference identifier" class="input-ctrl" style="flex:1;min-width:220px;" placeholder="Reference identifier (e.g. GovInfo-FR-2018-07)" />
        <button class="btn btn-primary" type="button" id="sim-submit-btn" style="max-width:240px;">Find Matching Passages</button>
      </div>
      <div id="sim-results-box" role="status" style="margin-top:1.15rem;"></div>
    </div>
  </section>

  <section class="view-panel" id="view-benchmarks">
    <div class="page-header">
      <h1>Research Lab</h1>
      <p>Inspect model runs, data coverage and evaluation results by cohort.</p>
      <button class="btn btn-outline lab-review-link" type="button" data-goto="human-review">Open Human Review</button>
    </div>
    <div class="lab-layout"><div id="lab-section-picker" hidden><label for="lab-section-select">Research section</label><select id="lab-section-select" class="select-ctrl"></select></div><div id="lab-navigation" role="tablist" aria-label="Research views"></div>
    <div id="benchmarks-content-root" class="lab-content" aria-busy="false">
      <p>Loading saved research evidence…</p>
    </div></div>
  </section>

  <section class="view-panel" id="view-human-review" data-research-only aria-labelledby="review-heading">
    <header class="page-header"><h1 id="review-heading">Human Review</h1><p>Score anonymized editing candidates against the original request.</p></header>
    <p id="review-load-status" role="status"></p>
    <button class="btn btn-outline" id="review-retry" type="button" hidden>Retry loading packet</button>
    <div id="review-workspace" hidden>
      <div class="review-progress">
        <div><label for="review-progress">Candidate ratings</label><span id="review-progress-label" aria-live="polite"></span></div>
        <progress id="review-progress" max="1" value="0" aria-describedby="review-progress-label"></progress>
      </div>
      <div class="review-controls">
        <label for="review-category">Category<select class="select-ctrl" id="review-category"></select></label>
        <label for="review-case">Case<select class="select-ctrl" id="review-case"></select></label>
        <div class="tool-actions"><button class="btn btn-outline" id="review-previous" type="button">Previous case</button><button class="btn btn-outline" id="review-next" type="button">Next case</button><button class="btn btn-outline" id="review-next-unrated" type="button"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M13 5h8"/><path d="M13 12h8"/><path d="M13 19h8"/><path d="m3 17 2 2 4-4"/><path d="m3 7 2 2 4-4"/></svg>Next unrated</button></div>
      </div>
      <p class="muted" id="review-exclusions"></p>
      <div class="review-layout">
        <div>
          <section class="review-source"><h2>Original text</h2><p class="review-text" id="review-original"></p><h3>Edit request</h3><p class="review-text" id="review-request"></p></section>
          <section class="review-candidates"><h2>Candidates</h2><div id="review-candidates"></div></section>
        </div>
        <div class="review-scoring">
        <form class="review-ratings" id="review-rating" autocomplete="off">
          <h2>Rating</h2>
          <label for="review-candidate">Candidate<select class="select-ctrl" id="review-candidate"></select></label>
          <p class="muted" id="review-score-key">0 · Fails expectation &nbsp; 1 · Partly meets it &nbsp; 2 · Meets it</p>
          <div class="review-grades">
            <fieldset id="review-fidelity" aria-describedby="rating-fidelity-help review-score-key">
              <legend>Fidelity</legend><small id="rating-fidelity-help">Preserves meaning</small>
              <div class="review-segments"></div>
            </fieldset>
            <fieldset id="review-fluency" aria-describedby="rating-fluency-help review-score-key">
              <legend>Fluency</legend><small id="rating-fluency-help">Reads naturally</small>
              <div class="review-segments"></div>
            </fieldset>
            <fieldset id="review-adherence" aria-describedby="rating-adherence-help review-score-key">
              <legend>Adherence</legend><small id="rating-adherence-help">Follows request</small>
              <div class="review-segments"></div>
            </fieldset>
          </div>
          <fieldset><legend>Flags</legend><label><input type="checkbox" id="review-unnecessary"> Unnecessary change</label><label><input type="checkbox" id="review-critical"> Critical error</label></fieldset>
          <label for="review-notes">Reviewer notes<textarea class="input-ctrl" id="review-notes" maxlength="2000" rows="3" placeholder="Record any factual change, omission, repetition or placeholder."></textarea></label>
          <button class="btn btn-primary" type="submit" id="review-save" aria-keyshortcuts="Control+Enter Meta+Enter">Save rating</button>
          <small class="review-save-shortcut" aria-hidden="true"></small>
        </form>
        <p id="review-status" role="status"></p>
        </div>
      </div>
      <div class="review-transfer">
        <p class="muted">Ratings stay in this browser. Export a copy to resume elsewhere.</p>
        <div class="tool-actions"><button class="btn btn-outline" id="review-export" type="button">Export ratings</button><label for="review-import">Import ratings <input id="review-import" type="file" accept=".json,application/json"></label></div>
      </div>
    </div>
  </section>

  <section class="view-panel" id="view-settings">
    <div class="page-header">
      <h1>Settings</h1>
    </div>
    <div class="detector-grid">
      <div class="card" data-research-only>
        <h3 style="margin-top:0;">Research engines</h3>
        <p style="font-size:0.9rem;color:var(--ink-soft);"><strong>Production Default:</strong> <code>v2_cpu</code> (<code>models/detector-v2.json</code>) remains untouched as the production default pending independent human-steward blind sign-off.</p>
        <p style="font-size:0.9rem;color:var(--ink-soft);"><strong>Experimental V5.0 Candidates:</strong> Hash-pinned <code>v50_fast</code> (75k Multi-Domain Concordance CPU) and <code>v50_hybrid</code> (4-Channel Neural + Concordance) are available in the top Engine selector with explicit experimental notices.</p>
        <div id="settings-engines-list" style="margin-top:0.85rem;font-size:0.85rem;"></div>
      </div>
      <div class="settings-stack">
      <section class="card settings-section" aria-labelledby="appearance-title">
        <h2 id="appearance-title">Appearance</h2><label for="theme-choice">Theme</label><select class="select-ctrl" id="theme-choice"><option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option></select>
      </section>
      <section class="card settings-section" aria-labelledby="research-settings-title">
        <h2 id="research-settings-title">Research Mode</h2>
        <p><label><input id="research-mode-toggle" type="checkbox"> Research Mode</label></p>
        <p class="muted">Show experimental models and detailed analysis for development.</p>
      </section>
      <section class="card settings-section" aria-labelledby="privacy-title">
        <h2 id="privacy-title">Privacy and session</h2>
        <p class="muted">Documents are processed on this device. Clearing the session removes its recent reports and current drafts.</p>
        <button class="btn btn-outline session-clear-button" type="button" id="clear-session-all-btn">Clear session data</button>
        <div id="settings-clear-msg" role="status"></div>
        <div data-local-tools>
          <p class="muted">Saved versions are kept separately in this browser.</p>
          <button class="btn btn-outline" type="button" id="version-clear">Clear saved versions</button>
          <div id="version-clear-status" role="status"></div>
        </div>
      </section>
      </div>
    </div>
  </section>
`;
