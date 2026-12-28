import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ArrowRight, Check, FlaskConical, FolderOpen, History, LockKeyhole,
  MessageSquare, Pencil, Plus, RotateCcw, Sparkles, X,
} from 'lucide-react';

import { apiClient, isRequestCanceled, normalizeApiError } from '../api/client';
import IdeaReviewPanel from './IdeaReviewPanel';

const VARIABLES = ['优惠', '触达方式', '界面与体验', '库存', '活动方案', '销售培训', '销售激励'];

const PLAN_FIELDS = [
  'title', 'idea', 'variable', 'control_group', 'a_level', 'b_level', 'fixed_value',
  'primary_metric', 'denominator', 'population', 'window_days',
];

function planFields(plan) {
  return Object.fromEntries(PLAN_FIELDS.map(field => [field, field === 'window_days'
    ? Number(plan[field]) : plan[field]]));
}

function ReferenceCases({ cases = [] }) {
  if (cases.length === 0) return null;
  return (
    <section className="workbench-card">
      <h3>可参考的历史实验</h3>
      {cases.map(item => (
        <details className="workbench-case" key={item.id}>
          <summary>{item.title}</summary>
          <p>{item.reason}</p>
        </details>
      ))}
    </section>
  );
}

function GroupRates({ values }) {
  if (!values) return <p className="workbench-muted">当前会话没有可读取的该指标统计。</p>;
  return (
    <dl className="workbench-rates">
      <div><dt>{values.control} 组 · 对照</dt><dd>{values.control_rate}</dd></div>
      <div><dt>{values.treatment} 组 · 实验</dt><dd>{values.treatment_rate}</dd></div>
      <div><dt>本场实验组间差值</dt><dd>{values.difference} · {values.significance}</dd></div>
    </dl>
  );
}

function DesignField({ label, name, plan, readOnly, onEdit, area = false, maxLength, required = true }) {
  const props = {
    id: 'workbench-' + name, name, value: plan[name] ?? '', required, maxLength, readOnly,
    onChange: event => onEdit(name, event.target.value),
  };
  return (
    <label className="workbench-field" htmlFor={props.id}>
      <span>{label}</span>
      {area ? <textarea {...props} rows={2} /> : <input {...props} />}
    </label>
  );
}

export function ExperimentDesignPanel({ sourceSessionId, busy, visible, onOpenResult }) {
  const [sourceId, setSourceId] = useState(sourceSessionId || null);
  const [mode, setMode] = useState('discussion');
  const [reviewId, setReviewId] = useState(null);
  const [plan, setPlan] = useState(null);
  const [evidence, setEvidence] = useState(null);
  const [plans, setPlans] = useState([]);
  const [confirmed, setConfirmed] = useState(null);
  const [parentId, setParentId] = useState(null);
  const [operation, setOperation] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [listError, setListError] = useState('');
  const heading = useRef(null);
  const confirmationRequest = useRef(null);
  const requestRef = useRef(null);

  const loadPlans = useCallback(async () => {
    try {
      const result = await apiClient.getExperimentPlans();
      setPlans(result.data.plans || []);
      setListError('');
    } catch (err) {
      setListError(normalizeApiError(err, '无法读取已确认方案。'));
    }
  }, []);

  async function loadDraft({
    source = sourceId, variable = '优惠', base, model = false, evidenceOnly = false, review,
  } = {}) {
    requestRef.current?.abort();
    const controller = new AbortController();
    requestRef.current = controller;
    setOperation(model ? 'model' : 'draft');
    setError('');
    setNotice('');
    try {
      const response = await apiClient.draftExperimentPlan({
        source_session_id: source,
        variable,
        ...(review ? { idea_review_id: review.review_id } : {}),
        ...(base?.control_group ? { control_group: base.control_group } : {}),
        idea: !model && !evidenceOnly && base?.idea !== evidence?.plan?.idea ? (base?.idea || '') : '',
        ...(model ? { current_plan: planFields(base), use_model: true } : {}),
      }, { signal: controller.signal });
      if (controller.signal.aborted) return;
      setEvidence(response.data);
      if (review) {
        setReviewId(review.review_id);
        setSourceId(review.source_session_id);
        setParentId(null);
        setConfirmed(null);
        confirmationRequest.current = null;
        setMode('draft');
      }
      if (!evidenceOnly) {
        const draft = response.data.plan;
        setPlan(!model && base ? {
          ...draft, title: base.title, primary_metric: base.primary_metric, denominator: base.denominator,
          population: base.population, window_days: base.window_days,
        } : draft);
      }
      if (model || (!evidenceOnly && response.data.model_status !== 'local')) {
        setNotice(response.data.model_status === 'model'
          ? '已载入 AI 建议。请核对 A/B 组设置后确认。'
          : response.data.model_status);
      }
    } catch (err) {
      if (!controller.signal.aborted && !isRequestCanceled(err)) {
        setError(normalizeApiError(err, model ? 'AI 建议暂不可用，原草案仍可编辑。' : '无法载入实验依据。'));
      }
    } finally {
      if (!controller.signal.aborted) setOperation('');
    }
  }

  useEffect(() => {
    return () => requestRef.current?.abort();
  }, []);

  useEffect(() => {
    if (visible) void loadPlans();
  }, [visible, loadPlans]);

  useEffect(() => {
    heading.current?.closest('.workbench-view')?.scrollTo(0, 0);
  }, [mode]);

  function edit(name, value) {
    confirmationRequest.current = null;
    setPlan(previous => ({ ...previous, [name]: value }));
    setError('');
  }

  function showPlan(id) {
    const selected = plans.find(item => item.plan_id === id);
    if (!selected) return;
    setMode('draft');
    setConfirmed(selected);
    setReviewId(selected.idea_review_id || null);
    setParentId(null);
    setPlan(planFields(selected));
    setSourceId(selected.source_session_id);
    confirmationRequest.current = null;
    void loadDraft({ source: selected.source_session_id, variable: selected.variable, evidenceOnly: true });
  }

  function revise() {
    setParentId(confirmed.plan_id);
    setConfirmed(null);
    setNotice('正在编辑新版本。已确认的历史版本会继续保留。');
  }

  function newPlan() {
    setMode('draft');
    setReviewId(null);
    setPlan(null);
    setEvidence(null);
    setParentId(null);
    setConfirmed(null);
    confirmationRequest.current = null;
    setSourceId(sourceSessionId || null);
    void loadDraft({ source: sourceSessionId || null });
  }

  async function confirm(event) {
    event.preventDefault();
    if (confirmed || operation || busy) return;
    setError('');
    setNotice('');
    setOperation('confirm');
    confirmationRequest.current ||= window.crypto?.randomUUID?.() || String(Date.now());
    try {
      const result = await apiClient.confirmExperimentPlan({
        ...planFields(plan), source_session_id: sourceId, parent_plan_id: parentId,
        request_id: confirmationRequest.current, idea_review_id: reviewId,
      });
      setConfirmed(result.data);
      setPlan(planFields(result.data));
      setNotice(`方案 v${result.data.version} 已确认。结果回收后，在「结果分析」上传。`);
      await loadPlans();
    } catch (err) {
      setError(normalizeApiError(err, '方案确认失败，请重试。'));
    } finally {
      setOperation('');
    }
  }

  const saved = confirmed && (plans.find(item => item.plan_id === confirmed.plan_id) || confirmed);
  const source = evidence?.source;
  const sourceMetric = source?.metrics.find(item => item.metric.replace(/\s/g, '') === plan?.primary_metric.replace(/\s/g, ''));
  const locked = Boolean(confirmed || operation || busy);
  const aIsControl = plan?.control_group === 'A';
  const aRole = aIsControl ? '对照组' : '实验组';
  const bRole = aIsControl ? '实验组' : '对照组';
  const fixedLabel = plan?.variable === '优惠' ? '触达方式'
    : plan?.variable === '触达方式' ? '优惠 / 服务权益' : '其他实验条件';
  const variableLabel = plan?.variable === '优惠' ? '优惠 / 服务权益' : plan?.variable;

  return (
    <section className="workbench-shell experiment-design" aria-labelledby="experiment-design-title">
      <div className="workbench-heading">
        <h2 ref={heading} id="experiment-design-title">实验设计</h2>
        <div className="design-toolbar">
          {plans.length > 0 && (
            <div className="design-picker">
              <FolderOpen size={16} aria-hidden="true" />
              <select aria-label="已确认方案" value={confirmed?.plan_id || ''} disabled={Boolean(operation)}
                onChange={event => showPlan(event.target.value)}>
                <option value="" disabled>已确认方案</option>
                {plans.map(item => <option key={item.plan_id} value={item.plan_id}>{item.title} · v{item.version}</option>)}
              </select>
            </div>
          )}
          <button type="button" className="design-button" disabled={Boolean(operation) || busy} onClick={newPlan}>
            <Plus size={17} aria-hidden="true" /> 新建草案
          </button>
        </div>
      </div>

      <div className="design-switch design-modes" role="group" aria-label="实验设计方式">
        <button type="button" className="design-button" aria-pressed={mode === 'discussion'} disabled={Boolean(operation)}
          onClick={() => { setMode('discussion'); setError(''); }}>
          <MessageSquare size={16} aria-hidden="true" /> 讨论提案
        </button>
        <button type="button" className="design-button" aria-pressed={mode === 'draft'} disabled={Boolean(operation) || busy}
          onClick={() => {
            if (plan) setMode('draft');
            else newPlan();
          }}>
          <FlaskConical size={16} aria-hidden="true" /> A/B 草案
        </button>
      </div>

      {error && <p className="workbench-error" role="alert">{error}</p>}
      {listError && <p className="workbench-error" role="alert">{listError}</p>}
      <div hidden={mode !== 'discussion'} className="workbench-discussion">
        <IdeaReviewPanel sourceSessionId={sourceSessionId} disabled={Boolean(operation) || busy}
          onOpenResult={onOpenResult} onDraft={review => loadDraft({ review, source: review.source_session_id })} />
      </div>

      {mode === 'draft' && notice && <p className="workbench-notice" role="status">{notice}</p>}
      {mode === 'draft' && !plan && !error && <p role="status">正在准备方案…</p>}
      {mode === 'draft' && !plan && error && (
        <button type="button" className="design-button" onClick={() => loadDraft()}>
          <RotateCcw size={16} aria-hidden="true" /> 重试加载
        </button>
      )}

      {mode === 'draft' && plan && (
        <div className="workbench-grid">
          <form className="workbench-stack" onSubmit={confirm}>
            <section className="workbench-hero">
              <div className="workbench-actions workbench-card-heading">
                <h3><FlaskConical size={19} /> A/B 实验方案</h3>
                <span className="workbench-tag">{confirmed
                  ? `v${confirmed.version} · ${saved?.latest_session_id ? '已有分析结果' : '待回收结果'}`
                  : '方案草案'}</span>
              </div>
              <DesignField label="实验名称" name="title" plan={plan} readOnly={locked} onEdit={edit} maxLength={120} />
              <DesignField label="想验证的业务问题" name="idea" plan={plan} readOnly={locked} onEdit={edit} maxLength={600} area />
            </section>

            <section className="workbench-card">
              <h3>A/B 分组设置</h3>
              <div className="design-switch design-axis" role="group" aria-label="唯一变量">
                {VARIABLES.map(variable => (
                  <button type="button" key={variable} className="design-button"
                    aria-pressed={variable === plan.variable} disabled={locked || Boolean(reviewId)}
                    onClick={() => {
                      if (variable === plan.variable) return;
                      confirmationRequest.current = null;
                      void loadDraft({ variable, base: plan });
                    }}>{variable === '优惠' ? '优惠 / 服务权益' : variable}</button>
                ))}
              </div>
              {reviewId && !confirmed && <p>回到「讨论提案」可修改实验变量。</p>}
              <div className="workbench-field-pair">
                <div className={aIsControl ? 'workbench-arm' : 'workbench-arm treatment'}><h4>A 组 · {aRole}</h4>
                  <DesignField label={`A 组${variableLabel}`} name="a_level" plan={plan} readOnly={locked} onEdit={edit} maxLength={250} area />
                </div>
                <div className={aIsControl ? 'workbench-arm treatment' : 'workbench-arm'}><h4>B 组 · {bRole}</h4>
                  <DesignField label={`B 组${variableLabel}`} name="b_level" plan={plan} readOnly={locked} onEdit={edit} maxLength={250} area />
                </div>
              </div>
              <DesignField label={<><LockKeyhole size={13} /> 两组共用的{fixedLabel}</>} name="fixed_value"
                plan={plan} readOnly={locked} onEdit={edit} maxLength={250} />
            </section>

            <section className="workbench-card">
              <h3>主指标和观测窗</h3>
              <div className="workbench-field-pair">
                <DesignField label="主指标（与结果表列名或统计指标一致）" name="primary_metric"
                  plan={plan} readOnly={locked} onEdit={edit} maxLength={120} />
                <DesignField label="分母口径" name="denominator" plan={plan} readOnly={locked} onEdit={edit} maxLength={100} />
                <label className="workbench-field">
                  <span>观测窗（分组后天数）</span>
                  <input type="number" min="1" max="365" value={plan.window_days} required
                    readOnly={locked} onChange={event => edit('window_days', event.target.value)} />
                </label>
                <DesignField label="目标人群（用于基线匹配）" name="population" plan={plan}
                  readOnly={locked} onEdit={edit} maxLength={160} required={false} />
              </div>
            </section>
            <div className="design-actions design-draft-footer">
              {confirmed ? (
                <>
                  {saved?.latest_session_id && (
                    <button type="button" className="design-button" disabled={busy}
                      onClick={() => onOpenResult(saved.latest_session_id, confirmed)}>
                      <FolderOpen size={17} aria-hidden="true" /> 打开已归档结果
                    </button>
                  )}
                  <button type="button" className="design-button" disabled={Boolean(operation) || busy} onClick={revise}>
                    <Pencil size={16} aria-hidden="true" /> 编辑为新版本
                  </button>
                </>
              ) : (
                <>
                  <button type="button" className="design-button" disabled={locked}
                    onClick={() => loadDraft({ variable: plan.variable, base: plan, model: true })}>
                    <Sparkles size={16} aria-hidden="true" /> {operation === 'model' ? '正在生成建议…' : '用 AI 优化分组'}
                  </button>
                  <button type="submit" className="design-button design-button--primary" disabled={locked}>
                    <Check size={17} aria-hidden="true" /> {operation === 'confirm' ? '正在确认…' : '确认方案'}
                  </button>
                </>
              )}
            </div>
          </form>

          <aside className="workbench-stack" aria-label="设计证据">
            {(source?.setup || sourceMetric) && <section className="workbench-card">
              <h3>设计依据</h3>
              {source?.setup && <p>{source.setup}</p>}
              {sourceMetric && <GroupRates values={sourceMetric} />}
            </section>}
            <ReferenceCases cases={evidence?.references} />
          </aside>
        </div>
      )}
    </section>
  );
}

export function PlanResultUploadDialog({ busy, onClose, onUpload }) {
  const dialog = useRef(null);
  const fileInput = useRef(null);
  const [plans, setPlans] = useState(null);
  const [planId, setPlanId] = useState('');
  const [file, setFile] = useState(null);
  const [error, setError] = useState('');
  const [reload, setReload] = useState(0);

  useEffect(() => {
    const element = dialog.current;
    const controller = new AbortController();
    if (!element.open) element.showModal();
    apiClient.getExperimentPlans({ signal: controller.signal })
      .then(response => {
        if (!controller.signal.aborted) setPlans(response.data.plans || []);
      })
      .catch(err => {
        if (!controller.signal.aborted && !isRequestCanceled(err)) {
          setError(normalizeApiError(err, '无法读取已确认方案。'));
        }
      });
    return () => controller.abort();
  }, [reload]);

  const selected = plans?.find(plan => plan.plan_id === planId);
  const control = selected?.control_group;
  const treatment = control === 'A' ? 'B' : 'A';

  function submit(event) {
    event.preventDefault();
    if (!selected || !file || busy) return;
    onUpload(file, selected);
  }

  return (
    <dialog className="workbench-drawer" ref={dialog} onClose={onClose} aria-labelledby="plan-result-title">
      <div className="workbench-drawer-heading">
        <h2 id="plan-result-title">上传已确认实验结果</h2>
        <button type="button" className="action-btn" aria-label="关闭结果上传" onClick={() => dialog.current.close()}>
          <X size={16} />
        </button>
      </div>
      {error ? (
        <>
          <p className="workbench-error" role="alert">{error}</p>
          <button className="action-btn" type="button" onClick={() => { setError(''); setReload(value => value + 1); }}>重试</button>
        </>
      ) : plans === null ? <p role="status">正在加载已确认方案…</p> : plans.length === 0 ? (
        <p className="workbench-notice">还没有已确认方案。可从实验设计确认方案，或使用「上传实验数据」独立分析。</p>
      ) : (
        <form className="workbench-stack" onSubmit={submit}>
          <label className="workbench-select">
            <span>方案版本</span>
            <select required value={planId} onChange={event => {
              setPlanId(event.target.value);
              setFile(null);
              if (fileInput.current) fileInput.current.value = '';
            }}>
              <option value="">请选择方案版本</option>
              {plans.map(plan => (
                <option key={plan.plan_id} value={plan.plan_id}>
                  {plan.title} · v{plan.version} · {plan.latest_session_id ? '已有分析结果' : '待回收结果'}
                </option>
              ))}
            </select>
          </label>
          {selected && (
            <section className="workbench-card">
              <h3>{selected.title} · v{selected.version}</h3>
              <p>{selected.idea}</p>
              <p>主指标　{selected.primary_metric}
                {control && ` · ${treatment} 组实验 · ${control} 组对照`}</p>
            </section>
          )}
          <label className="workbench-field">
            <span>结果文件（Excel 或 CSV）</span>
            <input type="file" ref={fileInput} required disabled={!selected || busy} accept=".xlsx,.xls,.csv"
              onChange={event => setFile(event.target.files?.[0] || null)} />
          </label>
          <div className="workbench-actions">
            <button type="submit" className="action-btn workbench-primary" disabled={!selected || !file || busy}>
              上传并分析 <ArrowRight size={16} />
            </button>
          </div>
        </form>
      )}
    </dialog>
  );
}

export function BaselineDrawer({ sessionId, onClose, onOpenResult }) {
  const dialog = useRef(null);
  const [data, setData] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    const element = dialog.current;
    const controller = new AbortController();
    if (!element.open) element.showModal();
    apiClient.getBaselines(sessionId, { signal: controller.signal })
      .then(response => setData(response.data))
      .catch(err => {
        if (!controller.signal.aborted && !isRequestCanceled(err)) {
          setError(normalizeApiError(err, '无法加载历史基线。'));
        }
      });
    return () => controller.abort();
  }, [sessionId]);

  function record(item, key) {
    return (
      <section className="workbench-card" key={key}>
        <h3>{item.title}</h3>
        <GroupRates values={item.values} />
        <button type="button" className="action-btn" onClick={() => onOpenResult(item.session_id)}>打开原分析 <ArrowRight size={14} /></button>
      </section>
    );
  }

  return (
    <dialog className="workbench-drawer" ref={dialog} onClose={onClose} aria-labelledby="baseline-title">
      <div className="workbench-drawer-heading">
        <h2 id="baseline-title"><History size={20} /> 历史基线比对</h2>
        <button type="button" className="action-btn" aria-label="关闭历史基线" onClick={() => dialog.current.close()}><X size={16} /></button>
      </div>
      <div className="workbench-stack">
        {error && <p className="workbench-error" role="alert">{error}</p>}
        {!error && !data && <p role="status">正在查找历史结果…</p>}
        {data && <>
          <section className="workbench-card">
            <h3>当前实验{data.metric && ` · ${data.metric}`}</h3>
            <GroupRates values={data.current} />
          </section>
          {data.matched.length > 0 ? <section className="workbench-stack">
            <h3>口径一致的历史实验</h3>
            {data.matched.map(item => record(item, item.session_id))}
          </section> : <p className="workbench-notice">暂无口径一致的历史实验。</p>}
          {(data.source_reference || data.reference.length > 0) && <section className="workbench-stack">
            <h3>仅供设计参考</h3>
            {data.source_reference && record(data.source_reference, 'source')}
            {data.reference.map(item => record(item, item.session_id))}
          </section>}
          <ReferenceCases cases={data.cases} />
        </>}
      </div>
    </dialog>
  );
}
