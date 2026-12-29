import {
  BarChart3,
  Bell,
  ChevronLeft,
  ChevronRight,
  ClipboardCheck,
  FileDown,
  FilePlus2,
  FolderKanban,
  GitCompareArrows,
  HelpCircle,
  History,
  LayoutDashboard,
  Menu,
  Search,
  Settings,
  User,
  X,
} from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { listTenders } from '../api'
import type { TenderSummaryItem } from '../types'
import type { HealthState } from '../useApiHealth'

export type AppRoute =
  | 'dashboard'
  | 'workspace'
  | 'upload'
  | 'history'
  | 'review'
  | 'reports'
  | 'tender'
  | 'eval'
  | 'settings'
  | 'help'

interface NavItem {
  key: AppRoute
  label: string
  Icon: typeof LayoutDashboard
  demoVisible?: boolean
  badge?: number
}

const ROUTE_META: Record<AppRoute, { title: string; breadcrumb: string }> = {
  dashboard: { title: 'Overview', breadcrumb: 'Workspace / Overview' },
  workspace: { title: 'My Tenders', breadcrumb: 'Workspace / My Tenders' },
  upload: { title: 'New Analysis', breadcrumb: 'Workspace / New Tender Analysis' },
  history: { title: 'Analysis History', breadcrumb: 'Workspace / Analysis History' },
  review: { title: 'Review Queue', breadcrumb: 'Workspace / Human Review Queue' },
  reports: { title: 'Reports & Exports', breadcrumb: 'Workspace / Reports & Exports' },
  tender: { title: 'Tender Impact', breadcrumb: 'Workspace / Active Tender' },
  eval: { title: 'AI Evaluation', breadcrumb: 'Workspace / Benchmark & Eval' },
  settings: { title: 'Settings', breadcrumb: 'System / Settings' },
  help: { title: 'Help & Support', breadcrumb: 'System / Help & Support' },
}

const HEALTH_STYLE: Record<HealthState, { bg: string; label: string }> = {
  checking: { bg: 'bg-[#fff8cc]', label: 'CONNECTING' },
  online: { bg: 'bg-[#2ee6a6]', label: 'API ONLINE' },
  offline: { bg: 'bg-[#ff3b5c] text-white', label: 'API OFFLINE' },
}

function TenderDeltaLogo({ collapsed }: { collapsed: boolean }) {
  if (collapsed) {
    return (
      <span className="inline-flex border-2 border-black shadow-[3px_3px_0_#0a0a0a]">
        <span className="bg-black px-2 py-1 font-display text-sm tracking-tight text-white">T</span>
        <span className="bg-[#ff5ca8] px-1.5 py-1 font-display text-sm tracking-tight text-black">Δ</span>
      </span>
    )
  }
  return (
    <span className="inline-flex items-stretch border-2 border-black bg-white shadow-[3px_3px_0_#0a0a0a]">
      <span className="bg-black px-2.5 py-1 font-display text-[15px] leading-none tracking-tight text-white flex items-center">
        TENDER
      </span>
      <span className="bg-[#ff5ca8] px-2.5 py-1 font-display text-[15px] leading-none tracking-tight text-black flex items-center">
        DELTA
      </span>
    </span>
  )
}

export function AppShell({
  route,
  health,
  isDemo,
  hasActiveTender,
  activeTenderName,
  pendingReviewTotal,
  reviewerName,
  onNavigate,
  onOpenTender,
  children,
}: {
  route: AppRoute
  health: HealthState
  isDemo: boolean
  hasActiveTender: boolean
  activeTenderName?: string | null
  pendingReviewTotal: number
  reviewerName: string
  onNavigate: (next: AppRoute) => void
  onOpenTender: (tenderId: string, filename: string) => void
  children: ReactNode
}) {
  const [collapsed, setCollapsed] = useState(false)
  const [mobileOpen, setMobileOpen] = useState(false)
  const [searchOpen, setSearchOpen] = useState(false)
  const [searchQuery, setSearchQuery] = useState('')
  const [notifOpen, setNotifOpen] = useState(false)
  const [tendersCache, setTendersCache] = useState<TenderSummaryItem[]>([])
  const searchRef = useRef<HTMLDivElement>(null)
  const notifRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!searchOpen && !notifOpen) return
    const controller = new AbortController()
    listTenders(controller.signal)
      .then((rows) => {
        if (!controller.signal.aborted) setTendersCache(rows)
      })
      .catch(() => {
        // Silently ignore background search/notification refresh failures
      })
    return () => controller.abort()
  }, [searchOpen, notifOpen])

  useEffect(() => {
    function handleOutside(event: MouseEvent) {
      if (searchRef.current && !searchRef.current.contains(event.target as Node)) {
        setSearchOpen(false)
      }
      if (notifRef.current && !notifRef.current.contains(event.target as Node)) {
        setNotifOpen(false)
      }
    }
    document.addEventListener('mousedown', handleOutside)
    return () => document.removeEventListener('mousedown', handleOutside)
  }, [])

  const navPrimary: NavItem[] = [
    { key: 'dashboard', label: 'Overview', Icon: LayoutDashboard },
    { key: 'workspace', label: 'My Tenders', Icon: FolderKanban },
    { key: 'upload', label: 'New Analysis', Icon: FilePlus2, demoVisible: true },
    { key: 'history', label: 'Analysis History', Icon: History },
    {
      key: 'review',
      label: 'Review Queue',
      Icon: ClipboardCheck,
      badge: pendingReviewTotal > 0 ? pendingReviewTotal : undefined,
    },
    { key: 'reports', label: 'Reports & Exports', Icon: FileDown },
    { key: 'eval', label: 'AI Evaluation', Icon: BarChart3 },
  ]

  const navSystem: NavItem[] = [
    { key: 'settings', label: 'Settings', Icon: Settings, demoVisible: true },
    { key: 'help', label: 'Help & Support', Icon: HelpCircle, demoVisible: true },
  ]

  const visiblePrimary = navPrimary
  const visibleSystem = navSystem

  const filteredMatches = searchQuery.trim()
    ? tendersCache.filter((t) => {
        const q = searchQuery.trim().toLowerCase()
        return (
          t.filename.toLowerCase().includes(q) ||
          t.tender_id.toLowerCase().includes(q) ||
          t.overall_risk_level.toLowerCase().includes(q)
        )
      })
    : tendersCache.slice(0, 5)

  const alertItems = tendersCache.filter(
    (t) => t.pending_reviews_count > 0 || t.high_risk_count > 0,
  )

  const meta = ROUTE_META[route]
  const hs = HEALTH_STYLE[health]

  function go(next: AppRoute) {
    setMobileOpen(false)
    onNavigate(next)
  }

  function renderNavButton(item: NavItem) {
    const active = route === item.key
    const Icon = item.Icon
    return (
      <button
        key={item.key}
        type="button"
        onClick={() => go(item.key)}
        aria-current={active ? 'page' : undefined}
        title={collapsed ? item.label : undefined}
        className={`group flex w-full items-center gap-3 border-2 px-3 py-2.5 text-left text-xs font-bold tracking-wide uppercase transition-all ${
          active
            ? 'border-black bg-[#ff5ca8] text-black shadow-[3px_3px_0_#0a0a0a]'
            : 'border-transparent text-slate-800 hover:border-black hover:bg-[#fff8cc]'
        } ${collapsed ? 'justify-center px-2' : ''}`}
      >
        <Icon className="size-4 shrink-0" aria-hidden />
        {!collapsed && <span className="min-w-0 flex-1 truncate">{item.label}</span>}
        {!collapsed && item.badge !== undefined && (
          <span className="border-[1.5px] border-black bg-[#ffe14d] px-1.5 py-0.5 font-mono text-[10px] font-bold text-black">
            {item.badge}
          </span>
        )}
      </button>
    )
  }

  const sidebarBody = (
    <div className="flex h-full flex-col bg-white">
      {/* Brand header */}
      <div className={`flex h-16 shrink-0 items-center border-b-2 border-black px-4 ${collapsed ? 'justify-center px-2' : 'justify-between'}`}>
        <button
          type="button"
          onClick={() => go('dashboard')}
          className="focus-visible:outline-2 focus-visible:outline-[#ff5ca8]"
          aria-label="TenderDelta Home"
        >
          <TenderDeltaLogo collapsed={collapsed} />
        </button>
        <button
          type="button"
          onClick={() => setMobileOpen(false)}
          className="border-2 border-black bg-white p-1 text-black lg:hidden"
          aria-label="Close navigation"
        >
          <X className="size-4" aria-hidden />
        </button>
      </div>

      {/* Nav links */}
      <nav className="flex-1 space-y-5 overflow-y-auto px-3 py-4" aria-label="Sidebar navigation">
        <div className="space-y-1.5">
          {!collapsed && (
            <p className="px-2 font-mono text-[10px] font-bold tracking-widest text-slate-500 uppercase">
              Workspace
            </p>
          )}
          {visiblePrimary.map(renderNavButton)}
          {hasActiveTender && (
            <button
              type="button"
              onClick={() => go('tender')}
              title={collapsed ? activeTenderName || 'Active Tender' : undefined}
              className={`flex w-full items-center gap-3 border-2 px-3 py-2.5 text-left text-xs font-bold tracking-wide uppercase transition-all ${
                route === 'tender'
                  ? 'border-black bg-[#0a0a0a] text-white shadow-[3px_3px_0_#ff5ca8]'
                  : 'border-black bg-[#d9fcef] text-black hover:bg-[#2ee6a6]'
              } ${collapsed ? 'justify-center px-2' : ''}`}
            >
              <GitCompareArrows className="size-4 shrink-0" aria-hidden />
              {!collapsed && (
                <span className="min-w-0 flex-1 truncate">
                  {activeTenderName || 'Active Tender'}
                </span>
              )}
            </button>
          )}
        </div>

        <div className="space-y-1.5 border-t-2 border-dashed border-black/25 pt-4">
          {!collapsed && (
            <p className="px-2 font-mono text-[10px] font-bold tracking-widest text-slate-500 uppercase">
              System
            </p>
          )}
          {visibleSystem.map(renderNavButton)}
        </div>
      </nav>

      {/* Bottom Profile + Collapse Toggle */}
      <div className="border-t-2 border-black bg-[#f6f6f4] p-3 space-y-2.5">
        <button
          type="button"
          onClick={() => go('settings')}
          className={`flex w-full items-center gap-2.5 border-2 border-black bg-white p-2 text-left hover:bg-[#fff0f7] ${
            collapsed ? 'justify-center p-1.5' : ''
          }`}
        >
          <span className="flex size-8 shrink-0 items-center justify-center border-2 border-black bg-[#ffe14d] text-black">
            <User className="size-4" aria-hidden />
          </span>
          {!collapsed && (
            <span className="min-w-0 flex-1">
              <span className="block truncate text-xs font-bold text-black">
                {reviewerName || 'Bid Reviewer'}
              </span>
              <span className="block font-mono text-[10px] text-slate-600 uppercase">
                {isDemo ? 'Browser Storage' : 'Local Workspace'}
              </span>
            </span>
          )}
        </button>

        <button
          type="button"
          onClick={() => setCollapsed((c) => !c)}
          className="hidden w-full items-center justify-center gap-1.5 border-2 border-black bg-white py-1.5 font-mono text-[10px] font-bold text-black uppercase hover:bg-[#ffe14d] lg:flex"
          aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
        >
          {collapsed ? <ChevronRight className="size-3.5" aria-hidden /> : <ChevronLeft className="size-3.5" aria-hidden />}
          {!collapsed && 'Collapse'}
        </button>
      </div>
    </div>
  )

  return (
    <div className="flex min-h-dvh w-full">
      {/* Desktop Sticky Sidebar */}
      <aside
        className={`hidden shrink-0 border-r-2 border-black bg-white transition-[width] duration-150 lg:sticky lg:top-0 lg:block lg:h-dvh ${
          collapsed ? 'w-[76px]' : 'w-[252px]'
        }`}
      >
        {sidebarBody}
      </aside>

      {/* Mobile Drawer Overlay */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div className="fixed inset-0 bg-black/45" onClick={() => setMobileOpen(false)} aria-hidden />
          <aside className="relative z-10 h-full w-64 border-r-2 border-black bg-white shadow-[6px_0_0_#0a0a0a]">
            {sidebarBody}
          </aside>
        </div>
      )}

      {/* Main Column */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Top Bar */}
        <header className="sticky top-0 z-20 flex h-16 shrink-0 items-center justify-between gap-3 border-b-2 border-black bg-white px-4 sm:px-6">
          <div className="flex min-w-0 items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="border-2 border-black bg-white p-1.5 text-black hover:bg-[#ffe14d] lg:hidden"
              aria-label="Open navigation menu"
            >
              <Menu className="size-5" aria-hidden />
            </button>
            <div className="min-w-0">
              <p className="hidden truncate font-mono text-[10px] font-bold tracking-widest text-slate-500 uppercase sm:block">
                {meta.breadcrumb}
              </p>
              <p className="truncate font-display text-base tracking-tight text-black uppercase sm:text-lg">
                {route === 'tender' && activeTenderName ? activeTenderName : meta.title}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 sm:gap-3">
            {/* Global Search */}
            <div ref={searchRef} className="relative hidden md:block">
                <Search
                  className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-black"
                  aria-hidden
                />
                <input
                  type="search"
                  placeholder="Search tenders…"
                  value={searchQuery}
                  onFocus={() => setSearchOpen(true)}
                  onChange={(e) => {
                    setSearchQuery(e.target.value)
                    setSearchOpen(true)
                  }}
                  className="w-48 border-2 border-black bg-[#f6f6f4] py-1.5 pr-3 pl-8 text-xs font-medium text-black placeholder:text-slate-500 focus:bg-white lg:w-64"
                />
                {searchOpen && (
                  <div className="absolute right-0 mt-2 w-80 border-2 border-black bg-white shadow-[5px_5px_0_#0a0a0a]">
                    <p className="border-b-2 border-black bg-[#ffe14d] px-3 py-1.5 font-mono text-[10px] font-bold text-black uppercase">
                      Quick Jump · {filteredMatches.length} result{filteredMatches.length === 1 ? '' : 's'}
                    </p>
                    {filteredMatches.length === 0 ? (
                      <p className="p-3 text-xs text-slate-600">No stored tenders match.</p>
                    ) : (
                      <ul className="max-h-64 divide-y divide-black/15 overflow-y-auto">
                        {filteredMatches.map((t) => (
                          <li key={t.tender_id}>
                            <button
                              type="button"
                              onClick={() => {
                                setSearchOpen(false)
                                setSearchQuery('')
                                onOpenTender(t.tender_id, t.filename)
                              }}
                              className="flex w-full items-center justify-between gap-2 px-3 py-2.5 text-left text-xs hover:bg-[#fff0f7]"
                            >
                              <span className="min-w-0 flex-1">
                                <span className="block truncate font-bold text-black">{t.filename}</span>
                                <span className="font-mono text-[10px] text-slate-500">{t.tender_id}</span>
                              </span>
                              <span className="shrink-0 border border-black bg-white px-1.5 py-0.5 font-mono text-[10px] font-bold text-black">
                                {t.overall_risk_level}
                              </span>
                            </button>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}
              </div>

            {/* API Health Pill */}
            <span
              className={`hidden items-center gap-1.5 border-2 border-black px-2 py-1 font-mono text-[10px] font-bold uppercase sm:inline-flex ${hs.bg}`}
            >
              <span className="size-1.5 rounded-full bg-current" aria-hidden />
              {hs.label}
            </span>

            {/* Notifications Popover */}
            <div ref={notifRef} className="relative">
                <button
                  type="button"
                  onClick={() => setNotifOpen((o) => !o)}
                  aria-label="Notifications"
                  className="relative border-2 border-black bg-white p-2 text-black hover:bg-[#ffe14d]"
                >
                  <Bell className="size-4" aria-hidden />
                  {pendingReviewTotal > 0 && (
                    <span className="absolute -top-1.5 -right-1.5 flex min-w-4 items-center justify-center border border-black bg-[#ff3b5c] px-1 font-mono text-[9px] font-bold text-white">
                      {pendingReviewTotal > 99 ? '99+' : pendingReviewTotal}
                    </span>
                  )}
                </button>
                {notifOpen && (
                  <div className="absolute right-0 mt-2 w-80 border-2 border-black bg-white shadow-[5px_5px_0_#0a0a0a]">
                    <div className="flex items-center justify-between border-b-2 border-black bg-[#ff5ca8] px-3 py-1.5">
                      <span className="font-mono text-[10px] font-bold text-black uppercase">
                        Action Alerts
                      </span>
                      <button
                        type="button"
                        onClick={() => {
                          setNotifOpen(false)
                          go('review')
                        }}
                        className="font-mono text-[10px] font-bold text-black underline"
                      >
                        Review Queue
                      </button>
                    </div>
                    {alertItems.length === 0 ? (
                      <p className="p-3 text-xs text-slate-600">No pending reviews or high-risk alerts.</p>
                    ) : (
                      <ul className="max-h-64 divide-y divide-black/15 overflow-y-auto">
                        {alertItems.map((t) => (
                          <li key={t.tender_id}>
                            <button
                              type="button"
                              onClick={() => {
                                setNotifOpen(false)
                                onOpenTender(t.tender_id, t.filename)
                              }}
                              className="block w-full px-3 py-2.5 text-left text-xs hover:bg-[#fff8cc]"
                            >
                              <p className="truncate font-bold text-black">{t.filename}</p>
                              <p className="mt-0.5 font-mono text-[10px] text-slate-600">
                                {t.pending_reviews_count} pending review · {t.high_risk_count} high/critical
                              </p>
                            </button>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}
              </div>

            {/* Help shortcut */}
            <button
              type="button"
              onClick={() => go('help')}
              aria-label="Help & Support"
              className="hidden border-2 border-black bg-white p-2 text-black hover:bg-[#ffe14d] sm:inline-flex"
            >
              <HelpCircle className="size-4" aria-hidden />
            </button>

            {/* Primary CTA */}
            {route !== 'upload' && (
              <button
                type="button"
                onClick={() => go('upload')}
                className="td-btn-primary inline-flex items-center gap-1.5 px-3 py-1.5 text-xs uppercase sm:px-3.5 sm:py-2"
              >
                <FilePlus2 className="size-3.5" aria-hidden />
                <span className="max-sm:hidden">New Analysis</span>
              </button>
            )}
          </div>
        </header>

        {/* Main Content Slot */}
        <div className="flex flex-1 flex-col">{children}</div>
      </div>
    </div>
  )
}
