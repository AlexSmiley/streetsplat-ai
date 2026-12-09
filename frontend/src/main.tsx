import React, { useState, useEffect, useRef } from 'react';
import { createRoot } from 'react-dom/client';
import * as GaussianSplats3D from '@mkkellogg/gaussian-splats-3d';
const api = import.meta.env.VITE_API_URL || 'http://localhost:8000';
function App() {
  const [url, U] = useState(
    'https://www.google.com/maps/@41.9380092,21.5279322,240a,75y,328.38h,89.2t/data=!3m7!1e1!3m5!1sSdE9NFu4BipZn8tfcYC1xA!2e0!7i16384!8i8192',
  );
  const [job, J] = useState<any>(null);
  const [error, E] = useState('');
  const [busy, B] = useState(false);
  const [accessKey, K] = useState(() => localStorage.getItem('workerAccessKey') || '');
  useEffect(() => {
    localStorage.setItem('workerAccessKey', accessKey);
  }, [accessKey]);
  const host = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!job || ['complete', 'failed'].includes(job.status)) return;
    const t = setInterval(async () => {
      try {
        const r = await fetch(`${api}/jobs/${job.id}`);
        if (!r.ok) throw Error('Status unavailable');
        J(await r.json());
      } catch (e) {
        E(String(e));
      }
    }, 2000);
    return () => clearInterval(t);
  }, [job?.id, job?.status]);
  useEffect(() => {
    if (job?.status !== 'complete' || !host.current) return;
    const viewer = new GaussianSplats3D.Viewer({ rootElement: host.current });
    viewer
      .addSplatScene(`${api}/jobs/${job.id}/model`, { format: GaussianSplats3D.SceneFormat.Ply })
      .then(() => viewer.start())
      .catch((e) => E(String(e)));
    return () => {
      viewer.dispose();
    };
  }, [job?.id, job?.status]);
  return (
    <main style={{ maxWidth: 1000, margin: 'auto', padding: 24 }}>
      <h1>StreetSplat AI</h1>
      <p>Reconstruct a street from authorized overlapping photographs or driving video.</p>
      <form
        style={{ display: 'grid', gap: 16 }}
        onSubmit={async (e) => {
          e.preventDefault();
          B(true);
          E('');
          J(null);
          try {
            const r = await fetch(api + '/jobs', {
              method: 'POST',
              headers: accessKey ? { 'X-Access-Key': accessKey } : {},
              body: new FormData(e.currentTarget),
            });
            const data = await r.json();
            if (r.status === 401 || r.status === 403)
              throw Error(
                'The worker refused the job: enter the access key configured as WORKER_ACCESS_KEY.',
              );
            if (r.status === 429)
              throw Error('The worker queue is full. Try again when the current jobs finish.');
            if (!r.ok) throw Error(JSON.stringify(data.detail));
            J(data);
          } catch (e) {
            E(String(e));
          } finally {
            B(false);
          }
        }}
      >
        <label>
          Google Maps location
          <input
            style={{ display: 'block', width: '100%', padding: 10, boxSizing: 'border-box' }}
            name="url"
            value={url}
            onChange={(e) => U(e.target.value)}
            required
          />
        </label>
        <a
          style={{ color: '#8ad5ff' }}
          href={url.startsWith('https://www.google.com/maps/') ? url : undefined}
          target="_blank"
          rel="noreferrer"
        >
          Open location
        </a>
        <label>
          Source imagery{' '}
          <input name="files" type="file" accept=".mp4,.jpg,.jpeg,.png" multiple required />
        </label>
        <label>
          Quality{' '}
          <select name="quality" defaultValue="high">
            <option>fast</option>
            <option>high</option>
            <option>ultra</option>
          </select>
        </label>
        <label>
          Worker access key{' '}
          <input
            type="password"
            autoComplete="off"
            value={accessKey}
            onChange={(e) => K(e.target.value.trim())}
            placeholder="WORKER_ACCESS_KEY (not needed for a local worker)"
            style={{ display: 'block', width: '100%', padding: 10, boxSizing: 'border-box' }}
          />
        </label>
        <label>
          <input type="checkbox" name="authorized" value="true" required /> I have permission to
          reconstruct these images.
        </label>
        <button
          disabled={busy || (!!job && !['complete', 'failed'].includes(job.status))}
          style={{ padding: 12 }}
        >
          Generate Gaussian splat
        </button>
      </form>
      {error && <p role="alert">{error}</p>}
      {job && (
        <p>
          Status: {job.status} {job.error}
        </p>
      )}
      {job?.status === 'complete' && (
        <a style={{ color: '#8ad5ff' }} href={`${api}/jobs/${job.id}/model`}>
          Download PLY
        </a>
      )}
      <div ref={host} style={{ height: 500, position: 'relative', marginTop: 20 }} />
    </main>
  );
}
createRoot(document.getElementById('root')!).render(<App />);
