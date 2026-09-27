// (c) Baseline: the existing @xyflow/react stack with the galaxy (radial) positions. Every star, label, card and
// edge is a DOM/SVG element. Semantic zoom via CSS classes + a counter-scaled label size; label collisions are
// resolved with the shared placer when a pan/zoom ends (DOM can't afford it every frame).
import { Handle, Position, ReactFlow, ReactFlowProvider, useReactFlow, useStore, type Edge, type Node, type NodeProps } from '@xyflow/react'
import '@xyflow/react/dist/base.css'
import { memo, useCallback, useEffect, useImperativeHandle, useMemo, useRef, useState, type Ref, type RefObject } from 'react'
import { BRIGHT, hue, pathToRoot, placeLabels, spawnDone, spawnState, STATE_LABEL, zoomLevels, zoomName, type Model, type RNode, type Spawn } from '../scene.ts'
import { MAX_K, MIN_K, type View } from './types.ts'

type Side = 'r' | 'l' | 'b' | 't'
type StarData = { n: RNode; label: Side | null; cls: string }
type StarNode = Node<StarData, 'star'>
type NebData = { h: string; r: number }
type NebNode = Node<NebData, 'nebula'>

const Star = memo(function Star({ data }: NodeProps<StarNode>) {
  const n = data.n
  const d = Math.min(n.depth, 4)
  return (
    <div className={`fstar fd${d} fs-${n.state} ${data.label ? `has-label side-${data.label}` : ''} ${data.cls}`} style={{ ['--h' as string]: hue(n.subject), ['--b' as string]: n.depth <= 2 ? 1 : BRIGHT[n.state] }}>
      <Handle type="target" position={Position.Top} className="fh" isConnectable={false} />
      <Handle type="source" position={Position.Top} className="fh" isConnectable={false} />
      <span className="fstar__dot" />
      {data.label && n.depth === 3 ? (
        <span className="fstar__card">
          <span className={`fglyph fglyph--${n.state}`} />
          <span className="fstar__title">{n.title}</span>
          <span className="fstar__state">{STATE_LABEL[n.state]}</span>
        </span>
      ) : null}
      {data.label ? <span className="fstar__label">{n.title}</span> : null}
    </div>
  )
})

const Nebula = memo(function Nebula({ data }: NodeProps<NebNode>) {
  return <div className="fneb" style={{ width: data.r * 2.7, height: data.r * 2.7, ['--h' as string]: data.h }} />
})

const nodeTypes = { star: Star, nebula: Nebula }

export type FlowHandle = { getView(): View; setView(v: View, ms?: number): void }

/** Zoom class + counter-scale variable written straight to the wrapper, so zooming never re-renders <ReactFlow>. */
function ZoomClass({ wrap }: { wrap: RefObject<HTMLDivElement | null> }) {
  const k = useStore(s => s.transform[2])
  useEffect(() => {
    const el = wrap.current
    if (!el) return
    el.className = `flowgal is-${zoomName(k)}`
    el.style.setProperty('--inv', String(1 / k))
  }, [k, wrap])
  return null
}

function Inner({ model, spawn, selected, onSelect, handle }: { model: Model; spawn: Spawn | null; selected: string | null; onSelect: (id: string | null) => void; handle: Ref<FlowHandle> }) {
  const rf = useReactFlow()
  const wrap = useRef<HTMLDivElement>(null)
  const [hover, setHover] = useState<string | null>(null)
  const [labels, setLabels] = useState<Map<string, Side>>(new Map())
  const [now, setNow] = useState(0)
  const ctx = useMemo(() => document.createElement('canvas').getContext('2d')!, [])

  useImperativeHandle(handle, () => ({
    getView() {
      const { x, y, zoom } = rf.getViewport()
      const r = wrap.current!.getBoundingClientRect()
      return { cx: (r.width / 2 - x) / zoom, cy: (r.height / 2 - y) / zoom, k: zoom }
    },
    setView(v, ms = 0) {
      const r = wrap.current!.getBoundingClientRect()
      rf.setViewport({ x: r.width / 2 - v.cx * v.k, y: r.height / 2 - v.cy * v.k, zoom: v.k }, { duration: ms })
      if (ms === 0) setTimeout(recomputeLabels, 0)
    },
  }))

  // spawn: re-render positions every frame until done
  useEffect(() => {
    if (!spawn) return
    let raf = requestAnimationFrame(function f(t) {
      setNow(t)
      if (!spawnDone(spawn, t)) raf = requestAnimationFrame(f)
    })
    return () => cancelAnimationFrame(raf)
  }, [spawn])

  const recomputeLabels = useCallback(() => {
    const el = wrap.current
    if (!el) return
    const { x, y, zoom } = rf.getViewport()
    const r = el.getBoundingClientRect()
    const forced = new Set<string>(hover ? pathToRoot(model, hover) : [])
    if (selected) forced.add(selected)
    const toS = (n: RNode) => ({ x: n.x * zoom + x, y: n.y * zoom + y })
    const placed = placeLabels(ctx, model, toS, r.width, r.height, zoomLevels(zoom), forced)
    const side = new Map<string, Side>()
    for (const p of placed) {
      const s = toS(p.n)
      const mx = p.x + p.w / 2
      side.set(p.n.id, p.kind === 'card' || p.kind === 'subject' ? (p.y + p.h / 2 < s.y ? 't' : 'b') : mx > s.x + 4 && p.x > s.x ? 'r' : mx < s.x - 4 && p.x + p.w < s.x ? 'l' : p.y > s.y ? 'b' : 't')
    }
    setLabels(side)
  }, [rf, ctx, model, hover, selected])
  useEffect(recomputeLabels, [recomputeLabels])

  const path = useMemo(() => (hover ? new Set(pathToRoot(model, hover)) : null), [model, hover])
  const linked = useMemo(() => {
    const s = new Set<string>()
    if (hover) for (const [a, b] of model.links) {
      if (a.id === hover) s.add(b.id)
      if (b.id === hover) s.add(a.id)
    }
    return s
  }, [model, hover])

  const nodes: (StarNode | NebNode)[] = useMemo(() => {
    const out: (StarNode | NebNode)[] = model.subjects.map(s => ({
      id: `neb-${s.id}`,
      type: 'nebula',
      position: { x: s.cx, y: s.cy },
      data: { h: hue(s.s), r: s.r },
      selectable: false,
      draggable: false,
      zIndex: -1,
      style: { pointerEvents: 'none' as const },
    }))
    for (const n of model.nodes) {
      const st = spawnState(spawn, n.id, n.x, n.y, now)
      let cls = ''
      if (path) cls = path.has(n.id) ? 'is-path' : linked.has(n.id) ? 'is-linked' : 'is-dim'
      if (n.id === selected) cls += ' is-selected'
      if (st.a < 1) cls += ' is-spawning'
      out.push({ id: n.id, type: 'star', position: { x: st.x, y: st.y }, data: { n, label: labels.get(n.id) ?? null, cls }, zIndex: 5 - n.depth })
    }
    return out
  }, [model, spawn, now, labels, path, linked, selected])

  const edges: Edge[] = useMemo(() => {
    const out: Edge[] = []
    for (const [a, b] of model.treeEdges) {
      const on = path?.has(a.id) && path.has(b.id)
      out.push({ id: `t${a.id}|${b.id}`, source: a.id, target: b.id, type: 'straight', className: `fe fe--tree${a.depth === 0 ? ' fe--spoke' : ''}${on ? ' is-path' : path ? ' is-dim' : ''}`, style: { ['--h' as string]: hue(b.subject) }, focusable: false, selectable: false })
    }
    for (const [a, b] of model.links) {
      const on = hover === a.id || hover === b.id
      out.push({ id: `x${a.id}|${b.id}`, source: a.id, target: b.id, type: 'simplebezier', className: `fe fe--cross${on ? ' is-linked' : path ? ' is-dim' : ''}`, focusable: false, selectable: false })
    }
    return out
  }, [model, path, hover])

  const onNodeClick = useCallback((_: unknown, n: Node) => n.type === 'star' && onSelect(n.id), [onSelect])
  const onPaneClick = useCallback(() => onSelect(null), [onSelect])
  const onEnter = useCallback((_: unknown, n: Node) => n.type === 'star' && setHover(n.id), [])
  const onLeave = useCallback(() => setHover(null), [])

  return (
    <div ref={wrap} className="flowgal is-far">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        nodeOrigin={[0.5, 0.5]}
        colorMode="dark"
        minZoom={MIN_K}
        maxZoom={MAX_K}
        nodesDraggable={false}
        nodesConnectable={false}
        elementsSelectable={false}
        proOptions={{ hideAttribution: true }}
        onlyRenderVisibleElements={new URLSearchParams(location.search).has('vis')}
        onMoveEnd={recomputeLabels}
        onNodeClick={onNodeClick}
        onPaneClick={onPaneClick}
        onNodeMouseEnter={onEnter}
        onNodeMouseLeave={onLeave}
      >
        <ZoomClass wrap={wrap} />
      </ReactFlow>
    </div>
  )
}

export function FlowGalaxy(props: { model: Model; spawn: Spawn | null; selected: string | null; onSelect: (id: string | null) => void; handle: Ref<FlowHandle> }) {
  return (
    <ReactFlowProvider>
      <Inner {...props} />
    </ReactFlowProvider>
  )
}
