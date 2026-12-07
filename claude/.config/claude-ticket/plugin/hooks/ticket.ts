import type { EngineInterface } from 'claude-code'

import type { Ticket } from '../types'
import { assemblePlan, subplanNames } from './plan'

type Found = { path: string; key: string; stamp: string }

const PLAN_FILE = /^(plan|phase-\d+)\.md$/
const ARCHIVES = '.archives'

async function planFiles($: EngineInterface, directory: string, prefix: string): Promise<Found[]> {
  const entries = await $.fs.list(directory).catch(() => [])

  return entries
    .filter(entry => entry.kind === 'file' && PLAN_FILE.test(entry.name))
    .map(entry => ({
      path: `${directory}/${entry.name}`,
      key: `${prefix}${entry.name}`,
      stamp: `${prefix}${entry.name}:${String(entry.mtimeMs)}:${String(entry.size)}`,
    }))
}

async function ticketRoot($: EngineInterface): Promise<string> {
  const directory = await $.session.root()
  const cut = directory.lastIndexOf('/')
  const parent = directory.slice(0, cut)
  const index = await $.fs.read(`${parent}/plan.md`).catch(() => '')

  return subplanNames(index).includes(directory.slice(cut + 1)) ? parent : directory
}

export async function loadTicket($: EngineInterface, current: Ticket): Promise<Ticket> {
  const root = await ticketRoot($)
  const index = await $.fs.read(`${root}/plan.md`).catch(() => '')
  const spec = await $.fs.read(`${root}/spec.md`).catch(() => '')
  const found = (
    await Promise.all([
      planFiles($, root, ''),
      ...subplanNames(index).map(async name => {
        const open = await planFiles($, `${root}/${name}`, `${name}/`)

        return open.length > 0 ? open : planFiles($, `${root}/${ARCHIVES}/${name}`, `${name}/`)
      }),
    ])
  ).flat()
  const signature = found.map(file => file.stamp).join('|')
  if (signature === current.signature && spec === current.spec) return current
  const texts = await Promise.all(found.map(file => $.fs.read(file.path).catch(() => '')))

  return {
    spec,
    plan: assemblePlan(Object.fromEntries(found.map((file, index) => [file.key, texts[index] ?? '']))),
    signature,
  }
}
