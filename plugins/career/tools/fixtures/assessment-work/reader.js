async (hashFiles, catalog, core) => {
  // Source-declared task metadata is read from actual DOM bytes, never answers.
  const element = document.querySelector('#task-definition');
  const raw = element?.textContent;
  const page = structuredClone(core);
  const form = document.querySelector('form[data-assessment-step]');
  if (form) page.step = {id: form.dataset.assessmentStep, label: 'Reasoning'};
  if (raw) {
    const declared = JSON.parse(raw);
    const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(raw));
    page.assessment_definition = {
      version: 1, raw, raw_sha256: Array.from(new Uint8Array(bytes), b => b.toString(16).padStart(2, '0')).join(''),
      context_digest: document.querySelector('meta[name=assessment-context]')?.content,
      source_version: declared.source_version, step_ids: declared.step_ids
    };
  }
  page.confirmation = document.querySelector('[data-assessment-confirmation]')?.textContent || null;
  return page;
}
