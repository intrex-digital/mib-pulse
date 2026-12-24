import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import {
  ConnectionLostBanner,
  EmptyState,
  ErrorState,
  LoadingState,
  SuccessState,
} from './FeedbackStates'

describe('shared feedback states', () => {
  it('announces loading and success states to assistive technology', () => {
    const { rerender } = render(<LoadingState label="Loading devices" />)

    expect(screen.getByRole('status')).toHaveAttribute('aria-busy', 'true')
    expect(screen.getByText('Loading devices')).toBeInTheDocument()

    rerender(<SuccessState>Settings saved.</SuccessState>)
    expect(screen.getByRole('status')).toHaveTextContent('Settings saved.')
  })

  it('renders an empty state with an optional action', () => {
    const onAction = vi.fn()
    render(
      <EmptyState
        action={{ label: 'Add device', onClick: onAction }}
        description="There are no devices yet."
        title="No devices"
      />,
    )

    fireEvent.click(screen.getByRole('button', { name: 'Add device' }))
    expect(onAction).toHaveBeenCalledOnce()
  })

  it('offers retry for errors and gives context for a lost connection', () => {
    const onRetry = vi.fn()
    const { rerender } = render(
      <ErrorState
        message="The device request failed."
        onRetry={onRetry}
        title="Could not load devices"
      />,
    )

    expect(screen.getByRole('alert')).toHaveTextContent('The device request failed.')
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(onRetry).toHaveBeenCalledOnce()

    rerender(
      <ConnectionLostBanner lastUpdatedAt={null} message="Monitoring is currently unreachable." />,
    )
    expect(screen.getByRole('alert')).toHaveTextContent('Connection lost')
    expect(screen.getByRole('alert')).toHaveTextContent('No successful data has been received yet.')
  })
})
