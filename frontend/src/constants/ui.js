export const DEFAULT_GREETING = '👋你好！我是AB实验分析Agent - 准准，专注于AB实验数据结果分析。我提供专业的A/B测试分析服务，包括统计显著性检验、转化率分析和自动化报告生成。\n\n请上传您的CSV或Excel格式实验数据，以及实验背景PDF，我将为您提供专业的统计分析服务。';

export const TEMPLATE_PROMPTS = [
  {
    label: '人群整体结论',
    prompt: '请基于本次实验结果，分析整体目标人群的表现，提炼关键结论、显著变化、可能原因和后续建议。',
    questionType: 'audience_overall',
  },
  {
    label: '生成实验结论摘要',
    prompt: '请基于本次实验结果生成一份简洁的实验结论摘要，包含核心指标变化、显著性判断和最终结论。',
    questionType: 'summary',
  },
  {
    label: '生成风险与归因清单',
    prompt: '请基于本次实验结果，输出风险与可能归因清单。每项包含：风险描述、证据、优先级。',
    questionType: 'risk_attribution',
  },
  {
    label: '生成下一步行动计划（按优先级）',
    prompt: '请基于本次实验结果，输出下一步行动计划，按优先级排序，并给出每项行动的负责人建议与预期收益。',
    questionType: 'action_plan',
  },
  {
    label: '细分人群结论',
    prompt: '请基于本次实验结果，分析不同细分人群的表现差异，识别高转化人群特征和低转化人群问题。',
    questionType: 'segmented_analysis',
  },
  {
    label: '历史基线比对',
    prompt: '请将本次实验结果与历史类似实验进行对比分析，识别本次实验的改进点和相对于历史基线的变化趋势。',
    questionType: 'historical_comparison',
  },
];

export function createMessage(type, content) {
  return { id: Date.now() + Math.random(), type, content };
}
