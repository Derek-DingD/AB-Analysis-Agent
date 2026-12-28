import { useState } from 'react';
import { AlertCircle, CheckCircle, Circle, RefreshCw } from 'lucide-react';

const statuses = {
  ok: { Icon: CheckCircle, label: 'API 就绪' },
  error: { Icon: AlertCircle, label: '连接失败' },
  checking: { Icon: RefreshCw, label: '正在验证' },
  ready_to_validate: { Icon: Circle, label: '待验证' },
  unconfigured: { Icon: AlertCircle, label: '待配置' },
};

export default function AuthStatusIndicator({ apiStatus, apiGuidance, busy, validatingApi, validateApi }) {
  const [expanded, setExpanded] = useState(false);
  const status = apiStatus?.state || 'unconfigured';
  const { Icon, label } = statuses[status] || statuses.unconfigured;
  const missing = apiStatus?.missingRequirements || [];

  return (
    <div className="auth-status-container">
      <button
        type="button"
        className={`auth-status-btn ${status}`}
        onClick={() => setExpanded(!expanded)}
        aria-expanded={expanded}
        title="模型连接状态"
      >
        <Icon size={16} />
        <span>{label}</span>
      </button>

      {expanded && (
        <div className="auth-expanded-panel">
          <p role="status">{apiGuidance || apiStatus?.message}</p>
          {apiStatus?.details?.model && <p>模型：{apiStatus.details.model}</p>}
          {missing.length > 0 && <p>请检查 {missing.join('、')}</p>}
          <button
            type="button"
            className="action-btn"
            onClick={() => validateApi()}
            disabled={busy || validatingApi}
          >
            {validatingApi ? '验证中…' : '验证 API'}
          </button>
        </div>
      )}
    </div>
  );
}
