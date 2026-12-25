import { Component, type ErrorInfo, type ReactNode } from 'react'

type Props = {
  children: ReactNode
  label?: string
  overlay?: boolean
  onReset?: () => void
  onDismiss?: () => void
}

type State = {
  error: Error | null
}

/** Catches render errors inside a major view so a crash never leaves a blank dark screen. */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null }

  static getDerivedStateFromError(error: Error): State {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('ed-u: render error', error, info.componentStack)
  }

  private reset = () => {
    this.setState({ error: null })
    this.props.onReset?.()
  }

  private dismiss = () => {
    this.setState({ error: null })
    this.props.onDismiss?.()
  }

  render() {
    if (!this.state.error) return this.props.children
    return (
      <div className={this.props.overlay ? 'error-boundary error-boundary--overlay' : 'error-boundary'} role="alert">
        <div className="error-boundary__card">
          <p className="eyebrow">{this.props.label ?? 'Something went wrong'}</p>
          <p className="error-boundary__msg">
            {this.state.error.message || 'An unexpected error occurred while rendering this view.'}
          </p>
          <div className="error-boundary__actions">
            <button type="button" className="btn btn--quiet btn--small" onClick={this.reset}>
              Retry
            </button>
            {this.props.onDismiss && (
              <button type="button" className="btn btn--quiet btn--small" onClick={this.dismiss}>
                Close
              </button>
            )}
          </div>
        </div>
      </div>
    )
  }
}
