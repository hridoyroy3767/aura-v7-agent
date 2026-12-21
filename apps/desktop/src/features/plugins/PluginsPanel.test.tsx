import { afterEach, describe, expect, it } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import PluginsPanel, { DEFAULT_PLUGINS, loadPlugins, savePlugins } from './PluginsPanel'

afterEach(() => localStorage.clear())

describe('plugin garage', () => {
  it('registers Python plugins and MCP servers locally, off by default', () => {
    render(<PluginsPanel />)
    fireEvent.change(screen.getByLabelText('প্লাগইনের নাম'), { target: { value: 'stock-checker' } })
    fireEvent.change(screen.getByLabelText('প্লাগইনের পাথ'), { target: { value: 'plugins/stock.py' } })
    fireEvent.click(screen.getByRole('button', { name: 'রেজিস্টার করো' }))
    expect(screen.getByText('stock-checker')).toBeTruthy()

    fireEvent.click(screen.getByRole('tab', { name: /MCP/ }))
    fireEvent.change(screen.getByLabelText('MCP সার্ভারের নাম'), { target: { value: 'local-tools' } })
    fireEvent.change(screen.getByLabelText('MCP সার্ভারের URL'), { target: { value: 'http://127.0.0.1:8080' } })
    fireEvent.click(screen.getByRole('button', { name: 'সার্ভার যোগ করো' }))
    expect(screen.getByText('local-tools')).toBeTruthy()

    const saved = JSON.parse(localStorage.getItem('aura.plugins.v1') ?? '{}')
    expect(saved.plugins[0].enabled).toBe(false)
    expect(saved.mcpServers[0].enabled).toBe(false)
  })

  it('chrome bridge tab shows the local-only guarantees and toggles the bridge', () => {
    render(<PluginsPanel />)
    fireEvent.click(screen.getByRole('tab', { name: /ক্রোম ব্রিজ/ }))
    expect(screen.getByText(/apps\/chrome-extension\//)).toBeTruthy()
    expect(screen.getByText(/ইন্টারনেটে কিছু পাঠায় না/)).toBeTruthy()
    fireEvent.click(screen.getByRole('checkbox', { name: /ব্রিজ সার্ভার চালু/ }))
    expect(loadPlugins().bridgeEnabled).toBe(false)
  })

  it('bounds lists and recovers from corrupted storage', () => {
    const saved = savePlugins({
      ...DEFAULT_PLUGINS,
      plugins: Array.from({ length: 130 }, (_, i) => ({ id: `p${i}`, name: `n${i}`, path: `x${i}`, enabled: false, description: '' })),
      mcpServers: Array.from({ length: 80 }, (_, i) => ({ id: `m${i}`, name: `s${i}`, url: `u${i}`, enabled: false })),
    })
    expect(saved.plugins.length).toBe(100)
    expect(saved.mcpServers.length).toBe(50)
    localStorage.setItem('aura.plugins.v1', 'not json')
    expect(loadPlugins()).toEqual({ ...DEFAULT_PLUGINS, plugins: [], mcpServers: [] })
  })
})
