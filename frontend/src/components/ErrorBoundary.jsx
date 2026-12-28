import { Component } from 'react';

export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, error: null, errorInfo: null };
  }

  static getDerivedStateFromError(_error) { // eslint-disable-line no-unused-vars
    return { hasError: true };
  }

  componentDidCatch(error, errorInfo) {
    this.setState({
      error: error,
      errorInfo: errorInfo
    });
    console.error('ErrorBoundary caught an error:', error, errorInfo);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div style={{
          backgroundColor: 'rgba(255, 100, 100, 0.1)',
          border: '1px solid rgba(255, 100, 100, 0.3)',
          borderRadius: '8px',
          padding: '16px',
          margin: '10px 0',
          color: 'white'
        }}>
          <h3 style={{ marginTop: 0, color: '#ff6b6b' }}>组件渲染错误</h3>
          <p style={{ fontSize: '14px', marginBottom: '8px' }}>
            组件 {this.props.componentName || '未知'} 渲染时发生错误。
          </p>
          <details style={{ fontSize: '12px', color: 'rgba(255,255,255,0.7)' }}>
            <summary>错误详情</summary>
            <pre style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-all' }}>
              {this.state.error && this.state.error.toString()}
            </pre>
            <pre style={{ whiteSpace: 'pre-wrap', fontSize: '10px', marginTop: '8px' }}>
              {this.state.errorInfo && this.state.errorInfo.componentStack}
            </pre>
          </details>
        </div>
      );
    }

    return this.props.children;
  }
}
