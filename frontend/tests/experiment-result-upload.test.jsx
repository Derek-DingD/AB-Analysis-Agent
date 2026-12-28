import { act, renderHook, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';

import { apiClient } from '../src/api/client';
import { useAppOrchestrator } from '../src/useAppOrchestrator';

vi.mock('../src/api/client', () => ({
  apiClient: {
    getApiStatus: vi.fn(),
    getSessions: vi.fn(),
    analyzeUpload: vi.fn(),
  },
  createRequestController: () => new AbortController(),
  isRequestCanceled: () => false,
  normalizeApiError: error => error.message,
}));

it('sends the confirmed version only with the explicitly linked result file', async () => {
  const plan = { plan_id: 'saved-v1', title: '体验权益实验', version: 1 };
  const linked = new File(['group,n'], 'late-result.csv');
  const ordinary = new File(['group,n'], 'unrelated.csv');
  apiClient.getApiStatus.mockResolvedValue({ data: { ok: true, state: 'ok' } });
  apiClient.getSessions.mockResolvedValue({ data: { sessions: [] } });
  apiClient.analyzeUpload
    .mockResolvedValueOnce({ data: { report: '关联分析报告', session_id: 'linked', experiment_plan: plan } })
    .mockResolvedValueOnce({ data: { report: '独立分析报告', session_id: 'ordinary' } });

  const { result } = renderHook(useAppOrchestrator);
  await waitFor(() => expect(result.current.busy).toBe(false));
  expect(result.current.apiStatus.ok).toBe(true);

  await act(() => result.current.handleExperimentResultUpload(linked, plan));
  expect(apiClient.analyzeUpload.mock.calls[0][0].get('experiment_plan_id')).toBe(plan.plan_id);
  expect(apiClient.analyzeUpload.mock.calls[0][0].get('file').name).toBe(linked.name);
  expect(result.current.activeExperimentPlan).toEqual(plan);

  await act(() => result.current.handleFileUpload({ target: { files: [ordinary] } }));
  expect(apiClient.analyzeUpload.mock.calls[1][0].has('experiment_plan_id')).toBe(false);
  expect(apiClient.analyzeUpload.mock.calls[1][0].get('file').name).toBe(ordinary.name);
  expect(result.current.activeExperimentPlan).toBeNull();
});
