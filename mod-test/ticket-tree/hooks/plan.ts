import type { Phase, Plan, Status, Task } from '../types'

export type TicketFiles = Record<string, string>

type Section = {
  kind: 'Phase' | 'Subplan'
  name: string
  label: string
  repos: string[]
  isDone: boolean
}

type ParsedPlan = { title: string; sections: Section[] }

type Box = { isChecked: boolean; text: string; nested: boolean[] }

const NO_OUTCOME = 'None yet.'
const TITLE_WORDS = 6
const TITLE_LIMIT = 60

const parsePlanFile = (text: string): ParsedPlan => {
  const title = /^# (.+)$/m.exec(text)?.[1] ?? ''
  const sections = text
    .split(/^## /m)
    .slice(1)
    .flatMap((block): Section[] => {
      const heading = /^(Phase|Subplan) ([^:\n]+): (.*)$/m.exec(block)
      if (heading === null) return []
      const [, kind, name, label] = heading
      if ((kind !== 'Phase' && kind !== 'Subplan') || name === undefined || label === undefined) {
        return []
      }
      const part = (subheading: string): string[] =>
        (block.split(new RegExp(`^### ${subheading}$`, 'm'))[1] ?? '')
          .split(/^### /m)[0]
          ?.split('\n')
          .map(line => line.trim())
          .filter(line => line !== '') ?? []
      const outcome = part('Outcome')

      return [
        {
          kind,
          name,
          label,
          repos: part('Repos').map(line => line.replace(/^- /, '')),
          isDone: outcome.length > 0 && outcome[0] !== NO_OUTCOME,
        },
      ]
    })

  return { title, sections }
}

const taskBoxes = (phaseText: string): Box[] => {
  const tasks = (phaseText.split(/^### Tasks$/m)[1] ?? '').split(/^### /m)[0] ?? ''
  const boxes: Box[] = []
  let isInFence = false
  for (const line of tasks.split('\n')) {
    if (line.trimStart().startsWith('```')) isInFence = !isInFence
    const box = isInFence ? null : /^(\s*)- \[([ x])\] (.*)$/.exec(line)
    if (box === null) continue
    const [, indent, mark, text] = box
    const last = boxes.at(-1)
    if (indent === '') boxes.push({ isChecked: mark === 'x', text: text ?? '', nested: [] })
    else if (last !== undefined) last.nested.push(mark === 'x')
  }

  return boxes
}

const firstWords = (text: string): string => text.split(' ').slice(0, TITLE_WORDS).join(' ')

const titleOf = (body: string, isNumbered: boolean): string => {
  const plain = body.replaceAll('`', '')
  const named = plain.split(': ')[0] ?? ''
  const title = isNumbered && named.length <= TITLE_LIMIT ? named : firstWords(plain)

  return title.replace(/[.,:]$/, '')
}

const parseTasks = (phaseText: string, isPhaseActive: boolean): Task[] => {
  const parsed = taskBoxes(phaseText).map((box, index) => {
    const text = box.text.split(' Evidence:')[0] ?? ''
    const numbered = /^(T\d+) (.*)$/.exec(text)
    const body = numbered?.[2] ?? text
    const isOperator = body.startsWith('Operator:')
    const title = titleOf(body.replace(/^Operator: /, ''), numbered !== null)
    const id = numbered?.[1] ?? `T${String(index + 1)}`
    const progress =
      box.nested.length === 0
        ? ''
        : ` ${String(box.nested.filter(Boolean).length)}/${String(box.nested.length)}`

    return {
      id,
      label: `${id} ${title}${progress}`,
      isChecked: box.isChecked,
      repo: /Repo: ([\w./-]+?)\.(?:\s|$)/.exec(text)?.[1] ?? '',
      waits: numbered === null ? [] : (/Waits for: (T\d+(?:, T\d+)*)\./.exec(text)?.[1] ?? '')
        .split(', ')
        .filter(waited => waited !== ''),
      isOperator,
    }
  })
  const done = new Set(parsed.filter(task => task.isChecked).map(task => task.id))
  const statusOf = (task: (typeof parsed)[number]): Status => {
    if (task.isChecked) return 'done'

    return isPhaseActive && task.waits.every(waited => done.has(waited)) ? 'active' : 'open'
  }

  return parsed.map(task => ({
    id: task.id,
    label: task.label,
    status: statusOf(task),
    repo: task.repo,
    waits: task.waits,
    isOperator: task.isOperator,
  }))
}

const phasesOf = (
  files: TicketFiles,
  directory: string,
  sections: Section[],
  inheritedRepos: string[],
): Phase[] =>
  sections
    .filter(section => section.kind === 'Phase')
    .map(section => {
      const phaseText = files[`${directory}phase-${section.name}.md`]
      const isActive = !section.isDone && phaseText !== undefined
      const status: Status = section.isDone ? 'done' : isActive ? 'active' : 'open'

      return {
        id: `${directory}phase-${section.name}`,
        label: `Phase ${section.name}: ${section.label}`,
        status,
        repos: section.repos.length > 0 ? section.repos : inheritedRepos,
        tasks: phaseText === undefined ? [] : parseTasks(phaseText, isActive),
      }
    })

export const subplanNames = (rootPlan: string): string[] =>
  parsePlanFile(rootPlan)
    .sections.filter(section => section.kind === 'Subplan')
    .map(section => section.name)

export const assemblePlan = (files: TicketFiles): Plan => {
  const rootText = files['plan.md']
  if (rootText === undefined) return { subplans: [] }
  const root = parsePlanFile(rootText)
  const indexed = root.sections.filter(section => section.kind === 'Subplan')
  if (indexed.length === 0) {
    return { subplans: [{ id: '', label: root.title, phases: phasesOf(files, '', root.sections, []) }] }
  }

  return {
    subplans: indexed.map(section => {
      const own = parsePlanFile(files[`${section.name}/plan.md`] ?? '')

      return {
        id: section.name,
        label: `${section.isDone ? 'Done. ' : ''}${section.name}: ${section.label}`,
        phases: phasesOf(files, `${section.name}/`, own.sections, section.repos),
      }
    }),
  }
}
