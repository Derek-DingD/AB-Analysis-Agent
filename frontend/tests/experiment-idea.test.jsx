import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { expect, it, vi } from 'vitest';

import { apiClient } from '../src/api/client';
import { ExperimentDesignPanel } from '../src/panels/ExperimentWorkbench';

vi.mock('../src/api/client', () => ({
  apiClient: {
    getExperimentIdeas: vi.fn(),
    getExperimentPlans: vi.fn(),
    reviewIdea: vi.fn(),
    draftExperimentPlan: vi.fn(),
    confirmExperimentPlan: vi.fn(),
  },
  isRequestCanceled: () => false,
  normalizeApiError: error => error.message,
}));

it('uses AI on first submission and preserves evidence on follow-up failure', async () => {
  const idea = '电话触达时介绍购机赠送QQ音乐会员，能否提升销量？';
  const baseReview = {
    idea, variable: '优惠', idea_id: 'idea-1', review_id: 'model-1',
    source_session_id: 'source-1', model_status: 'model',
    offer_name: 'QQ音乐会员', common_touch: '电话外呼',
    assessment: {
      hypothesis: '提前告知权益有可能推动购机。',
      risks: ['需关注履约成本。'],
      next_step: '先估算权益兑现成本。',
      question: '旧格式的澄清问题',
      basis_ids: [],
      data_requests: [{ name: '领取率', definition: '领取人数 / 合资格人数', purpose: '核对兑现情况' }],
    },
    evidence: [
      {
        id: '3347', title: '视频权益实验', kind: 'local_result', reason: '对照条件有差异。',
        metric_scope: '原表人群为持机品牌 - iPhone。按原 Notebook 的 A/B 列义展示。',
        metric: {
          name: 'SO转化率', treatment: 'A', control: 'B',
          treatment_rate: '2.0%', control_rate: '1.9%', difference: '0.1pp', significance: '不显著',
          scope: '原表人群为持机品牌 - iPhone。按原 Notebook 的 A/B 列义展示。',
          source: 'CATE_Report_SO转化率分析_A组vsB组.xlsx · Sheet1 · 持机品牌 - iPhone',
        },
      },
      { id: '3195', title: '实物权益实验', reason: '可参考发放流程。', materials: '历史方案材料、实验数据表' },
    ],
  };
  const plan = {
    title: '会员权益实验', idea, variable: '优惠', control_group: 'B',
    a_level: '额外赠送会员', b_level: '不额外赠送会员', fixed_value: '同一到店流程',
    primary_metric: 'SO转化率', denominator: '随机分配用户数', population: '', window_days: 14,
  };
  apiClient.getExperimentPlans.mockResolvedValue({ data: { plans: [] } });
  apiClient.getExperimentIdeas.mockResolvedValue({ data: { ideas: [] } });
  apiClient.reviewIdea
    .mockResolvedValueOnce({ data: baseReview })
    .mockResolvedValueOnce({
      data: { ...baseReview, review_id: 'fallback-1', model_status: 'provider_error', data: '门店历史汇总' },
    });
  apiClient.draftExperimentPlan.mockResolvedValue({
    data: {
      plan, model_status: 'local',
      references: [{ id: '3195', title: '实物权益实验', materials: '历史方案材料、实验数据表' }],
    },
  });
  apiClient.confirmExperimentPlan.mockResolvedValue({
    data: { ...plan, idea_review_id: 'fallback-1', plan_id: 'plan-1', version: 1 },
  });

  render(<ExperimentDesignPanel visible sourceSessionId="source-1" />);
  fireEvent.change(screen.getByLabelText('想验证的业务想法'), { target: { value: idea } });
  fireEvent.click(screen.getByRole('button', { name: '用 AI 研判' }));
  expect(screen.getByRole('button', { name: '正在 AI 研判…' })).toBeDisabled();
  await screen.findByText('视频权益实验');
  expect(screen.getByText('SO转化率 · 持机品牌 - iPhone')).toBeTruthy();
  expect(screen.queryByText(/按原 Notebook|CATE_Report|历史方案材料/)).toBeNull();
  expect(screen.getByText(/两组共用触达方式.*电话外呼/)).toBeTruthy();
  expect(screen.getByText(/暂无在电话外呼场景下测试「QQ音乐会员」/)).toBeTruthy();
  const assessment = screen.getByRole('heading', { name: '业务研判' }).parentElement;
  expect(within(assessment).getByText('AI 研判', { exact: true })).toBeTruthy();
  expect(apiClient.reviewIdea).toHaveBeenCalledTimes(1);
  expect(apiClient.reviewIdea.mock.calls[0][0]).toMatchObject({
    idea, source_session_id: 'source-1', use_model: true,
  });
  fireEvent.change(screen.getByLabelText('补充前期汇总数据'), { target: { value: '门店历史汇总' } });
  fireEvent.click(screen.getByRole('button', { name: '继续 AI 研判' }));
  await screen.findByText(/模型服务暂未返回/);
  expect(screen.getByText('本地预评估', { exact: true })).toBeTruthy();
  expect(screen.getByText('领取率')).toBeTruthy();
  expect(screen.getByText('领取人数 / 合资格人数')).toBeTruthy();
  expect(screen.queryByText(/旧格式的澄清问题|核对兑现情况/)).toBeNull();
  expect(apiClient.reviewIdea.mock.calls[1][0]).toMatchObject({
    idea_id: 'idea-1', data: '门店历史汇总', use_model: true,
  });
  fireEvent.click(screen.getByRole('button', { name: '生成 A/B 草案' }));
  await screen.findByRole('heading', { name: 'A/B 实验方案' });
  expect(screen.queryByText(/历史方案材料/)).toBeNull();
  expect(apiClient.draftExperimentPlan.mock.calls[0][0]).toMatchObject({ idea_review_id: 'fallback-1' });
  fireEvent.click(screen.getByRole('button', { name: '确认方案' }));
  await waitFor(() => expect(apiClient.confirmExperimentPlan.mock.calls[0][0]).toMatchObject({
    idea_review_id: 'fallback-1', source_session_id: 'source-1', control_group: 'B',
  }));
  await screen.findByText(/方案 v1 已确认/);
});
