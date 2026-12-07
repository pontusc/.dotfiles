import type { Phase, Plan, Status, Subplan, Task } from '../types'

export type CellBox = { columns: number; rows: number }
type PixelBox = { width: number; height: number }

type Drawn = { height: number; svg: string }
type Slot = { task: Task; row: number; column: number }
type Metrics = {
  across: number
  subplanWidth: number
  columnLimit: number
  taskWidth: number
  taskHeight: number
}

const CELL_PIXELS = { width: 10, height: 23 }
const FONT = { family: 'JetBrainsMono Nerd Font, monospace', size: 13, advance: 7.8, line: 18 }
const MARGIN = 10
const SUBPLAN = { gap: 14, padding: 12, minWidth: 420 }
const PHASE = { gap: 24, padding: 10, headingGap: 8, arrowInset: 30 }
const TASK = { gapX: 12, gapY: 22, padding: 8, minWidth: 130, maxWidth: 210 }
const MARK_WIDTH = 18

const FILL: Record<Status, string> = { done: '#2d3b2f', active: '#5a4a1e', open: '#313244' }
const BORDER: Record<Status, string> = { done: '#6c7086', active: '#f9e2af', open: '#6c7086' }
const OPERATOR_FILL = '#45303a'
const TEXT = '#cdd6f4'
const DIM_TEXT = '#9399b2'
const SUBPLAN_BORDER = '#585b70'
const PHASE_ARROW = '#b4befe'
const TASK_ARROW = '#89b4fa'

const pixelBox = (box: CellBox): PixelBox => ({
  width: box.columns * CELL_PIXELS.width,
  height: box.rows * CELL_PIXELS.height,
})

const escapeXml = (text: string): string =>
  text.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')

const wrap = (text: string, pixels: number): string[] => {
  const width = Math.max(1, Math.floor(pixels / FONT.advance))
  const lines: string[] = []
  const pieces = text
    .split(' ')
    .flatMap(word => word.match(new RegExp(`.{1,${String(width)}}`, 'g')) ?? [])
  for (const word of pieces) {
    const last = lines.at(-1)
    if (last !== undefined && `${last} ${word}`.length <= width) {
      lines[lines.length - 1] = `${last} ${word}`
    } else {
      lines.push(word)
    }
  }

  return lines
}

const textLines = (lines: string[], x: number, top: number, fill: string, weight = 'normal'): string =>
  lines
    .map(
      (line, index) =>
        `<text x="${x}" y="${top + (index + 1) * FONT.line - 5}" fill="${fill}" font-weight="${weight}">${escapeXml(line)}</text>`,
    )
    .join('')

const mark = (status: Status, x: number, lineTop: number): string => {
  const middle = lineTop + FONT.line / 2
  if (status === 'done') {
    return `<path d="M${x + 1} ${middle} l3 4 l6 -8" fill="none" stroke="#a6e3a1" stroke-width="2"/>`
  }
  if (status === 'active') {
    return `<path d="M${x + 1} ${middle - 5} l9 5 l-9 5 z" fill="#f9e2af"/>`
  }

  return `<rect x="${x + 1}" y="${middle - 4.5}" width="9" height="9" rx="1" fill="none" stroke="${DIM_TEXT}" stroke-width="1.5"/>`
}

const chains = (tasks: Task[]): Task[][] => {
  const known = new Set(tasks.map(task => task.id))
  const parent = new Map<string, string>()
  const rootOf = (id: string): string => {
    const above = parent.get(id)

    return above === undefined ? id : rootOf(above)
  }
  for (const task of tasks) {
    for (const waited of task.waits.filter(id => known.has(id))) {
      const [from, to] = [rootOf(task.id), rootOf(waited)]
      if (from !== to) parent.set(from, to)
    }
  }
  const roots = [...new Set(tasks.map(task => rootOf(task.id)))]

  return roots.map(root => tasks.filter(task => rootOf(task.id) === root))
}

const placeChain = (tasks: Task[], columnLimit: number): Slot[] => {
  const byId = new Map(tasks.map(task => [task.id, task]))
  const ranks = new Map<string, number>()
  const rankOf = (task: Task): number => {
    const known = ranks.get(task.id)
    if (known !== undefined) return known
    // a task that waits on itself through a cycle ranks as if that wait were absent
    ranks.set(task.id, 0)
    const waited = task.waits.flatMap(id => byId.get(id) ?? [])
    const rank = waited.length === 0 ? 0 : 1 + Math.max(...waited.map(rankOf))
    ranks.set(task.id, rank)

    return rank
  }

  return [...tasks]
    .sort((left, right) => rankOf(left) - rankOf(right))
    .reduce<Slot[]>((slots, task) => {
      const waited = slots.filter(slot => task.waits.includes(slot.task.id))
      const preferred = waited[0]?.column ?? 0
      const isFree = (row: number, column: number): boolean =>
        !slots.some(slot => slot.row === row && slot.column === column)
      let row = Math.max(0, ...waited.map(slot => slot.row + 1))
      let column = preferred
      while (!isFree(row, column)) {
        column += 1
        if (column >= Math.max(columnLimit, preferred + 1)) {
          row += 1
          column = 0
        }
      }

      return [...slots, { task, row, column }]
    }, [])
}

const placeTasks = (tasks: Task[], columnLimit: number): Slot[] =>
  chains(tasks).reduce<{ slots: Slot[]; column: number; row: number; shelfRows: number }>(
    (shelf, chain) => {
      const placed = placeChain(chain, columnLimit)
      const width = Math.max(...placed.map(slot => slot.column + 1))
      const height = Math.max(...placed.map(slot => slot.row + 1))
      const isWrapped = shelf.column > 0 && shelf.column + width > columnLimit
      const column = isWrapped ? 0 : shelf.column
      const row = isWrapped ? shelf.row + shelf.shelfRows : shelf.row

      return {
        slots: [
          ...shelf.slots,
          ...placed.map(slot => ({
            task: slot.task,
            row: row + slot.row,
            column: column + slot.column,
          })),
        ],
        column: column + width,
        row,
        shelfRows: isWrapped ? height : Math.max(shelf.shelfRows, height),
      }
    },
    { slots: [], column: 0, row: 0, shelfRows: 0 },
  ).slots

const drawnTasks = (phase: Phase): Task[] => (phase.status === 'active' ? phase.tasks : [])

const progressOf = (phase: Phase): string => {
  const done = phase.tasks.filter(task => task.status === 'done').length
  if (phase.tasks.length === 0) return 'not detailed yet'

  return `${String(done)}/${String(phase.tasks.length)} done`
}

const ownerOf = (task: Task): string[] => {
  if (task.isOperator) return ['operator']

  return task.repo === '' ? [] : [task.repo]
}

const taskLabel = (task: Task, taskWidth: number): string[] =>
  wrap(task.label, taskWidth - 2 * TASK.padding - MARK_WIDTH)

const metricsFor = (plan: Plan, width: number, across: number): Metrics => {
  const phases = plan.subplans.flatMap(subplan => subplan.phases)
  const subplanWidth = Math.floor((width - 2 * MARGIN - (across - 1) * SUBPLAN.gap) / across)
  const inner = subplanWidth - 2 * SUBPLAN.padding - 2 * PHASE.padding
  const columnLimit = Math.max(1, Math.floor((inner + TASK.gapX) / (TASK.minWidth + TASK.gapX)))
  const columns = Math.max(
    1,
    ...phases.flatMap(phase =>
      placeTasks(drawnTasks(phase), columnLimit).map(slot => slot.column + 1),
    ),
  )
  const taskWidth = Math.min(
    TASK.maxWidth,
    Math.floor((inner - (columns - 1) * TASK.gapX) / columns),
  )
  const lines = Math.max(
    1,
    ...phases.flatMap(phase =>
      drawnTasks(phase).map(task => taskLabel(task, taskWidth).length + ownerOf(task).length),
    ),
  )

  return {
    across,
    subplanWidth,
    columnLimit,
    taskWidth,
    taskHeight: 2 * TASK.padding + lines * FONT.line,
  }
}

const drawTask = (task: Task, x: number, y: number, metrics: Metrics): string => {
  const fill = task.isOperator ? OPERATOR_FILL : FILL[task.status]
  const label = taskLabel(task, metrics.taskWidth)
  const textX = x + TASK.padding + MARK_WIDTH
  const top = y + TASK.padding

  return [
    `<rect x="${x}" y="${y}" width="${metrics.taskWidth}" height="${metrics.taskHeight}" rx="6" fill="${fill}" stroke="${BORDER[task.status]}" stroke-width="1.5"/>`,
    mark(task.status, x + TASK.padding, top),
    textLines(label, textX, top, TEXT),
    textLines(ownerOf(task), textX, top + label.length * FONT.line, DIM_TEXT),
  ].join('')
}

const drawPhase = (phase: Phase, x: number, y: number, metrics: Metrics): Drawn => {
  const width = metrics.subplanWidth - 2 * SUBPLAN.padding
  const heading = wrap(phase.label, width - 2 * PHASE.padding - MARK_WIDTH)
  const slots = placeTasks(drawnTasks(phase), metrics.columnLimit)
  const rowCount = Math.max(0, ...slots.map(slot => slot.row + 1))
  const headingHeight = (heading.length + 1) * FONT.line
  const tasksTop = y + PHASE.padding + headingHeight + PHASE.headingGap
  const slotX = (slot: Slot): number =>
    x + PHASE.padding + slot.column * (metrics.taskWidth + TASK.gapX)
  const slotY = (slot: Slot): number => tasksTop + slot.row * (metrics.taskHeight + TASK.gapY)
  const arrows = slots.flatMap(slot =>
    slot.task.waits.flatMap(id => {
      const waited = slots.find(candidate => candidate.task.id === id)
      if (waited === undefined) return []
      const fromX = slotX(waited) + metrics.taskWidth / 2
      const toX = slotX(slot) + metrics.taskWidth / 2
      const fromY = slotY(waited) + metrics.taskHeight
      const toY = slotY(slot) - 2

      return [
        `<path d="M${fromX} ${fromY} V${toY - TASK.gapY / 2} H${toX} V${toY}" fill="none" stroke="${TASK_ARROW}" stroke-width="1.5" marker-end="url(#task-arrow)"/>`,
      ]
    }),
  )
  const tasksHeight =
    rowCount === 0
      ? 0
      : PHASE.headingGap + rowCount * metrics.taskHeight + (rowCount - 1) * TASK.gapY
  const height = 2 * PHASE.padding + headingHeight + tasksHeight
  const textX = x + PHASE.padding + MARK_WIDTH
  const top = y + PHASE.padding

  return {
    height,
    svg: [
      `<rect x="${x}" y="${y}" width="${width}" height="${height}" rx="8" fill="none" stroke="${BORDER[phase.status]}" stroke-width="1.5"/>`,
      mark(phase.status, x + PHASE.padding, top),
      textLines(heading, textX, top, TEXT, 'bold'),
      textLines(
        [[phase.repos.join(', '), progressOf(phase)].filter(part => part !== '').join(' · ')],
        textX,
        top + heading.length * FONT.line,
        DIM_TEXT,
      ),
      ...arrows,
      ...slots.map(slot => drawTask(slot.task, slotX(slot), slotY(slot), metrics)),
    ].join(''),
  }
}

const drawSubplan = (subplan: Subplan, x: number, y: number, metrics: Metrics): Drawn => {
  const title = wrap(subplan.label, metrics.subplanWidth - 2 * SUBPLAN.padding)
  const phaseX = x + SUBPLAN.padding
  const phasesTop = y + SUBPLAN.padding + title.length * FONT.line + PHASE.headingGap
  const stacked = subplan.phases.reduce<{ bottom: number; svg: string[] }>(
    (drawn, phase, index) => {
      const top = index === 0 ? drawn.bottom : drawn.bottom + PHASE.gap
      const arrowX = phaseX + PHASE.arrowInset
      const arrow =
        index === 0
          ? ''
          : `<path d="M${arrowX} ${drawn.bottom} V${top - 2}" fill="none" stroke="${PHASE_ARROW}" stroke-width="2" marker-end="url(#phase-arrow)"/>`
      const block = drawPhase(phase, phaseX, top, metrics)

      return { bottom: top + block.height, svg: [...drawn.svg, arrow, block.svg] }
    },
    { bottom: phasesTop, svg: [] },
  )
  const height = stacked.bottom + SUBPLAN.padding - y

  return {
    height,
    svg: [
      `<rect x="${x}" y="${y}" width="${metrics.subplanWidth}" height="${height}" rx="8" fill="none" stroke="${SUBPLAN_BORDER}" stroke-width="1.5" stroke-dasharray="5 4"/>`,
      textLines(title, x + SUBPLAN.padding, y + SUBPLAN.padding, TEXT, 'bold'),
      ...stacked.svg,
    ].join(''),
  }
}

const arrowHead = (id: string, color: string): string =>
  `<marker id="${id}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0 0 L10 5 L0 10 z" fill="${color}"/></marker>`

export const planSvg = (plan: Plan, box: CellBox): string => {
  const { width, height } = pixelBox(box)
  const sideBySide = metricsFor(plan, width, Math.max(1, plan.subplans.length))
  const metrics =
    sideBySide.subplanWidth >= SUBPLAN.minWidth ? sideBySide : metricsFor(plan, width, 1)
  const placed = plan.subplans.reduce<{ bottom: number; tallest: number; svg: string[] }>(
    (drawn, subplan, index) => {
      const isStacked = metrics.across === 1
      const x = MARGIN + (isStacked ? 0 : index * (metrics.subplanWidth + SUBPLAN.gap))
      const y = isStacked && index > 0 ? drawn.bottom + SUBPLAN.gap : MARGIN
      const block = drawSubplan(subplan, x, y, metrics)

      return {
        bottom: y + block.height,
        tallest: Math.max(drawn.tallest, y + block.height),
        svg: [...drawn.svg, block.svg],
      }
    },
    { bottom: MARGIN, tallest: MARGIN, svg: [] },
  )
  const viewHeight = Math.max(height, placed.tallest + MARGIN)

  return [
    `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${viewHeight}" preserveAspectRatio="xMidYMin meet" font-family="${FONT.family}" font-size="${FONT.size}">`,
    `<defs>${arrowHead('phase-arrow', PHASE_ARROW)}${arrowHead('task-arrow', TASK_ARROW)}</defs>`,
    ...placed.svg,
    '</svg>',
  ].join('')
}
