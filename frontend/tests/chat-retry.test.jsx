import { act, renderHook, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';

import { apiClient } from '../src/api/client';
import { useAppOrchestrator } from '../src/useAppOrchestrator';

vi.mock('../src/api/client', () => ({
  apiClient: {
    getApiStatus: vi.fn(),
    getSessions: vi.fn(),
    analyzeUpload: vi.fn(),
    sendChatMessage: vi.fn(),
    uploadPdf: vi.fn(),
  },
  createRequestController: () => new AbortController(),
  isRequestCanceled: () => false,
  normalizeApiError: (error) => error.message,
}));

it('leaves the evidence visible and retries the same question without replacing the report', async () => {
  const report = '原始实验报告';
  const question = '请分析外呼归因';
  const fallback = '模型服务返回 HTTP 503。已核对的实验数据：购买率 1.51%。';
  apiClient.getApiStatus.mockResolvedValue({ data: { ok: true, state: 'ok' } });
  apiClient.getSessions.mockResolvedValue({ data: { sessions: [] } });
  apiClient.analyzeUpload.mockResolvedValue({ data: { report, session_id: 'sid' } });
  apiClient.sendChatMessage
    .mockResolvedValueOnce({ data: { answer: fallback, quality_meta: { passed: false } } })
    .mockResolvedValueOnce({ data: { answer: '归因结果', quality_meta: { passed: true } } })
    .mockResolvedValueOnce({ data: { answer: fallback, quality_meta: { passed: false } } });
  apiClient.uploadPdf.mockResolvedValue({ data: { ok: true, pdf_text: '合成实验背景' } });

  const { result } = renderHook(useAppOrchestrator);
  await waitFor(() => expect(result.current.apiStatus.ok).toBe(true));
  await act(() => result.current.handleFileUpload({ target: { files: [new File(['a,b'], 'test.csv')] } }));
  act(() => result.current.setChatInput(question));
  await act(() => result.current.handleChatSubmit({ preventDefault() {} }));

  expect(result.current.messages.at(-1).content).toBe(fallback);
  expect(result.current.canRetryQuestion).toBe(true);
  await act(() => result.current.handleRetryQuestion());

  expect(apiClient.sendChatMessage.mock.calls[0][0]).toEqual(apiClient.sendChatMessage.mock.calls[1][0]);
  expect(result.current.messages.at(-1).content).toBe('归因结果');
  expect(result.current.canRetryQuestion).toBe(false);

  await act(() => result.current.handlePdfUpload({ target: { files: [new File(['pdf'], 'test.pdf')] } }));
  expect(result.current.currentReport).toBe(report);
});
