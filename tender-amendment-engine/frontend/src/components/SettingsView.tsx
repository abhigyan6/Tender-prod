import { useEffect, useState } from 'react'
import { Check, Cpu, Server, ShieldCheck, User } from 'lucide-react'
import { getHealthInfo, isDemo, type HealthInfo } from '../api'

export function SettingsView({
  reviewerName,
  onSaveReviewerName,
}: {
  reviewerName: string
  onSaveReviewerName: (name: string) => void
}) {
  const [nameDraft, setNameDraft] = useState(reviewerName)
  const [saved, setSaved] = useState(false)
  const [healthInfo, setHealthInfo] = useState<HealthInfo | null>(null)
  const [healthErr, setHealthErr] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    getHealthInfo(controller.signal)
      .then((info) => {
        if (!controller.signal.aborted) setHealthInfo(info)
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setHealthErr(
            isDemo
              ? 'Unable to reach demo /api/compare endpoint.'
              : 'Unable to reach backend /health endpoint.',
          )
        }
      })
    return () => controller.abort()
  }, [])

  return (
    <main className="mx-auto w-full max-w-5xl space-y-6 px-4 pt-8 pb-16 sm:px-6">
      <header>
        <span className="td-tag-pink">System</span>
        <h1 className="display-title mt-3">Settings</h1>
        <p className="mt-1.5 text-sm font-medium text-slate-700">
          Configure your local reviewer profile and inspect live backend &amp; OCR runtime capabilities.
        </p>
      </header>

      {/* Default Reviewer Identity */}
      <section className="td-card p-6">
        <div className="mb-4 flex items-center gap-2 border-b-2 border-black pb-2">
          <User className="size-4 text-black" aria-hidden />
          <h2 className="font-display text-base text-black uppercase">Default Human Reviewer</h2>
        </div>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            onSaveReviewerName(nameDraft.trim())
            setSaved(true)
            window.setTimeout(() => setSaved(false), 2500)
          }}
          className="flex flex-wrap items-end gap-3"
        >
          <label className="min-w-[240px] flex-1 text-xs">
            <span className="mb-1.5 block font-mono font-bold text-black uppercase">
              Full Name (Pre-filled in Review Forms)
            </span>
            <input
              type="text"
              placeholder="e.g. Harsh Gupta"
              value={nameDraft}
              onChange={(e) => setNameDraft(e.target.value)}
              className="w-full border-2 border-black bg-white px-3 py-2 text-sm font-medium text-black focus:bg-[#fff0f7]"
            />
          </label>
          <button type="submit" className="td-btn-primary inline-flex items-center gap-1.5 px-5 py-2.5 text-xs uppercase">
            <Check className="size-4" aria-hidden />
            Save Profile
          </button>
        </form>
        {saved && (
          <p role="status" className="mt-3 inline-block border-2 border-black bg-[#2ee6a6] px-3 py-1 font-mono text-xs font-bold text-black">
            Saved to browser localStorage.
          </p>
        )}
      </section>

      {/* Runtime Environment Readout */}
      <section className="td-card p-6">
        <div className="mb-4 flex items-center gap-2 border-b-2 border-black pb-2">
          <Server className="size-4 text-black" aria-hidden />
          <h2 className="font-display text-base text-black uppercase">Backend Runtime Status</h2>
        </div>
        <dl className="grid gap-4 text-xs sm:grid-cols-2">
          <div className="border-2 border-black bg-[#f6f6f4] p-3">
            <dt className="font-mono font-bold text-slate-600 uppercase">Deployment Mode</dt>
            <dd className="mt-1 font-bold text-black">
              {isDemo
                ? healthInfo?.shared_db?.configured
                  ? 'Vercel Cloud (Shared Supabase Postgres)'
                  : 'Vercel Cloud (Browser Storage + Serverless API)'
                : 'Persistent FastAPI + SQLite (Local)'}
            </dd>
          </div>
          <div className="border-2 border-black bg-[#f6f6f4] p-3">
            <dt className="font-mono font-bold text-slate-600 uppercase">API Endpoint</dt>
            <dd className="mt-1 font-mono font-bold text-black">
              {isDemo ? '/api/compare · /api/report · /api/workspaces' : '/api → http://127.0.0.1:8000'}
            </dd>
          </div>
        </dl>
        {healthInfo && (healthInfo.llm || healthInfo.dense_embeddings || healthInfo.shared_db) && (
          <div className="mt-4 grid grid-cols-1 gap-2 sm:grid-cols-3">
            {healthInfo.shared_db && (
              <div
                className={`border-2 border-black p-2.5 font-mono text-[10px] font-bold uppercase ${
                  healthInfo.shared_db.configured ? 'bg-[#2ee6a6] text-black' : 'bg-[#ffe14d] text-black'
                }`}
              >
                <span className="block text-black">Shared Database</span>
                <span className="mt-0.5 block">
                  {healthInfo.shared_db.configured ? 'SUPABASE POSTGRES ACTIVE' : 'BROWSER LOCALSTORAGE'}
                </span>
              </div>
            )}
            {healthInfo.llm && (
              <div
                className={`border-2 border-black p-2.5 font-mono text-[10px] font-bold uppercase ${
                  healthInfo.llm.available ? 'bg-[#2ee6a6] text-black' : 'bg-[#ffe14d] text-black'
                }`}
              >
                <span className="block text-black">LLM Analysis</span>
                <span className="mt-0.5 block">
                  {healthInfo.llm.available ? `${healthInfo.llm.provider} ACTIVE` : 'HEURISTIC FALLBACK'}
                </span>
              </div>
            )}
            {healthInfo.dense_embeddings && (
              <div
                className={`border-2 border-black p-2.5 font-mono text-[10px] font-bold uppercase ${
                  healthInfo.dense_embeddings.available ? 'bg-[#2ee6a6] text-black' : 'bg-[#ffe14d] text-black'
                }`}
              >
                <span className="block text-black">Dense Embeddings</span>
                <span className="mt-0.5 block truncate">{healthInfo.dense_embeddings.engine}</span>
              </div>
            )}
          </div>
        )}
        {healthErr ? (
          <p className="mt-4 border-2 border-black bg-[#ffe5ea] p-3 text-xs font-bold text-[#881337]">{healthErr}</p>
        ) : healthInfo?.ocr ? (
          <div className="mt-4">
            <p className="mb-2 inline-flex items-center gap-1.5 font-mono text-[11px] font-bold text-black uppercase">
              <Cpu className="size-3.5" aria-hidden /> Optional OCR Engines Detected
            </p>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
              {Object.entries(healthInfo.ocr).map(([engine, available]) => (
                <div
                  key={engine}
                  className={`border-2 border-black p-2.5 font-mono text-[10px] font-bold uppercase ${
                    available ? 'bg-[#2ee6a6] text-black' : 'bg-[#f6f6f4] text-slate-600'
                  }`}
                >
                  <span className="block truncate text-black">{engine.replace(/_/g, ' ')}</span>
                  <span className="mt-0.5 block">{available ? 'READY' : 'NOT INSTALLED'}</span>
                </div>
              ))}
            </div>
          </div>
        ) : null}
      </section>

      <section className="td-card bg-[#d9fcef] p-5 text-xs text-black">
        <p className="inline-flex items-center gap-2 font-bold uppercase">
          <ShieldCheck className="size-4" aria-hidden /> Security &amp; API Keys
        </p>
        <p className="mt-1.5 leading-relaxed">
          All keys are read strictly server-side from environment variables and never exposed to the browser:
          <code> GEMINI_API_KEY</code> enables <strong>Gemini LLM analysis</strong>, <strong>Gemini Vision OCR</strong>{' '}
          for scanned PDFs, and <strong>dense embeddings</strong>; <code>SUPABASE_URL</code> +{' '}
          <code>SUPABASE_SERVICE_ROLE_KEY</code> enable shared cross-device Postgres workspace storage (run{' '}
          <code>supabase_schema.sql</code> once in Supabase SQL Editor).
        </p>
      </section>
    </main>
  )
}
