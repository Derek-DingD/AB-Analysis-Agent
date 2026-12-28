import axios from 'axios';

export const API_BASE = (import.meta.env.VITE_API_BASE || '/api/v1/abagent').replace(/\/$/, '');

const http = axios.create({
  baseURL: API_BASE,
  timeout: 660_000, // 给后端 10 分钟的模型请求留出响应时间
});

function withSignal(config = {}, signal) {
  if (!signal) {
    return config;
  }
  return { ...config, signal };
}

export function createRequestController() {
  return new AbortController();
}

export function isRequestCanceled(error) {
  return axios.isCancel(error) || error?.code === 'ERR_CANCELED' || error?.name === 'CanceledError';
}

export function normalizeApiError(error, fallbackMessage = '请求失败，请稍后重试。') {
  if (isRequestCanceled(error)) {
    return '请求已取消';
  }
  const detail =
    error?.response?.data?.detail ||
    error?.response?.data?.message ||
    error?.message;
  if (Array.isArray(detail)) {
    return detail.map(item => item.msg).filter(Boolean).join('，') || fallbackMessage;
  }
  return String(detail || fallbackMessage);
}

export const apiClient = {
  validateApi(options = {}) {
    return http.post('/validate-api', null, withSignal({}, options.signal));
  },
  getApiStatus(options = {}) {
    return http.get('/api-status', withSignal({}, options.signal));
  },
  uploadPdf(formData, options = {}) {
    return http.post('/upload-pdf', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
      ...(options.signal ? { signal: options.signal } : {}),
    });
  },
  analyzeUpload(formData, options = {}) {
    return http.post('/analyze', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
      ...(options.signal ? { signal: options.signal } : {}),
    });
  },
  getExperimentIdeas(options = {}) {
    return http.get('/experiment-ideas', withSignal({}, options.signal));
  },
  getIdeaDiscussion(ideaId, options = {}) {
    return http.get(`/experiment-ideas/${encodeURIComponent(ideaId)}`, withSignal({}, options.signal));
  },
  reviewIdea(payload, options = {}) {
    return http.post('/experiment-ideas/reviews', payload, withSignal({}, options.signal));
  },
  getExperimentPlans(options = {}) {
    return http.get('/experiment-plans', withSignal({}, options.signal));
  },
  draftExperimentPlan(payload, options = {}) {
    return http.post('/experiment-plans/draft', payload, withSignal({}, options.signal));
  },
  confirmExperimentPlan(payload) {
    return http.post('/experiment-plans', payload);
  },
  getBaselines(sessionId, options = {}) {
    return http.get(`/chat/sessions/${encodeURIComponent(sessionId)}/baselines`, withSignal({}, options.signal));
  },
  getSessions(limit = 20, options = {}) {
    return http.get('/chat/sessions', withSignal({ params: { limit } }, options.signal));
  },
  getSessionDetail(sessionId, options = {}) {
    return http.get(`/chat/sessions/${sessionId}`, withSignal({}, options.signal));
  },
  sendChatMessage(payload, options = {}) {
    return http.post('/chat/message', payload, withSignal({}, options.signal));
  },
  exportPdf(payload, options = {}) {
    return http.post('/export-pdf', payload, {
      responseType: 'blob',
      ...withSignal({}, options.signal),
    });
  },
  downloadFile(filePath, options = {}) {
    return http.get('/download-file', {
      params: { file_path: filePath },
      responseType: 'blob',
      ...withSignal({}, options.signal),
    });
  },
};
