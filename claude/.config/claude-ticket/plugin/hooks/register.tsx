import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register, Timer } from 'claude-code'

import type { PaneState, Picture, Plan, Ticket } from '../types'
import { planSvg } from './graph'
import type { CellBox } from './graph'
import { loadTicket } from './ticket'

const PANE = 'ticket'
const PANE_KEYS = ['h', 'j', 'k', 'l', 'g', 'G', 'd', 'u', 'q']
const SCROLL_ACTION: Record<string, string> = {
  j: 'pane:scrollDown',
  k: 'pane:scrollUp',
  d: 'pane:pageDown',
  u: 'pane:pageUp',
}

const INITIAL: PaneState = { view: 'spec', isAwaitingSecondG: false }
const pane = atom({ plugin: 'ticket', key: 'pane' } as const, INITIAL, {
  shape: 'pane-2',
})
const NO_PICTURE: Picture = { png: '', columns: 0, rows: 0 }
const picture = atom({ plugin: 'ticket', key: 'drawing' } as const, NO_PICTURE)
const isPictureHidden = atom({ plugin: 'ticket', key: 'isPictureHidden' } as const, false)
const NO_TICKET: Ticket = { spec: '', plan: { subplans: [] }, signature: '' }
const ticket = atom({ plugin: 'ticket', key: 'ticket' } as const, NO_TICKET)
const REPAINT_GAP_MS = 150
const POLL_MS = 2000

const refreshTicket = async ($: EngineInterface): Promise<void> => {
  const current = await read($, ticket)
  const loaded = await loadTicket($, current)
  if (loaded !== current) await update($, ticket, () => loaded)
}

const refreshOpenPane = async ($: EngineInterface): Promise<void> => {
  const panes = await $.ui.panes()
  if (panes.some(open => open.id === PANE)) await refreshTicket($)
}

// kitty through tmux drops a picture sent again under its id until its cells are written again.
const remountPicture = async (
  $: EngineInterface,
  change: (current: Picture) => Picture,
): Promise<void> => {
  await update($, isPictureHidden, () => true)
  await update($, picture, change)
  await $.clock.sleep(REPAINT_GAP_MS)
  await update($, isPictureHidden, () => false)
}

const redrawPicture = async (
  $: EngineInterface,
  plan: Plan,
  box: CellBox,
  isStillWanted: () => boolean,
): Promise<void> => {
  const rendered = await $.process.run(['sh', '-c', 'rsvg-convert | base64 -w0'], {
    stdin: planSvg(plan, box),
  })
  if (rendered.exitCode !== 0) {
    $.ui.toast(`rsvg-convert failed: ${rendered.stderr}`)

    return
  }
  if (!isStillWanted()) return
  await remountPicture($, () => ({ png: rendered.stdout, ...box }))
}

const togglePane = async ($: EngineInterface): Promise<void> => {
  const panes = await $.ui.panes()
  if (panes.some(open => open.id === PANE && open.isFocused)) {
    await $.ui.close({ id: PANE })

    return
  }
  await refreshTicket($)
  await $.ui.open({
    id: PANE,
    title: 'Ticket',
    focus: true,
    columns: 400,
    rows: 200,
    backgroundColor: 'transparent',
  })
}

export const register: Register = on => {
  let drawn = ''
  let poll: Timer | undefined

  on('session.start', ($, e, next) => {
    poll?.cancel()
    poll = $.clock.every(POLL_MS, () => void refreshOpenPane($))

    return next(e)
  })

  on('ui.key', { key: 'i', meta: true }, async $ => {
    await togglePane($)

    return {}
  })

  on('ui.key', { component: 'Pane', requestId: PANE, key: PANE_KEYS }, async ($, e, next) => {
    if (e.key === 'q') {
      await $.ui.close({ id: PANE })

      return {}
    }
    const current = await read($, pane)
    if (current.view === 'plan') return {}

    if (e.key === 'G' || e.shift === true) return next({ ...e, action: 'pane:bottom' })
    if (e.key === 'g') {
      await update($, pane, latest => ({
        ...latest,
        isAwaitingSecondG: !latest.isAwaitingSecondG,
      }))

      return current.isAwaitingSecondG ? next({ ...e, action: 'pane:top' }) : {}
    }
    if (current.isAwaitingSecondG) {
      await update($, pane, latest => ({ ...latest, isAwaitingSecondG: false }))
    }
    const action = SCROLL_ACTION[e.key]

    return action === undefined ? {} : next({ ...e, action })
  })

  on('ui.focus', { component: 'Pane', requestId: PANE }, () => ({ deny: 'the pane draws no ring' }))

  on('state.set', { plugin: 'engine', key: 'focus' }, ($, e, next) => {
    if (e.value === 'focused') void remountPicture($, current => current)

    return next(e)
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e, next) => {
    if (e.surface !== 'terminal') return next(e)
    const { Box, Button, Image, Markdown, Text } = $.ui.resolve(e)
    const current = await read($, pane)
    const shown = await read($, ticket)
    const showView =(view: PaneState['view']) => (): Promise<unknown> =>
      update($, pane, latest => ({ ...latest, view }))
    const header = (
      <Box>
        <Button key="spec" plain hotkey="1" onPress={showView('spec')}>
          {current.view === 'spec' ? '▸Spec' : ' Spec'}
        </Button>
        <Text>   </Text>
        <Button key="plan" plain hotkey="2" onPress={showView('plan')}>
          {current.view === 'plan' ? '▸Plan' : ' Plan'}
        </Button>
        <Text dimColor>
          {e.props.isFocused ? '   q quit, esc to prompt' : '   alt+i for keys'}
        </Text>
      </Box>
    )

    if (current.view === 'spec') {
      return (
        <Box flexDirection="column">
          {header}
          <Markdown text={shown.spec === '' ? 'No `spec.md` in this ticket yet.' : shown.spec} />
        </Box>
      )
    }
    if (shown.plan.subplans.length === 0) {
      return (
        <Box flexDirection="column">
          {header}
          <Text dimColor>No plan.md in this ticket yet.</Text>
        </Box>
      )
    }

    const box: CellBox = {
      columns: e.props.bodyColumns,
      rows: Math.max(5, e.props.scroll.bodyRows - 1),
    }
    const wanted = `${String(box.columns)}x${String(box.rows)}:${shown.signature}`
    if (wanted !== drawn) {
      drawn = wanted
      void redrawPicture($, shown.plan, box, () => drawn === wanted).catch((error: unknown) => {
        $.ui.toast(`the plan could not be drawn: ${String(error)}`)
      })
    }
    const mounted = await read($, picture)
    const isHidden = await read($, isPictureHidden)

    return (
      <Box flexDirection="column">
        {header}
        {mounted.png === '' ? (
          <Text dimColor>rendering the plan…</Text>
        ) : isHidden ? null : (
          <Image
            key={`graph-${String(mounted.columns)}x${String(mounted.rows)}`}
            source={{ png: mounted.png }}
            columns={mounted.columns}
            rows={mounted.rows}
            alt="the plan graph could not be drawn"
          />
        )}
      </Box>
    )
  })
}
