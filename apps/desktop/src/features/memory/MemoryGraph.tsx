/**
 * Visual memory graph (Maya-style synapse board).
 *
 * Nodes are real memory items from the runtime; edges connect each memory to
 * the core and to same-kind siblings. Counts are computed from the loaded
 * items — an empty graph shows a real zero, never decorative fake neurons.
 */
import { useCallback, useEffect, useMemo, useState } from 'react'
import type { MemoryItem, Transport } from '../../lib/ipc'
import './graph.css'

export interface MemoryGraphProps { transport: Transport }

const KIND_COLOR: Record<MemoryItem['kind'], string> = {
  fact: '#22d3ee', preference: '#7c5cfc', project: '#34d399', other: '#f59e0b',
}
const KIND_LABEL: Record<MemoryItem['kind'], string> = {
  fact: 'তথ্য', preference: 'পছন্দ', project: 'প্রকল্প', other: 'নোট',
}

/** Deterministic circular layout — same data, same picture, every render. */
export function graphLayout(items: MemoryItem[], width = 640, height = 380) {
  const cx = width / 2
  const cy = height / 2
  const radius = Math.min(width, height) / 2 - 70
  const nodes = items.map((item, index) => {
    const angle = (index / Math.max(items.length, 1)) * Math.PI * 2 - Math.PI / 2
    return {
      item,
      x: cx + radius * Math.cos(angle),
      y: cy + radius * Math.sin(angle),
    }
  })
  const edges: { from: number; to: number }[] = []
  for (let i = 0; i < items.length; i += 1) {
    const current = items[i]
    if (!current) continue
    edges.push({ from: i, to: -1 }) // spoke to the core
    const next = items[(i + 1) % Math.max(items.length, 1)]
    if (next && current.kind === next.kind && items.length > 1) {
      edges.push({ from: i, to: (i + 1) % items.length })
    }
  }
  return { nodes, edges, cx, cy }
}

export default function MemoryGraph({ transport }: MemoryGraphProps) {
  const [items, setItems] = useState<MemoryItem[] | null>(null)
  const [failed, setFailed] = useState(false)

  const load = useCallback(async () => {
    try {
      const reply = await transport.call<{ items?: MemoryItem[] }>('MemoryManage', { action: 'list' })
      if (!reply.ok || !reply.result) { setFailed(true); setItems(null); return }
      setFailed(false)
      setItems(reply.result.items ?? [])
    } catch {
      setFailed(true); setItems(null)
    }
  }, [transport])

  useEffect(() => { void load() }, [load])

  const layout = useMemo(() => graphLayout(items ?? []), [items])
  const facts = (items ?? []).filter((i) => i.kind === 'fact').length
  const kinds = useMemo(() => {
    const counts: Record<MemoryItem['kind'], number> = { fact: 0, preference: 0, project: 0, other: 0 }
    for (const item of items ?? []) counts[item.kind] = (counts[item.kind] ?? 0) + 1
    return counts
  }, [items])

  return (
    <section className="mgraph" aria-labelledby="mgraph-title">
      <header className="mgraph-head">
        <div>
          <p className="mgraph-eyebrow">SYNAPSE MAP · AURA</p>
          <h3 id="mgraph-title">মেমোরি গ্রাফ</h3>
        </div>
        <div className="mgraph-stats" role="status">
          <b>{(items ?? []).length}</b><span>SYNAPSES</span>
          <b>{new Set((items ?? []).map((i) => i.kind)).size}</b><span>NEURONS</span>
          <b>{facts}</b><span>FACTS</span>
        </div>
      </header>

      {failed && <p className="mgraph-error" role="alert">মেমোরি লোড করা যায়নি — গ্রাফ খালি দেখানো হচ্ছে, কোনো বানানো সংযোগ নয়।</p>}
      {!failed && items !== null && items.length === 0 && (
        <p className="mgraph-empty">এখনো কোনো মেমোরি নেই। চ্যাটে “মনে রাখো …” বললে এখানে সিন্যাপস জুড়ে যাবে।</p>
      )}

      {items !== null && items.length > 0 && (
        <div className="mgraph-canvas">
          <svg viewBox="0 0 640 380" role="img" aria-label={`${items.length} টি মেমোরির সিন্যাপস মানচিত্র`}>
            <defs>
              <radialGradient id="mgraph-core" cx="50%" cy="45%">
                <stop offset="0" stopColor="#67e8f9" /><stop offset="1" stopColor="#22d3ee" stopOpacity=".6" />
              </radialGradient>
              <filter id="mgraph-glow"><feGaussianBlur stdDeviation="3" result="b" />
                <feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge></filter>
            </defs>
            {layout.edges.map((edge, index) => {
              const from = edge.to === -1 ? { x: layout.cx, y: layout.cy } : layout.nodes[edge.to]
              const to = layout.nodes[edge.from]
              if (!from || !to) return null
              return <line key={index} x1={from.x} y1={from.y} x2={to.x} y2={to.y}
                stroke="rgba(103,232,249,.28)" strokeWidth={edge.to === -1 ? 1.4 : 1} />
            })}
            <circle cx={layout.cx} cy={layout.cy} r="30" fill="url(#mgraph-core)" filter="url(#mgraph-glow)" />
            <text x={layout.cx} y={layout.cy + 4} textAnchor="middle" fontSize="11" fill="#06202c" fontWeight="700">AURA</text>
            {layout.nodes.map(({ item, x, y }) => (
              <g key={item.id} filter="url(#mgraph-glow)">
                <circle cx={x} cy={y} r="9" fill={KIND_COLOR[item.kind]} fillOpacity=".9" />
                <text x={x} y={y + 22} textAnchor="middle" fontSize="10" fill="#94a3b8">
                  {item.text.length > 16 ? `${item.text.slice(0, 15)}…` : item.text}
                </text>
              </g>
            ))}
          </svg>
        </div>
      )}

      <ul className="mgraph-legend">
        {(Object.keys(KIND_LABEL) as MemoryItem['kind'][]).map((kind) => (
          <li key={kind}><i style={{ background: KIND_COLOR[kind] }} />{KIND_LABEL[kind]} ({kinds[kind]})</li>
        ))}
      </ul>
    </section>
  )
}
