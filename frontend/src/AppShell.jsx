import React, { useState } from 'react';
import { Bot, ChartNoAxesCombined, FlaskConical } from 'lucide-react';
import { BaselineDrawer, ExperimentDesignPanel, PlanResultUploadDialog } from './panels/ExperimentWorkbench';
import './styles/workbench.css';
import ParticleBackground from './components/effects/ParticleBackground';
import ChatParticleBackground from './components/effects/ChatParticleBackground';
import AuthStatusIndicator from './panels/AuthStatusIndicator';
import AnalysisSidebar from './panels/AnalysisSidebar';
import ChatPanel from './panels/ChatPanel';
import ErrorBoundary from './components/ErrorBoundary';
import './App.css';
import './styles/workspace.css';

export default function AppShell({ c }) {
  const [page, setPage] = useState('analysis');
  const [designBasis, setDesignBasis] = useState(null);
  const [designOpened, setDesignOpened] = useState(false);
  const [designRevision, setDesignRevision] = useState(0);
  const [showBaselines, setShowBaselines] = useState(false);
  const [showPlanUpload, setShowPlanUpload] = useState(false);

  function openDesign(fromReport = false) {
    if (fromReport) {
      setDesignBasis(c.activeSessionId);
      setDesignRevision(previous => previous + 1);
    }
    setDesignOpened(true);
    setPage('design');
  }

  function openResult(sessionId, experimentPlan) {
    setShowBaselines(false);
    setPage('analysis');
    void c.loadSessionDetail(sessionId, { experimentPlan });
  }

  console.log('AppShell rendering with controller:', c ? 'valid' : 'null');

  // 防御性检查
  if (!c) {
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
        <h1>AppShell Error: No controller props</h1>
        <p>The AppShell component did not receive controller props.</p>
      </div>
    );
  }

  // 映射 c 中的 props 到 AnalysisSidebar 所需的格式
  const analysisSidebarProps = {
    // AnalysisPanel props - 从 c 中映射或使用默认值
    selectedLocalFile: c.selectedLocalFile || '',
    setSelectedLocalFile: c.setSelectedLocalFile || (() => console.warn('setSelectedLocalFile not provided')),
    localFiles: c.localFiles || c.selectedFiles || [], // 支持两种命名
    loadingLocalFiles: c.loadingLocalFiles || false,
    busy: c.busy || false,
    handleAnalyzeLocal: c.handleAnalyzeLocal || (() => console.warn('handleAnalyzeLocal not provided')),
    fetchLocalFiles: c.fetchLocalFiles || (() => console.warn('fetchLocalFiles not provided')),
    fileInputRef: c.fileInputRef || { current: null },
    handleFileUpload: c.handleFileUpload || (() => console.warn('handleFileUpload not provided')),
    triggerFileInput: c.triggerFileInput || (() => console.warn('triggerFileInput not provided')),

    // PDF background description props
    pdfFileInputRef: c.pdfFileInputRef || { current: null },
    selectedPdfFile: c.selectedPdfFile || null,
    isUploadingPdf: c.isUploadingPdf || false,
    triggerPdfFileInput: c.triggerPdfFileInput || (() => console.warn('triggerPdfFileInput not provided')),
    handlePdfUpload: c.handlePdfUpload || (() => console.warn('handlePdfUpload not provided')),
    clearPdfFile: c.clearPdfFile || (() => console.warn('clearPdfFile not provided')),

    // TemplatesPanel props
    activeSessionId: c.activeSessionId || null,
    activeExperimentPlan: c.activeExperimentPlan,
    openPlanResultUpload: () => setShowPlanUpload(true),
    openDesign: () => openDesign(true),
    openBaselines: () => setShowBaselines(true),
    handleTemplateClick: c.handleTemplateClick || (() => console.warn('handleTemplateClick not provided')),

    // SessionPanel props
    handleSaveReportAsPdf: c.handleSaveReportAsPdf || (() => console.warn('handleSaveReportAsPdf not provided')),
    handleShareViaEmail: c.handleShareViaEmail || (() => console.warn('handleShareViaEmail not provided')),
    canSaveReport: Boolean(c.canSaveReport)
  };

  // 检查关键的必需函数是否存在
  const criticalFunctions = [
    'handleAnalyzeLocal',
    'handleSaveReportAsPdf',
    'handleChatSubmit',
    'handleStartNewConversation'
  ];

  const missingFunctions = criticalFunctions.filter(fn => !c[fn] && !analysisSidebarProps[fn]);

  if (missingFunctions.length > 0) {
    console.warn('Missing critical functions in controller:', missingFunctions);
  }

  return (
    <ErrorBoundary fallback={<div style={{ color: 'red', padding: '20px' }}>AppShell Error</div>}>
      <div className="analysis-page">
        {/* 粒子背景 */}
        <ErrorBoundary fallback={<div style={{ color: 'orange', padding: '10px', position: 'fixed', top: 10, right: 10, background: 'rgba(0,0,0,0.5)', zIndex: 9999 }}>粒子背景错误</div>}>
          <ParticleBackground />
        </ErrorBoundary>

        {/* 页面头部 */}
        <header className="analysis-header">
          <div className="header-content">
            <div className="header-left">
              <nav className="workbench-nav" aria-label="实验工作台">
                <button type="button" className="workspace-tab" aria-current={page === 'analysis' ? 'page' : undefined}
                  onClick={() => setPage('analysis')}><ChartNoAxesCombined size={17} aria-hidden="true" />结果分析</button>
                <button type="button" className="workspace-tab" aria-current={page === 'design' ? 'page' : undefined}
                  disabled={c.busy} onClick={() => openDesign()}><FlaskConical size={17} aria-hidden="true" />实验设计</button>
              </nav>
            </div>
            <div className="header-center">
              <h1 className="analysis-title">
                <span className="workspace-brand-icon"><Bot size={21} aria-hidden="true" /></span>
                AB实验Agent
              </h1>
            </div>
            <div className="header-right">
              <AuthStatusIndicator
                apiStatus={c.apiStatus}
                apiGuidance={c.apiGuidance}
                busy={c.busy}
                validatingApi={c.validatingApi}
                validateApi={c.validateApi}
              />
            </div>
          </div>
        </header>

        {/* 主内容区域 */}
        <main className="analysis-main" hidden={page !== 'analysis'}>
          {/* 左侧边栏 */}
          
            <ErrorBoundary fallback={<div style={{ color: 'red', padding: '10px' }}>AnalysisSidebar Error</div>}>
              <AnalysisSidebar {...analysisSidebarProps} />
            </ErrorBoundary>
          

          {/* 聊天界面 */}
          <div className="analysis-chat">
            {/* 聊天区域粒子背景 */}
            <ErrorBoundary fallback={<div style={{ color: 'orange', padding: '5px', position: 'absolute', top: 0, right: 0, background: 'rgba(0,0,0,0.5)', zIndex: 999 }}>聊天背景错误</div>}>
              <ChatParticleBackground />
            </ErrorBoundary>

            <ErrorBoundary fallback={<div style={{ color: 'red', padding: '10px' }}>ChatPanel Error</div>}>
              <ChatPanel
                activeSessionId={c.activeSessionId}
                messages={c.messages}
                busy={c.busy}
                loadingSessionDetail={c.loadingSessionDetail}
                loadingLabel={c.loadingLabel}
                messagesEndRef={c.messagesEndRef || { current: null }}
                chatInput={c.chatInput}
                setChatInput={c.setChatInput}
                handleChatSubmit={c.handleChatSubmit}
                canRetryQuestion={c.canRetryQuestion}
                handleRetryQuestion={c.handleRetryQuestion}
                handleStartNewConversation={c.handleStartNewConversation}
                handleFileUpload={c.handleFileUpload}
                handlePdfUpload={c.handlePdfUpload}
              />
            </ErrorBoundary>
          </div>
        </main>
        {designOpened && (
          <div className="workbench-view" hidden={page !== 'design'}>
            <ExperimentDesignPanel key={designRevision} sourceSessionId={designBasis} busy={c.busy}
              visible={page === 'design'} onOpenResult={openResult} />
          </div>
        )}
        {showPlanUpload && (
          <PlanResultUploadDialog busy={c.busy} onClose={() => setShowPlanUpload(false)}
            onUpload={(file, plan) => {
              setShowPlanUpload(false);
              void c.handleExperimentResultUpload(file, plan);
            }} />
        )}
        {showBaselines && (
          <BaselineDrawer sessionId={c.activeSessionId} onClose={() => setShowBaselines(false)}
            onOpenResult={openResult} />
        )}
      </div>
    </ErrorBoundary>
  );
}