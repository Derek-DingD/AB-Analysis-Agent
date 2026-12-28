import { useAppController } from './useAppController';
import AppShell from './AppShell';

function App() {
  console.log('App component rendering - using real controller');

  // 使用真实的控制器
  const controller = useAppController();

  console.log('Controller loaded:', controller ? 'yes' : 'no');
  console.log('Controller keys:', Object.keys(controller || {}));

  // 添加防御性检查
  if (!controller) {
    return (
      <div style={{
        color: 'white',
        padding: '20px',
        background: '#1a2f9e',
        height: '100vh',
        display: 'flex',
        flexDirection: 'column',
        justifyContent: 'center',
        alignItems: 'center'
      }}>
        <h1>App Error: No controller</h1>
        <p>useAppController did not return a controller object.</p>
      </div>
    );
  }

  return <AppShell c={controller} />;
}

export default App;
