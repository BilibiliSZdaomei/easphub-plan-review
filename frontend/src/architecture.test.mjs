import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { dirname, join, normalize, sep } from 'node:path'
import test from 'node:test'
import ts from 'typescript'

// Parse dependencies without booting the DOM or loading a user session.
function sourceGraph() {
  const src = import.meta.dirname
  const sources = readdirSync(src, { recursive: true }).filter(
    (file) => /\.tsx?$/.test(file) && !file.endsWith('.d.ts'),
  )
  const graph = new Map(sources.map((file) => [normalize(file.replace(/\.tsx?$/, '')), []]))
  for (const file of sources) {
    const code = readFileSync(join(src, file), 'utf8')
    const deps = graph.get(normalize(file.replace(/\.tsx?$/, '')))
    for (const { fileName } of ts.preProcessFile(code, true, true).importedFiles) {
      if (!fileName.startsWith('.')) continue
      const path = join(dirname(file), fileName.replace(/\.tsx?$/, ''))
      if (graph.has(path)) deps.push(path)
      else if (graph.has(join(path, 'index'))) deps.push(join(path, 'index'))
    }
  }
  return graph
}

test('workspace and plan modules do not import their entry points or form cycles', () => {
  const graph = sourceGraph()
  const done = new Set()
  const stack = []
  function visit(name) {
    if (done.has(name)) return
    if (stack.includes(name)) assert.fail([...stack, name].join(' -> '))
    stack.push(name)
    for (const dep of graph.get(name)) {
      if (name.startsWith('plan' + sep) || name.startsWith('workspace' + sep)) {
        assert.ok(dep !== 'PlanView' && dep !== 'App', name + ' imports ' + dep)
      }
      visit(dep)
    }
    stack.pop()
    done.add(name)
  }
  assert.ok(graph.get('App').length && graph.get('PlanView').length)
  for (const name of graph.keys()) visit(name)
})
