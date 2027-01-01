import * as React from 'react'

import { Button } from '@/components/ui/button'

interface ErrorBoundaryState {
  error: Error | null
}

export class ErrorBoundary extends React.Component<{ children: React.ReactNode }, ErrorBoundaryState> {
  override state: ErrorBoundaryState = { error: null }

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { error }
  }

  override componentDidCatch(error: Error, info: React.ErrorInfo) {
    // Never log secrets; this only ever sees component stack traces, but
    // keep the guardrail obvious at the one place errors are reported.
    console.error('SupportDesk UI crashed', error, info.componentStack)
  }

  override render() {
    if (this.state.error) {
      return (
        <div className="flex min-h-screen flex-col items-center justify-center gap-4 p-8 text-center">
          <h1 className="text-xl font-semibold">Something went wrong</h1>
          <p className="text-muted-foreground max-w-md text-sm">
            {this.state.error.message || 'An unexpected error occurred.'}
          </p>
          <Button onClick={() => window.location.assign('/')}>Back to Overview</Button>
        </div>
      )
    }
    return this.props.children
  }
}
