import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.jsx'

// 全局错误捕获
window.addEventListener('error', function(event) {
  console.error('Global error caught:', event.error);
});
window.addEventListener('unhandledrejection', function(event) {
  console.error('Unhandled promise rejection:', event.reason);
});

console.log('React main.jsx loading...');
console.log('Starting main App with new AppShell...');

try {
  const root = createRoot(document.getElementById('root'));
  root.render(<App />);
  console.log('App rendered with real controller');
} catch (error) {
  console.error('React render error:', error);
  document.getElementById('root').innerHTML = `
    <div style="color: red; padding: 20px;">
      <h1>React Render Error</h1>
      <pre>${error.message}</pre>
      <pre>${error.stack}</pre>
    </div>
  `;
}
