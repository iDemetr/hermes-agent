import path from 'node:path'

import { describe, expect, it } from 'vitest'

import { contractPath, contractRelativePaths, updateReceiptsDir } from './home-layout'

describe('home layout contract view', () => {
  it('resolves the install-wide receipt store through the declared data row', () => {
    expect(updateReceiptsDir('/data')).toBe(path.join('/data', 'logs', 'update_receipts'))
  })

  it('gives the destination first and the pre-move spelling second', () => {
    expect(contractRelativePaths('update_receipts', 'data')).toEqual([
      'logs/update_receipts',
      'update_receipts',
    ])
    expect(contractRelativePaths('state.db', 'profile')).toEqual(['state/state.db', 'state.db'])
  })

  it('resolves an identity name to its own spelling', () => {
    expect(contractPath('/data', 'active_profile', 'data')).toBe(path.join('/data', 'active_profile'))
  })

  it('shouts about a name the contract does not declare', () => {
    expect(() => contractPath('/data', 'not_a_declared_name')).toThrow(/not declared/)
  })
})
