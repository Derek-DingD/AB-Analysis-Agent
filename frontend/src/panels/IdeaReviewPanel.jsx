import { useEffect, useRef, useState } from 'react';
import { ArrowRight, FolderOpen, LoaderCircle, MessageSquare, Plus, Sparkles } from 'lucide-react';
import { apiClient, isRequestCanceled, normalizeApiError } from '../api/client.js';

function EvidenceCard({ item, onOpenResult }) {
  const metric = item.metric;
  const localResult = item.kind === 'local_result';
  const segment = localResult ? metric?.scope?.match(/^原表人群为([^。]+)/)?.[1] : null;
  return (
    <details className="workbench-case" open={Boolean(metric) || undefined}>
      <summary>{item.title}</summary>
      {item.reason && <p>{item.reason}</p>}
      {item.setup && <p>{item.setup}</p>}
      {metric && (
        <>
          <p><strong>{metric.name}{localResult && ` · ${segment || '分群结果'}`}</strong>　{metric.treatment} 组 {metric.treatment_rate} · {metric.control} 组 {metric.control_rate}</p>
          <p>{metric.treatment} 组减 {metric.control} 组　{metric.difference} · {metric.significance}
            {metric.p_value && ` · p = ${metric.p_value}`}</p>
          {onOpenResult && !localResult && (
            <button type="button" className="design-button design-button--quiet" onClick={() => onOpenResult(item.id)}>
              查看原分析 <ArrowRight size={15} aria-hidden="true" />
            </button>
          )}
        </>
      )}
    </details>
  );
}

const MODEL_STATUS = {
  provider_error: '模型服务暂未返回可用结果。',
  invalid_output: 'AI 研判未通过校验。',
};

function Assessment({ review, draftAction }) {
  const { assessment, model_status: status } = review;
  return (
    <>
      <section className="workbench-card">
        <div className="workbench-actions workbench-card-heading">
          <h3>业务研判</h3>
          <span className="workbench-tag">{status === 'model' ? 'AI 研判' : '本地预评估'}</span>
        </div>
        {MODEL_STATUS[status] && <p className="workbench-notice" role="status">{MODEL_STATUS[status]}</p>}
        <p><strong>业务假设</strong>　{assessment.hypothesis}</p>
        <ul className="idea-review-list">{assessment.risks.map((risk, index) => <li key={index}>{risk}</li>)}</ul>
        <p><strong>下一步</strong>　{assessment.next_step}</p>
        {draftAction}
      </section>
      <section className="workbench-card">
        <h3>前期数据怎么取</h3>
        <ol className="idea-review-list idea-data-list">
          {assessment.data_requests.map((item, index) => (
            <li key={index}>
              <strong>{item.name}</strong>
              <p>{item.definition}</p>
            </li>
          ))}
        </ol>
      </section>
    </>
  );
}

export default function IdeaReviewPanel({ sourceSessionId, disabled, onDraft, onOpenResult }) {
  const [ideas, setIdeas] = useState([]);
  const [turns, setTurns] = useState([]);
  const [idea, setIdea] = useState('');
  const [message, setMessage] = useState('');
  const [data, setData] = useState('');
  const [working, setWorking] = useState('');
  const [error, setError] = useState('');
  const pending = useRef(null);
  const review = turns.at(-1);
  const locked = disabled || Boolean(working);
  const showMembershipNote = /会员|订阅|视频平台|内容平台/.test(idea) &&
    !review?.evidence.some(item => item.same_membership);
  const membershipNote = review?.offer_name
    ? `已收录案例中暂无${review.common_touch ? `在${review.common_touch}场景下` : ''}测试「${review.offer_name}」的结果。`
    : '已收录案例中暂无可直接对比本提案的会员实验结果。';

  useEffect(() => {
    const controller = new AbortController();
    apiClient.getExperimentIdeas({ signal: controller.signal }).then(result => {
      setIdeas(previous => [...previous, ...result.data.ideas.filter(item => !previous.some(old => old.idea_id === item.idea_id))]);
    }).catch(err => {
      if (!isRequestCanceled(err)) setError(normalizeApiError(err, '无法读取已保存的讨论。'));
    });
    return () => {
      controller.abort();
      pending.current?.abort();
    };
  }, []);

  function newIdea() {
    setTurns([]);
    setIdea('');
    setMessage('');
    setData('');
    setError('');
  }

  async function loadIdea(id) {
    const controller = new AbortController();
    pending.current = controller;
    setWorking('load');
    setError('');
    try {
      const result = await apiClient.getIdeaDiscussion(id, { signal: controller.signal });
      const history = result.data.reviews;
      const last = history.at(-1);
      setTurns(history);
      setIdea(last.idea);
      setMessage('');
      setData('');
    } catch (err) {
      if (!isRequestCanceled(err)) setError(normalizeApiError(err, '无法打开该讨论。'));
    } finally {
      if (!controller.signal.aborted) setWorking('');
    }
  }

  async function submit(event) {
    event.preventDefault();
    if (!idea.trim() || locked) return;
    const controller = new AbortController();
    pending.current = controller;
    setWorking('review');
    setError('');
    try {
      const result = await apiClient.reviewIdea({
        ...(review ? { idea_id: review.idea_id } : { idea, source_session_id: sourceSessionId || null }),
        message, data, use_model: true,
      }, { signal: controller.signal });
      const next = result.data;
      setTurns(previous => [...previous, next]);
      setIdeas(previous => [next, ...previous.filter(item => item.idea_id !== next.idea_id)]);
      setIdea(next.idea);
      setMessage('');
      setData('');
    } catch (err) {
      if (!isRequestCanceled(err)) setError(normalizeApiError(err, '讨论未保存，请重试。'));
    } finally {
      if (!controller.signal.aborted) setWorking('');
    }
  }

  return (
    <div className="workbench-grid idea-review-grid">
      <div className="workbench-stack">
        <form className="workbench-hero design-idea-form" onSubmit={submit} aria-busy={working === 'review'}>
          <div className="workbench-actions workbench-card-heading">
            <h3><MessageSquare size={18} aria-hidden="true" /> 讨论销售提案</h3>
            {review && <span className="workbench-tag">{review.variable === '优惠' ? '优惠 / 服务权益' : review.variable || '待明确实验变量'}</span>}
          </div>
          <label className="workbench-field design-prompt">
            <span>想验证的业务想法</span>
            <textarea value={idea} onChange={event => setIdea(event.target.value)} readOnly={locked || Boolean(review)}
              maxLength={600} rows={2} required placeholder="例如，购机时赠送内容平台会员，能否提升销量？" />
          </label>
          {review && (
            <>
              {(review.offer_name || review.common_touch) && (
                <p className="workbench-muted idea-feedback">
                  {review.common_touch && `两组共用触达方式　${review.common_touch}`}
                  {review.common_touch && review.offer_name && ' · '}
                  {review.offer_name && `待验证权益　${review.offer_name}`}
                </p>
              )}
              <div className="workbench-field-pair">
                <label className="workbench-field">
                  <span>继续讨论</span>
                  <textarea value={message} onChange={event => setMessage(event.target.value)} disabled={locked}
                    maxLength={900} rows={2} placeholder="例如，只调整优惠。怎么领取才能降低用户的操作成本？" />
                </label>
                <label className="workbench-field">
                  <span>补充前期汇总数据</span>
                  <textarea value={data} onChange={event => setData(event.target.value)} disabled={locked}
                    maxLength={2200} rows={2} placeholder="填写数据摘要、时间范围和统计口径。" />
                </label>
              </div>
            </>
          )}
          {error && <p className="workbench-error idea-feedback" role="alert">{error}</p>}
          <div className="design-actions design-idea-footer">
            <button type="submit" className="design-button design-button--primary" disabled={locked || !idea.trim()}>
              {working === 'review'
                ? <LoaderCircle className="design-spinner" size={17} aria-hidden="true" />
                : <Sparkles size={17} aria-hidden="true" />}
              {working === 'review' ? '正在 AI 研判…' : review ? '继续 AI 研判' : '用 AI 研判'}
            </button>
          </div>
        </form>
        {review && (
          <>
            <Assessment review={review} draftAction={
              <div className="design-actions design-result-footer">
                {!review.variable && <p>先明确本轮只改哪一类内容：优惠、触达方式、界面与体验、库存、活动方案、销售培训或销售激励。</p>}
                <button type="button" className="design-button design-button--next"
                  disabled={locked || !review.variable || Boolean(message.trim() || data.trim())}
                  onClick={() => onDraft(review)}>
                  生成 A/B 草案 <ArrowRight size={17} aria-hidden="true" />
                </button>
              </div>
            } />
            {review.data && (
              <section className="workbench-card">
                <h3>你补充的数据</h3>
                <p className="idea-preserve-text">{review.data}</p>
              </section>
            )}
          </>
        )}
      </div>
      <aside className="workbench-stack" aria-label="提案证据与讨论">
        <section className="workbench-card">
          <div className="design-saved-heading">
            <h3>已保存的提案</h3>
            <button type="button" className="design-button design-button--quiet" disabled={locked} onClick={newIdea}>
              <Plus size={16} aria-hidden="true" /> 新讨论
            </button>
          </div>
          {ideas.length > 0 && (
            <div className="design-picker design-idea-picker">
              <FolderOpen size={16} aria-hidden="true" />
              <select aria-label="打开提案" value={review?.idea_id || ''} disabled={locked}
                onChange={event => loadIdea(event.target.value)}>
                <option value="" disabled>打开提案</option>
                {ideas.map(item => <option key={item.idea_id} value={item.idea_id}>{item.idea}</option>)}
              </select>
            </div>
          )}
        </section>
        {review && (
          <section className="workbench-card">
            <h3>可参考的实验</h3>
            {showMembershipNote && <p>{membershipNote}</p>}
            {!showMembershipNote && review.evidence.length === 0 && <p>暂无相关实验。</p>}
            {review.evidence.map(item => <EvidenceCard key={item.id} item={item} onOpenResult={onOpenResult} />)}
          </section>
        )}
        {turns.some(turn => turn.message || turn.model_status === 'model') && (
          <section className="workbench-card">
            <h3>讨论记录</h3>
            {turns.filter(turn => turn.message || turn.model_status === 'model').map(turn => (
              <details key={turn.review_id} className="workbench-case">
                <summary>{turn.message || 'AI 研判'}</summary>
                <p>{turn.assessment.hypothesis}</p>
                <p>{turn.assessment.next_step}</p>
              </details>
            ))}
          </section>
        )}
      </aside>
    </div>
  );
}
