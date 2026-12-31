// Creates through the API: an agent run that waits for a plan, a memory entry, a specification, a finished review, a handoff record, an index.
module.exports = async (L, p) => {
  const csrf = (await L.json(p, '/api/auth/me')).csrf_token;
  const call = (m, u, b) => p.evaluate(async ([m, u, b, t]) => { const r = await fetch(u, { method: m, headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': t }, body: m === 'GET' ? undefined : JSON.stringify(b || {}) }); const x = await r.text(); try { return JSON.parse(x); } catch { return x; } }, [m, u, b, csrf]);
  const run = await call('POST', '/api/projects/p_00000000000000000000000000000002/agent/runs', { request: 'discounted(200, 10) must be 180.', kind: 'bugfix', roles: { default: { provider_id: 'coder' } }, add_tests: false, strategy: 'standard', plan: 'always', acceptance_tests: 'never', key: 'k1' });
  await call('POST', '/api/projects/p_00000000000000000000000000000001/memory', { kind: 'decision', text: 'Fares are whole euros.' });
  await call('POST', '/api/projects/p_00000000000000000000000000000001/index');
  const spec = await call('POST', '/api/projects/p_00000000000000000000000000000001/specifications', { title: 'Spec', text: '# One\n\n- do a\n\n# Two\n\n- do b\n', starts: null });
  await call('POST', '/api/tasks', { objective: 'Finish the fares', status: 'open' });
  const wf = (await call('GET', '/api/workflows')).find((w) => w.builtin);
  const review = await call('POST', '/api/workflow-runs', { workflow_id: wf.id, definition: wf.definition, title: 'Review', text: 'def f(x):\n    return 1/x\n', paths: [], instructions: '', classification: 'public' });
  await L.wait(2500);
  return { call, run, spec, review };
};
