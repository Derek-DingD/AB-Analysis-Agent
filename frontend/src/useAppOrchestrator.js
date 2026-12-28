import { useEffect, useRef, useState } from 'react';

import { useAnalysisState } from './state/useAnalysisState';
import { DEFAULT_API_STATUS, useAuthState } from './state/useAuthState';
import { useChatState } from './state/useChatState';
import { useSessionState } from './state/useSessionState';
import {
  apiClient,
  createRequestController,
  isRequestCanceled,
  normalizeApiError,
} from './api/client';
import { DEFAULT_GREETING, createMessage } from './constants/ui';

const FLOW_STATE = {
  UNREADY: 'UNREADY',
  READY: 'READY',
  ANALYZING: 'ANALYZING',
  SESSION_READY: 'SESSION_READY',
  CHATTING: 'CHATTING',
};

function normalizeApiStatusPayload(rawStatus) {
  if (!rawStatus || typeof rawStatus !== 'object') {
    return DEFAULT_API_STATUS;
  }

  return {
    ok: Boolean(rawStatus.ok),
    state: rawStatus.state || DEFAULT_API_STATUS.state,
    message: rawStatus.message || DEFAULT_API_STATUS.message,
    missingRequirements: Array.isArray(rawStatus.missing_requirements) ? rawStatus.missing_requirements : [],
    nextAction: rawStatus.next_action || DEFAULT_API_STATUS.nextAction,
    providerHint: rawStatus.provider_hint || null,
    authMethod: rawStatus.auth_method || null,
    details: rawStatus.details && typeof rawStatus.details === 'object' ? rawStatus.details : {},
  };
}

function buildApiGuidance(status) {
  return status?.message || DEFAULT_API_STATUS.message;
}

export function useAppOrchestrator() {
  const auth = useAuthState();
  const analysis = useAnalysisState();
  const session = useSessionState();
  const chat = useChatState();

  const [isBootstrapping, setIsBootstrapping] = useState(false);
  const [flowState, setFlowState] = useState(FLOW_STATE.UNREADY);
  const [analysisLoadingText, setAnalysisLoadingText] = useState('正在读取实验配置与原始数据...');

  const messagesEndRef = useRef(null);
  const fileInputRef = useRef(null);
  const uploadInProgress = useRef(false);
  const pdfFileInputRef = useRef(null);
  const [selectedPdfFile, setSelectedPdfFile] = useState(null);
  const [extractedPdfText, setExtractedPdfText] = useState('');
  const [isUploadingPdf, setIsUploadingPdf] = useState(false);
  const [retryQuestion, setRetryQuestion] = useState(null);
  const [activeExperimentPlan, setActiveExperimentPlan] = useState(null);
  const bootstrapControllerRef = useRef(null);
  const sessionDetailControllerRef = useRef(null);

  const busy = analysis.isAnalyzing || chat.isChatting;
  const uiBusy = busy || isBootstrapping;

  useEffect(() => {
    let intervalId;
    if (analysis.isAnalyzing) {
      const phrases = [
        '正在读取实验配置与原始数据...',
        '正在清洗数据并过滤异常值...',
        '正在校验控制组与实验组分流比例 (AA Check)...',
        '正在计算核心指标统计显著性 (P-Value)...',
        '正在计算多维度置信区间...',
        '正在检测局部人群 (Segment) 异动...',
        '大模型正在根据显著性提炼核心结论...',
        '大模型正在生成实验风险归因分析...',
        '正在生成 Markdown 结构与图表排版...',
        '即将完成，请稍候...'
      ];
      let index = 0;
      setAnalysisLoadingText(phrases[index]);
      
      intervalId = setInterval(() => {
        index = (index + 1) % phrases.length;
        setAnalysisLoadingText(phrases[index]);
      }, 1500);
    } else {
      setAnalysisLoadingText('正在读取实验配置与原始数据...');
    }

    return () => {
      if (intervalId) {
        clearInterval(intervalId);
      }
    };
  }, [analysis.isAnalyzing]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [chat.messages]);

  const appendSystemNotice = (level, content) => {
    chat.pushSystemNotice(level, content);
  };

  const resetConversationState = () => {
    setRetryQuestion(null);
    setActiveExperimentPlan(null);
    chat.resetMessagesToDefault();
    analysis.setCurrentReport('');
    analysis.setCurrentReportTitle('');
    chat.setQaMode(false);
    chat.setQaStep(0);
    chat.setQaAnswers({});
  };

  const hydrateMessagesFromSession = (detail, experimentPlan) => {
    setRetryQuestion(null);
    setActiveExperimentPlan(experimentPlan || (detail?.experiment_plan_id ? { plan_id: detail.experiment_plan_id } : null));
    chat.setQaMode(false);
    chat.setQaStep(0);
    chat.setQaAnswers({});
    const restored = [];
    const report = detail?.analysis_context?.report || '';
    const fileName = detail?.file || '';
    const title = detail?.title || '';
    if (report) {
      restored.push(createMessage('ai', report));
    }
    analysis.setCurrentReport(report);
    analysis.setCurrentReportTitle(fileName || title || 'ab-analysis-report');

    const history = detail?.messages || [];
    history.forEach((msg) => {
      const type = msg.role === 'user' ? 'user' : 'ai';
      restored.push(createMessage(type, msg.content || ''));
    });

    if (restored.length === 0) {
      resetConversationState();
      return;
    }
    chat.setMessages(restored);
  };

  const validateApi = async ({ silent = false, signal } = {}) => {
    auth.setValidatingApi(true);
    auth.setApiStatus({
      ...auth.apiStatus,
      state: 'checking',
      message: '验证中...',
    });
    try {
      const response = await apiClient.validateApi({ signal });
      const nextStatus = normalizeApiStatusPayload(response.data);
      const ok = Boolean(nextStatus.ok);
      auth.setApiStatus(nextStatus);
      if (ok) {
        if (!silent) {
          chat.appendMessage('ai', '✅ API 验证通过，可以开始分析和追问。');
        }
        return true;
      }
      if (!silent) {
        chat.appendMessage('ai', `⚠️ API 尚未就绪: ${buildApiGuidance(nextStatus)}`);
      }
      return false;
    } catch (error) {
      if (isRequestCanceled(error)) {
        return false;
      }
      const msg = normalizeApiError(error, 'API 验证请求失败，请检查后端服务。');
      auth.setApiStatus({
        ...DEFAULT_API_STATUS,
        state: 'error',
        message: msg,
        nextAction: 'validate_api',
      });
      if (!silent) {
        chat.appendMessage('ai', `❌ API 验证失败: ${msg}`);
      }
      return false;
    } finally {
      auth.setValidatingApi(false);
    }
  };

  const ensureApiReady = async () => {
    return auth.apiStatus.ok;
  };

  const fetchApiStatus = async ({ signal } = {}) => {
    try {
      const response = await apiClient.getApiStatus({ signal });
      const nextStatus = normalizeApiStatusPayload(response.data);
      auth.setApiStatus(nextStatus);
    } catch (error) {
      if (isRequestCanceled(error)) {
        return;
      }
      auth.setApiStatus({
        ...DEFAULT_API_STATUS,
        state: 'error',
        message: '无法获取 API 状态，请检查后端服务。',
      });
    }
  };

  const loadSessionDetail = async (sessionId, { silent = false, signal, experimentPlan } = {}) => {
    if (!sessionId) {
      return;
    }

    if (!signal) {
      sessionDetailControllerRef.current?.abort();
      sessionDetailControllerRef.current = createRequestController();
      signal = sessionDetailControllerRef.current.signal;
    }

    session.setLoadingSessionDetail(true);
    try {
      const response = await apiClient.getSessionDetail(sessionId, { signal });
      session.setActiveSessionId(sessionId);
      hydrateMessagesFromSession(response.data, experimentPlan);
      setFlowState(FLOW_STATE.SESSION_READY);
      if (!silent) {
        chat.appendMessage('ai', '📌 已加载历史会话，可继续追问。');
      }
    } catch (error) {
      if (isRequestCanceled(error)) {
        return;
      }
      const msg = normalizeApiError(error, '加载会话失败。');
      appendSystemNotice('error', msg);
      chat.appendMessage('ai', `❌ ${msg}`);
    } finally {
      session.setLoadingSessionDetail(false);
    }
  };

  const fetchSessions = async ({ restoreLatest = false, signal } = {}) => {
    session.setLoadingSessions(true);
    try {
      const response = await apiClient.getSessions(20, { signal });
      const sessions = response.data?.sessions || [];
      session.setSessionList(sessions);
      if (restoreLatest) {
        if (sessions.length > 0) {
          await loadSessionDetail(sessions[0].session_id, { silent: true, signal });
        } else {
          session.setActiveSessionId('');
          resetConversationState();
          setFlowState(FLOW_STATE.READY);
        }
      }
      return sessions;
    } catch (error) {
      if (!isRequestCanceled(error) && restoreLatest) {
        resetConversationState();
      }
      return [];
    } finally {
      session.setLoadingSessions(false);
    }
  };

  const applyAnalysisResponse = async (responseData, { skipSuccessMessage = false } = {}) => {
    setRetryQuestion(null);
    const report = responseData?.report || '未返回报告内容。';
    const newSessionId = responseData?.session_id || '';
    const fileName = responseData?.analysis_meta?.file || '';
    setActiveExperimentPlan(responseData?.experiment_plan || null);
    if (responseData?.experiment_plan) {
      chat.appendMessage('ai', `📎 结果已关联「${responseData.experiment_plan.title}」v${responseData.experiment_plan.version}。`);
    }

    chat.appendMessage('ai', report);
    analysis.setCurrentReport(report);
    analysis.setCurrentReportTitle(fileName || 'ab-analysis-report');

    if (newSessionId) {
      session.setActiveSessionId(newSessionId);
      if (!skipSuccessMessage) {
        chat.appendMessage('ai', '💬 分析完成，可在下方继续追问（支持模板总结和自由提问）。');
      }
      await fetchSessions();
      setFlowState(FLOW_STATE.SESSION_READY);
    }
  };

  const analyzeUploadedFile = async (file, experimentPlan = null) => {
    if (!file || uiBusy || uploadInProgress.current) return;

    uploadInProgress.current = true;
    try {
      if (!await ensureApiReady()) {
        chat.appendMessage('ai', `⚠️ 请先完成 API 验证再分析。${buildApiGuidance(auth.apiStatus)}`);
        return;
      }

      const formData = new FormData();
      formData.append('file', file);
      if (experimentPlan) {
        formData.append('experiment_plan_id', experimentPlan.plan_id);
        setSelectedPdfFile(null);
        setExtractedPdfText('');
      } else if (extractedPdfText) {
        formData.append('pdf_text', extractedPdfText);
      }

      const target = experimentPlan ? `（${experimentPlan.title} · v${experimentPlan.version}）` : '';
      chat.appendMessage('user', `已上传文件: ${file.name}${target}`);
      analysis.setIsAnalyzing(true);
      setFlowState(FLOW_STATE.ANALYZING);

      const response = await apiClient.analyzeUpload(formData);
      await applyAnalysisResponse(response.data);
    } catch (error) {
      const errorMsg = normalizeApiError(error, '分析过程中发生错误，请检查后端服务或文件格式。');
      appendSystemNotice('error', errorMsg);
      chat.appendMessage('ai', `❌ 出错了: ${errorMsg}`);
      setFlowState(session.activeSessionId ? FLOW_STATE.SESSION_READY : FLOW_STATE.READY);
    } finally {
      uploadInProgress.current = false;
      analysis.setIsAnalyzing(false);
    }
  };

  const handleFileUpload = (event) => {
    const file = event.target.files?.[0];
    if (fileInputRef.current) fileInputRef.current.value = '';
    return analyzeUploadedFile(file);
  };

  const handleExperimentResultUpload = (file, plan) => {
    if (!plan?.plan_id) return;
    return analyzeUploadedFile(file, plan);
  };

  const sendChatMessage = async (rawMessage, { questionType = 'auto' } = {}) => {
    const message = rawMessage.trim();
    if (!message || uiBusy) {
      return;
    }

    if (!session.activeSessionId) {
      chat.appendMessage('ai', '❌ 请先完成一次分析，生成会话后再追问。');
      return;
    }

    setRetryQuestion(null);
    chat.appendMessage('user', message);
    chat.setIsChatting(true);
    setFlowState(FLOW_STATE.CHATTING);

    try {
      const payload = {
        session_id: session.activeSessionId,
        message,
        question_type: questionType,
      };

      const response = await apiClient.sendChatMessage(payload);
      const answer = response.data?.answer || '未返回回答内容。';
      chat.appendMessage('ai', answer);
      const qualityMeta = response.data?.quality_meta || {};
      if (qualityMeta?.passed === false) {
        setRetryQuestion({ sessionId: session.activeSessionId, message, questionType });
      }
      chat.setChatInput('');
      await fetchSessions();
      setFlowState(FLOW_STATE.SESSION_READY);
    } catch (error) {
      const errorMsg = normalizeApiError(error, '追问失败，请稍后重试。');
      setRetryQuestion({ sessionId: session.activeSessionId, message, questionType });
      appendSystemNotice('error', errorMsg);
      chat.appendMessage('ai', `❌ 追问失败: ${errorMsg}`);
      setFlowState(FLOW_STATE.SESSION_READY);
    } finally {
      chat.setIsChatting(false);
    }
  };

  const canRetryQuestion = Boolean(retryQuestion && retryQuestion.sessionId === session.activeSessionId);
  const handleRetryQuestion = async () => {
    if (canRetryQuestion) {
      await sendChatMessage(retryQuestion.message, { questionType: retryQuestion.questionType });
    }
  };

  const handleChatSubmit = async (event) => {
    event.preventDefault();
    await sendChatMessage(chat.chatInput);
  };

  const handleTemplateClick = async (template) => {
    const prompt = typeof template === 'string' ? template : template?.prompt;
    const questionType = typeof template === 'object' ? (template?.questionType || 'auto') : 'auto';
    await sendChatMessage(prompt, { questionType });
  };

  const handleSaveReportAsPdf = async () => {
    if (!analysis.currentReport || !analysis.currentReport.trim()) {
      chat.appendMessage('ai', '❌ 当前会话没有可保存的报告，请先完成一次分析。');
      return;
    }
    
    const dateStr = new Date().toISOString().split('T')[0];
    const filename = `Analysis_Report_${dateStr}.pdf`;

    try {
      chat.appendMessage('ai', '⏳ 正在生成 PDF，请稍候...');
      const response = await apiClient.exportPdf({ markdown: analysis.currentReport });
      const blob = new Blob([response.data], { type: 'application/pdf' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      chat.appendMessage('ai', '✅ PDF 已成功下载。');
    } catch (error) {
      console.error(error);
      chat.appendMessage('ai', '❌ 保存 PDF 失败，请稍后重试。');
    }
  };

  const handleShareViaEmail = async () => {
    if (!analysis.currentReport || !analysis.currentReport.trim()) {
      chat.appendMessage('ai', '❌ 当前会话没有可分享的报告，请先完成一次分析。');
      return;
    }

    const report = analysis.currentReport;
    let conclusionText = '';
    
    // Extract the conclusion section. 
    // It typically starts with 【实验结论】 and ends before 【数据报表】, large tables, or ---.
    const conclusionMatch = report.match(/(?:【实验结论】|## 实验结论|### 实验结论|实验结论)([\s\S]*?)(?:【|##|---|\||\n\n\n|$)/);
    if (conclusionMatch && conclusionMatch[1]) {
      conclusionText = conclusionMatch[1].trim();
    } else {
      // Fallback: just take the first 500 characters
      conclusionText = report.substring(0, 500).trim() + (report.length > 500 ? '...' : '');
    }

    const displayFileName = analysis.currentReportTitle || '实验数据';
    const cleanBaseName = displayFileName.replace(/\.(xlsx|xls|csv)$/i, '') || 'ab-analysis-report';
    
    // Limit report to 4000 characters to prevent mailto length limits from crashing or truncating
    const safeReportText = report.length > 4000 ? report.substring(0, 4000) + '\n\n... (为了防止邮件字数超限，完整分析细节请查看已自动下载的分析报告附件)' : report;

    const emailSubject = encodeURIComponent(`[A/B 实验分析] ${cleanBaseName}`);
    const emailBody = encodeURIComponent(
      `Hi all,\n\n` +
      `这是本次 A/B 测试的完整分析报告与核心结论，请查阅：\n\n` +
      `==================================================\n` +
      `${safeReportText}\n` +
      `==================================================\n\n` +
      `附件说明：\n` +
      `1. 【实验指标数据】（附件：${displayFileName}）\n` +
      `2. 【核心结论】（附件：${cleanBaseName}_核心结论.md）\n` +
      `3. 【数据分析报告】（附件：${cleanBaseName}_数据分析报告.md，包含完整报告）\n\n` +
      `（温馨提示：系统已在浏览器为您自动下载了以上 3 个相关附件，您可以将其手动拖入/粘贴到邮件附件中一同发送。）\n\n` +
      `Best regards,\n` +
      `A/B Analysis Agent`
    );

    chat.appendMessage('ai', '⏳ 正在为您准备邮件附件，请稍候...');

    const helperDownloadBlob = (blob, filename) => {
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    };

    let dataDownloaded = false;
    // 1. Download active statistical data file from backend
    if (analysis.currentReportTitle) {
      try {
        const fileResponse = await apiClient.downloadFile(analysis.currentReportTitle);
        const dataBlob = new Blob([fileResponse.data], { type: 'application/octet-stream' });
        helperDownloadBlob(dataBlob, displayFileName);
        dataDownloaded = true;
      } catch (err) {
        console.error('Failed to download raw data file:', err);
      }
    }

    // 2. Download Core Conclusion MD file
    try {
      const conclusionBlob = new Blob([`# 核心结论 - ${cleanBaseName}\n\n${conclusionText}`], { type: 'text/markdown;charset=utf-8' });
      helperDownloadBlob(conclusionBlob, `${cleanBaseName}_核心结论.md`);
    } catch (err) {
      console.error('Failed to download core conclusion md:', err);
    }

    // 3. Download Full Analysis Report MD file
    try {
      const reportBlob = new Blob([report], { type: 'text/markdown;charset=utf-8' });
      helperDownloadBlob(reportBlob, `${cleanBaseName}_数据分析报告.md`);
    } catch (err) {
      console.error('Failed to download full analysis report md:', err);
    }

    // 4. Launch mail client
    const mailtoLink = `mailto:?subject=${emailSubject}&body=${emailBody}`;
    window.location.href = mailtoLink;

    // 5. Output guidance message in chat panel
    chat.appendMessage('ai', 
      `✅ 已成功为您在浏览器中自动生成并下载了 3 个附件：\n` +
      `1. 📊 实验数据文件：**${displayFileName}**\n` +
      `2. 📝 核心结论：**${cleanBaseName}_核心结论.md**\n` +
      `3. 📄 完整数据分析报告：**${cleanBaseName}_数据分析报告.md**\n\n` +
      `同时已为您唤起系统邮件，您只需直接在邮件中附上这 3 个已下载的文件即可发送！`
    );
  };

  const handleCopyReport = async () => {
    if (!analysis.currentReport || !analysis.currentReport.trim()) {
      chat.appendMessage('ai', '❌ 没有可复制的报告内容。');
      return;
    }
    try {
      await navigator.clipboard.writeText(analysis.currentReport);
      chat.appendMessage('ai', '✅ 报告已成功复制到剪贴板！');
    } catch (err) {
      console.error(err);
      chat.appendMessage('ai', '❌ 复制失败，请手动选择复制。');
    }
  };

  const triggerFileInput = () => {
    if (uiBusy) {
      return;
    }
    fileInputRef.current?.click();
  };

  const triggerPdfFileInput = () => {
    if (uiBusy || isUploadingPdf) {
      return;
    }
    pdfFileInputRef.current?.click();
  };

  const handlePdfUpload = async (event) => {
    const file = event.target.files?.[0];
    if (!file) {
      return;
    }
    if (file.name.toLowerCase().endsWith('.pdf') === false) {
      chat.appendMessage('ai', '⚠️ 请选择 PDF 格式的文件！');
      return;
    }

    setIsUploadingPdf(true);
    chat.appendMessage('ai', `📎 正在读取并提取 PDF 实验背景: **${file.name}**...`);

    const formData = new FormData();
    formData.append('pdf_file', file);

    try {
      const response = await apiClient.uploadPdf(formData);
      if (response.data?.ok) {
        setSelectedPdfFile(file);
        const pdfText = response.data.pdf_text || '';
        setExtractedPdfText(pdfText);

        if (session.activeSessionId && !activeExperimentPlan) {
          chat.appendMessage('ai', `✅ 成功解析并提取 PDF 实验背景信息！正在结合此业务背景为您重置并重新生成更深度的实验分析报告...`);
          
          chat.setIsChatting(true);
          setFlowState(FLOW_STATE.CHATTING);
          
          try {
            const combinedMessage = `请结合以下已上传的 PDF 业务背景重新生成这份实验分析报告，使报告更具深度，并在报告开头增加业务背景部分。\n\nPDF业务背景内容如下：\n${pdfText}`;
            const payload = {
              session_id: session.activeSessionId,
              message: combinedMessage,
              question_type: 'freeform',
            };
            
            const responseChat = await apiClient.sendChatMessage(payload);
            const answer = responseChat.data?.answer || '未返回报告内容。';
            
            chat.appendMessage('ai', answer);
            if (responseChat.data?.quality_meta?.passed !== false && responseChat.data?.answer) {
              analysis.setCurrentReport(answer);
            }
            await fetchSessions();
          } catch (errorChat) {
            const errorMsg = normalizeApiError(errorChat, '重新生成报告失败。');
            appendSystemNotice('error', errorMsg);
            chat.appendMessage('ai', `❌ 重新生成报告失败: ${errorMsg}`);
          } finally {
            chat.setIsChatting(false);
            setFlowState(FLOW_STATE.SESSION_READY);
          }
        } else {
          chat.appendMessage('ai', `✅ 成功解析并提取 PDF 背景信息！已为您在内存中暂存该背景。接下来进行数据分析时，大模型将自动参考 PDF 背景生成定制化深度洞察。`);
        }
      } else {
        chat.appendMessage('ai', '⚠️ 解析 PDF 失败，大模型生成报告时可能无法融合该背景。您可以直接在聊天中发送背景文本。');
      }
    } catch (error) {
      const errorMsg = normalizeApiError(error, 'PDF 解析出错。');
      chat.appendMessage('ai', `⚠️ PDF 解析失败: ${errorMsg}。但您仍可继续分析，或者直接在下方聊天框补充您的业务背景。`);
    } finally {
      setIsUploadingPdf(false);
      if (pdfFileInputRef.current) {
        pdfFileInputRef.current.value = '';
      }
    }
  };

  const clearPdfFile = () => {
    setSelectedPdfFile(null);
    setExtractedPdfText('');
    chat.appendMessage('ai', '🗑️ 已清除当前上传的 PDF 实验背景。');
  };

  const handleStartNewConversation = ({ force = false } = {}) => {
    if (uiBusy) {
      return;
    }

    const hasContext =
      Boolean(session.activeSessionId) ||
      Boolean(analysis.currentReport && analysis.currentReport.trim()) ||
      chat.messages.length > 1 ||
      (chat.messages[0]?.content || '') !== DEFAULT_GREETING;

    if (!force && hasContext) {
      const confirmed = window.confirm('将清空当前对话与上下文，是否继续新开对话？');
      if (!confirmed) {
        return;
      }
    }

    session.setActiveSessionId('');
    chat.setChatInput('');
    resetConversationState();
    setFlowState(FLOW_STATE.READY);
  };

  const bootstrapApp = async () => {
    bootstrapControllerRef.current?.abort();
    const controller = createRequestController();
    bootstrapControllerRef.current = controller;

    setIsBootstrapping(true);
    setFlowState(FLOW_STATE.UNREADY);
    try {
      await fetchApiStatus({ signal: controller.signal });

      await fetchSessions({ restoreLatest: false, signal: controller.signal });
      session.setActiveSessionId('');
      chat.setChatInput('');
      resetConversationState();
      setFlowState(FLOW_STATE.READY);
    } catch (error) {
      if (!isRequestCanceled(error)) {
        session.setActiveSessionId('');
        chat.setChatInput('');
        resetConversationState();
        setFlowState(FLOW_STATE.READY);
        appendSystemNotice('error', '初始化失败，已回退到新会话。');
      }
    } finally {
      setIsBootstrapping(false);
    }
  };

  useEffect(() => {
    bootstrapApp();
    return () => {
      bootstrapControllerRef.current?.abort();
      sessionDetailControllerRef.current?.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const apiStatusLabel = auth.apiStatus.state === 'ok'
    ? `已通过: ${auth.apiStatus.message}`
    : auth.apiStatus.state === 'checking'
      ? auth.apiStatus.message
      : auth.apiStatus.message;

  const loadingLabel = analysis.isAnalyzing
    ? analysisLoadingText
    : chat.isChatting
      ? '正在生成回复，请稍候...'
      : '初始化中...';

  return {
    messages: chat.messages,
    busy: uiBusy,
    isLoading: analysis.isAnalyzing,
    sendingChat: chat.isChatting,
    isBootstrapping,
    flowState,
    chatInput: chat.chatInput,
    setChatInput: chat.setChatInput,
    currentReport: analysis.currentReport,
    sessionList: session.sessionList,
    activeSessionId: session.activeSessionId,
    setActiveSessionId: session.setActiveSessionId,
    loadingSessions: session.loadingSessions,
    loadingSessionDetail: session.loadingSessionDetail,
    validatingApi: auth.validatingApi,
    apiStatus: auth.apiStatus,
    apiStatusLabel,
    apiGuidance: buildApiGuidance(auth.apiStatus),
    systemNotices: chat.systemNotices,
    messagesEndRef,
    fileInputRef,
    pdfFileInputRef,
    selectedPdfFile,
    activeExperimentPlan,
    handleExperimentResultUpload,
    isUploadingPdf,
    triggerPdfFileInput,
    handlePdfUpload,
    clearPdfFile,
    validateApi,
    fetchSessions,
    loadSessionDetail,
    handleFileUpload,
    handleTemplateClick,
    handleChatSubmit,
    canRetryQuestion,
    handleRetryQuestion,
    handleSaveReportAsPdf,
    handleShareViaEmail,
    handleCopyReport,
    triggerFileInput,
    handleStartNewConversation,
    canSaveReport: Boolean(analysis.currentReport && analysis.currentReport.trim()),
    loadingLabel,
  };
}
