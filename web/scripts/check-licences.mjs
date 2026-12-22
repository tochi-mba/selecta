// Fails when a package the web bundle ships (the production closure of pnpm-lock.yaml) declares
// a licence that isn't on the permissive list below. The Python side has the same gate in
// src/selecta/audit/licence_register.py; this is the web half, so a Dependabot update that
// changes a licence can't merge itself. Run after `pnpm install`: `pnpm check:licences`.
//
// A package that is fine under another licence gets a row in REVIEWED with the reason, added by
// a person who has read its terms.
import { execFileSync } from 'node:child_process'

const PERMISSIVE = new Set([
  'MIT', 'MIT-0', 'ISC', '0BSD', 'BSD-2-Clause', 'BSD-3-Clause', 'Apache-2.0', 'Zlib', 'CC0-1.0',
  'BSL-1.0', 'Unlicense',
])
// name -> { licence, why }. Empty today: everything shipped is on the list above.
const REVIEWED = {}

export function permissive(licence) {
  const parts = String(licence ?? '').replace(/[()]/g, ' ').split(/\s+(?:AND|OR)\s+/)
  return parts.every((part) => PERMISSIVE.has(part.trim().replace(/\s+WITH\s+\S+$/, '')))
}

export function problems(byLicence) {
  const found = []
  for (const [licence, packages] of Object.entries(byLicence)) {
    if (permissive(licence)) continue
    for (const { name } of packages) {
      if (REVIEWED[name]?.licence !== licence) found.push(`${name}: ${licence}`)
    }
  }
  return found.sort()
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const listed = execFileSync('pnpm', ['licenses', 'list', '--prod', '--json'], { encoding: 'utf8' })
  const byLicence = JSON.parse(listed)
  const count = Object.values(byLicence).reduce((total, packages) => total + packages.length, 0)
  if (count === 0) {
    console.error('pnpm listed no packages: run `pnpm install` first.')
    process.exit(1)
  }
  const found = problems(byLicence)
  if (found.length > 0) {
    console.error('Shipped web packages with a licence that is not on the permissive list:')
    for (const line of found) console.error(`  ${line}`)
    console.error('Read the terms, then replace the package or add it to REVIEWED with the reason.')
    process.exit(1)
  }
  console.log(`${count} shipped web packages, all permissively licensed.`)
}
