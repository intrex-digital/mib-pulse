import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import App from './App'

describe('App', () => {
  it('renders the product name and summary', () => {
    render(<App />)

    expect(screen.getByRole('heading', { name: 'MibPulse' })).toBeInTheDocument()
    expect(screen.getByText('Network monitoring for Intrex Digital Hub.')).toBeInTheDocument()
  })
})
