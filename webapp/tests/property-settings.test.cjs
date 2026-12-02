const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const { transformSync } = require('@babel/core')

function harness() {
  const auth = { currentUser: { uid: 'first' } }
  const reads = [], errors = []
  const records = {
    'users/second/Properties/14165199424': { name: '955 Bay', is_ignore: true },
    'users/second/Properties/14032821117': { name: 'Other', dtmf: 6 },
  }
  const checkOwner = (key) => {
    if (key.startsWith('users/') && key.split('/')[1] !== auth.currentUser?.uid) {
      throw new Error('Permission denied')
    }
  }
  const database = {
    ref: (_, key) => key,
    get: async (key) => {
      reads.push(key)
      checkOwner(key)
      return { exists: () => false, val: () => null, forEach: () => {} }
    },
    set: async (key, value) => { checkOwner(key); records[key] = value },
    update: async (key, value) => { checkOwner(key); records[key] = { ...records[key], ...value } },
    remove: async (key) => { checkOwner(key); delete records[key] },
    query: (key) => key,
    orderByKey: () => {}, orderByChild: () => {}, limitToFirst: () => {},
    limitToLast: () => {}, startAt: () => {}, endAt: () => {}, push: () => {},
  }
  const toast = { useToast: () => ({ add: (error) => errors.push(error) }) }
  const cache = {}
  function load(relativePath, overrides = {}) {
    if (cache[relativePath]) return cache[relativePath]
    const source = fs.readFileSync(path.join(__dirname, '../src', relativePath), 'utf8')
    const { code } = transformSync(source, {
      configFile: false, babelrc: false,
      plugins: ['@babel/plugin-transform-modules-commonjs'],
    })
    const module = { exports: {} }
    const imports = {
      '@/firebase': { auth, db: {}, ...database },
      'firebase/database': database,
      primevue: toast, 'primevue/usetoast': toast,
      ...overrides,
    }
    vm.runInNewContext(code, {
      module, exports: module.exports,
      require: (name) => {
        if (name in imports) return imports[name]
        if (name.startsWith('@/')) return load(name.slice(2) + '.js')
        if (name.startsWith('.')) return load(path.join(path.dirname(relativePath), name) + '.js')
        return require(name)
      },
    })
    cache[relativePath] = module.exports
    return module.exports
  }
  return { auth, reads, errors, records, load }
}

test('saving timing preserves access flags and other properties', async () => {
  const h = harness()
  h.auth.currentUser = { uid: 'second' }
  const properties = h.load('composables/useProperties.js').useProperties()
  const saved = await properties.submitProperty({ number: '14165199424', dtmf_delay_seconds: 2 })
  assert.equal(h.records['users/second/Properties/14165199424'].is_ignore, true)
  assert.equal(saved, true)
  assert.equal(h.records['users/second/Properties/14165199424'].dtmf_delay_seconds, 2)
  assert.deepEqual(h.records['users/second/Properties/14032821117'], { name: 'Other', dtmf: 6 })
})

test('denied property save returns failure', async () => {
  const h = harness()
  const properties = h.load('composables/useProperties.js').useProperties()
  h.auth.currentUser = null
  assert.equal(await properties.submitProperty({ number: '14165199424' }), false)
  assert.ok(h.errors.some(error => error.summary === 'Failed submitting property'))
})

