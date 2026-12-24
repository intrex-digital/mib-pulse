import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import App from './App'

beforeEach(() => {
  window.localStorage.clear()
  window.location.hash = ''
})

describe('App', () => {
  it('renders the application shell and honest no-data state', () => {
    render(<App />)

    expect(screen.getByText('MibPulse')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Dashboard' })).toBeInTheDocument()
    expect(screen.getByRole('navigation', { name: 'Main menu' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'No network data yet' })).toBeInTheDocument()
    expect(screen.getByRole('searchbox', { name: 'Global search' })).toBeDisabled()
    expect(document.documentElement).toHaveAttribute('data-theme', 'light')
  })

  it('navigates between sections and collapses the sidebar', async () => {
    render(<App />)

    fireEvent.click(screen.getByRole('link', { name: 'Devices' }))
    expect(window.location.hash).toBe('#devices')
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Devices' })).toBeInTheDocument()
    })
    expect(screen.getByRole('link', { name: 'Devices' })).toHaveAttribute('aria-current', 'page')

    fireEvent.click(screen.getByRole('button', { name: 'Collapse sidebar' }))
    expect(screen.getByRole('button', { name: 'Expand sidebar' })).toBeInTheDocument()
  })

  it('toggles and persists the theme preference', () => {
    const { unmount } = render(<App />)

    fireEvent.click(screen.getByRole('button', { name: 'Switch to dark mode' }))
    expect(document.documentElement).toHaveAttribute('data-theme', 'dark')
    expect(window.localStorage.getItem('mibpulse.theme')).toBe('dark')

    unmount()
    render(<App />)
    expect(document.documentElement).toHaveAttribute('data-theme', 'dark')
    expect(screen.getByRole('button', { name: 'Switch to light mode' })).toBeInTheDocument()
  })

  it('opens the mobile navigation and closes it after choosing a section', async () => {
    render(<App />)
    const openButton = screen.getByRole('button', { name: 'Open navigation' })
    fireEvent.click(openButton)

    expect(screen.getByRole('button', { name: 'Close navigation' })).toHaveAttribute(
      'aria-expanded',
      'true',
    )
    fireEvent.click(screen.getByRole('link', { name: 'Map' }))
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Map' })).toBeInTheDocument()
    })
    expect(screen.getByRole('button', { name: 'Open navigation' })).toHaveAttribute(
      'aria-expanded',
      'false',
    )
  })
})
