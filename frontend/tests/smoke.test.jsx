import { describe, expect, it, beforeAll, afterEach } from 'vitest';
import { render, screen, fireEvent, cleanup } from '@testing-library/react';

import AppShell from '../src/AppShell';
import { createMessage } from '../src/constants/ui';

// Mock Canvas getContext to suppress warnings in test environment
beforeAll(() => {
  HTMLCanvasElement.prototype.getContext = () => {
    return {
      fillRect: () => {},
      clearRect: () => {},
      getImageData: (x, y, w, h) => ({ data: new Array(w * h * 4) }),
      putImageData: () => {},
      createImageData: () => ([]),
      setTransform: () => {},
      drawImage: () => {},
      save: () => {},
      fillText: () => {},
      restore: () => {},
      beginPath: () => {},
      moveTo: () => {},
      lineTo: () => {},
      closePath: () => {},
      stroke: () => {},
      translate: () => {},
      scale: () => {},
      rotate: () => {},
      arc: () => {},
      fill: () => {},
      measureText: () => ({ width: 0 }),
      transform: () => {},
      rect: () => {},
      clip: () => {},
    };
  };
});

afterEach(() => {
  cleanup();
});

describe('app smoke', () => {
  it('renders title', () => {
    render(
      <AppShell
        c={{
          validatingApi: false,
          apiStatusLabel: '系统已启动，尚未完成 模型 API 验证。',
          apiStatus: {
            state: 'unconfigured',
            message: '系统已启动，尚未完成 模型 API 验证。',
            missingRequirements: [],
            nextAction: 'validate_api',
            providerHint: null,
          },
          apiGuidance: '系统已启动，尚未完成 模型 API 验证。 下一步：点击“验证 API”。',
          busy: false,
          validateApi: () => {},
          sessionList: [],
          activeSessionId: '',
          setActiveSessionId: () => {},
          loadSessionDetail: async () => {},
          handleStartNewConversation: () => {},
          fetchSessions: async () => {},
          loadingSessions: false,
          handleSaveReportAsPdf: () => {},
          canSaveReport: false,
          selectedLocalFile: '',
          setSelectedLocalFile: () => {},
          localFiles: [],
          loadingLocalFiles: false,
          handleAnalyzeLocal: () => {},
          fetchLocalFiles: async () => {},
          fileInputRef: { current: null },
          handleFileUpload: () => {},
          triggerFileInput: () => {},
          handleTemplateClick: async () => {},
          messages: [createMessage('ai', 'hello')],
          loadingSessionDetail: false,
          loadingLabel: 'loading',
          messagesEndRef: { current: null },
          chatInput: '',
          setChatInput: () => {},
          handleChatSubmit: async () => {},
        }}
      />
    );
    expect(screen.getByRole('heading', { level: 1, name: 'AB实验Agent' })).toBeInTheDocument();
  });

  it('triggers PDF print when export PDF button is clicked', () => {
    // We mock handleSaveReportAsPdf in the controller instead
    let pdfCalled = false;

    render(
      <AppShell
        c={{
          validatingApi: false,
          apiStatusLabel: '',
          apiStatus: { state: 'unconfigured' },
          apiGuidance: '',
          busy: false,
          validateApi: () => {},
          sessionList: [],
          activeSessionId: '',
          setActiveSessionId: () => {},
          loadSessionDetail: async () => {},
          handleStartNewConversation: () => {},
          fetchSessions: async () => {},
          loadingSessions: false,
          handleSaveReportAsPdf: () => { pdfCalled = true; },
          canSaveReport: true, // Need true to enable the button
          selectedLocalFile: '',
          setSelectedLocalFile: () => {},
          localFiles: [],
          loadingLocalFiles: false,
          handleAnalyzeLocal: () => {},
          fetchLocalFiles: async () => {},
          fileInputRef: { current: null },
          handleFileUpload: () => {},
          triggerFileInput: () => {},
          handleTemplateClick: async () => {},
          messages: [],
          loadingSessionDetail: false,
          loadingLabel: '',
          messagesEndRef: { current: null },
          chatInput: '',
          setChatInput: () => {},
          handleChatSubmit: async () => {},
        }}
      />
    );
    
    // In AnalysisSidebar or SessionPanel, there should be "导出 PDF"
    const pdfButtons = screen.getAllByText('导出 PDF');
    expect(pdfButtons.length).toBeGreaterThan(0);
    
    // Click the first one's closest button element just in case
    const button = pdfButtons[0].closest('button');
    fireEvent.click(button || pdfButtons[0]);
    expect(pdfCalled).toBe(true);
  });

  it('triggers audience insight templates from the sidebar', () => {
    const clickedTemplates = [];

    render(
      <AppShell
        c={{
          validatingApi: false,
          apiStatusLabel: '',
          apiStatus: { state: 'unconfigured' },
          apiGuidance: '',
          busy: false,
          validateApi: () => {},
          sessionList: [],
          activeSessionId: 'session-1',
          setActiveSessionId: () => {},
          loadSessionDetail: async () => {},
          handleStartNewConversation: () => {},
          fetchSessions: async () => {},
          loadingSessions: false,
          handleSaveReportAsPdf: () => {},
          canSaveReport: true,
          selectedLocalFile: '',
          setSelectedLocalFile: () => {},
          localFiles: [],
          loadingLocalFiles: false,
          handleAnalyzeLocal: () => {},
          fetchLocalFiles: async () => {},
          fileInputRef: { current: null },
          handleFileUpload: () => {},
          triggerFileInput: () => {},
          handleTemplateClick: async (template) => { clickedTemplates.push(template.label); },
          messages: [createMessage('ai', 'hello')],
          loadingSessionDetail: false,
          loadingLabel: '',
          messagesEndRef: { current: null },
          chatInput: '',
          setChatInput: () => {},
          handleChatSubmit: async () => {},
        }}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: '人群整体结论' }));
    fireEvent.click(screen.getByRole('button', { name: '细分人群结论' }));

    expect(clickedTemplates).toEqual(['人群整体结论', '细分人群结论']);
    expect(screen.queryByText(/开发中|建设中/)).not.toBeInTheDocument();
  });
});
