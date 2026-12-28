import { useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { Bot, Send, User, RotateCcw, Copy, Check } from 'lucide-react';

export default function ChatPanel({
  activeSessionId,
  messages,
  busy,
  loadingSessionDetail,
  loadingLabel,
  messagesEndRef,
  chatInput,
  setChatInput,
  handleChatSubmit,
  canRetryQuestion,
  handleRetryQuestion,
  handleStartNewConversation,
  handleFileUpload,
  handlePdfUpload,
}) {
  const [copiedId, setCopiedId] = useState(null);
  const [isDragging, setIsDragging] = useState(false);
  const [draggedFileType, setDraggedgedFileType] = useState(''); // 'excel', 'pdf', 'unsupported'

  const handleDragOver = (e) => {
    e.preventDefault();
    e.stopPropagation();
    if (busy) return;

    setIsDragging(true);

    if (e.dataTransfer?.items) {
      const items = Array.from(e.dataTransfer.items);
      const hasPdf = items.some(item => item.kind === 'file' && item.type === 'application/pdf');
      const hasExcel = items.some(item => item.kind === 'file' && (
        item.type === 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' ||
        item.type === 'application/vnd.ms-excel' ||
        item.type === 'text/csv'
      ));

      if (hasPdf) {
        setDraggedgedFileType('pdf');
      } else if (hasExcel) {
        setDraggedgedFileType('excel');
      } else {
        setDraggedgedFileType('unsupported');
      }
    } else if (e.dataTransfer?.files) {
      const files = Array.from(e.dataTransfer.files);
      const hasPdf = files.some(file => file.name.toLowerCase().endsWith('.pdf'));
      const hasExcel = files.some(file => {
        const name = file.name.toLowerCase();
        return name.endsWith('.xlsx') || name.endsWith('.xls') || name.endsWith('.csv');
      });

      if (hasPdf) {
        setDraggedgedFileType('pdf');
      } else if (hasExcel) {
        setDraggedgedFileType('excel');
      } else {
        setDraggedgedFileType('unsupported');
      }
    }
  };

  const handleDragLeave = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
    setDraggedgedFileType('');
  };

  const handleDrop = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
    setDraggedgedFileType('');

    if (busy) return;

    const file = e.dataTransfer?.files?.[0];
    if (!file) return;

    const filename = file.name.toLowerCase();
    if (filename.endsWith('.xlsx') || filename.endsWith('.xls') || filename.endsWith('.csv')) {
      if (handleFileUpload) {
        const mockEvent = { target: { files: [file] } };
        handleFileUpload(mockEvent);
      }
    } else if (filename.endsWith('.pdf')) {
      if (handlePdfUpload) {
        const mockEvent = { target: { files: [file] } };
        handlePdfUpload(mockEvent);
      }
    } else {
      alert('⚠️ 仅支持拖拽 Excel 数据文件 (.xlsx, .xls, .csv) 或 PDF 实验背景文件 (.pdf)！');
    }
  };

  const handleCopyText = async (id, text) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(id);
      setTimeout(() => setCopiedId(null), 2000);
    } catch (err) {
      console.error('Failed to copy text:', err);
    }
  };

  // 格式化时间显示
  const formatTime = (timestamp) => {
    if (!timestamp) return '刚刚';
    try {
      const date = new Date(timestamp);
      return date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' });
    } catch {
      return '刚刚';
    }
  };

  return (
    <div
      className="chat-panel-container"
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
    >
      {/* 拖拽毛玻璃遮罩 */}
      {isDragging && (
        <div className={`drag-overlay ${draggedFileType}`}>
          <div className="drag-overlay-box">
            <div className="drag-icon">
              {draggedFileType === 'unsupported' ? '⚠️' : '📥'}
            </div>
            <h2>
              {draggedFileType === 'excel'
                ? '释放鼠标，立即上传数据并开始分析'
                : draggedFileType === 'pdf'
                ? '释放鼠标，立即解析并融合实验背景'
                : '仅支持拖拽 Excel 数据 (.xlsx, .xls, .csv) 或 PDF 实验背景 (.pdf)'}
            </h2>
            <p>支持格式: .xlsx, .xls, .csv, .pdf</p>
          </div>
        </div>
      )}

      {/* 聊天消息区域 */}
      <div className="chat-messages" id="chat-messages">
        {messages.map((msg) => (
          <div key={msg.id} className={`message ${msg.type}`}>
            {/* AI消息：左侧头像 */}
            {msg.type === 'ai' && (
              <>
                <div className="message-avatar">
                  <Bot size={18} />
                </div>
                <div className="message-content">
                  <div className="message-header">
                    <span className="message-sender">AB实验分析Agent - 准准</span>
                    <span className="message-time">{formatTime(msg.createdAt)}</span>
                  </div>
                  <div className="message-body">
                    <ReactMarkdown remarkPlugins={[remarkGfm]}>{msg.content}</ReactMarkdown>
                  </div>
                  <div className="message-actions">
                    <button
                      className={`message-copy-btn ${copiedId === msg.id ? 'copied' : ''}`}
                      onClick={() => handleCopyText(msg.id, msg.content)}
                    >
                      {copiedId === msg.id ? <Check size={14} /> : <Copy size={14} />}
                      <span>{copiedId === msg.id ? '已复制！' : '复制'}</span>
                    </button>
                  </div>
                </div>
              </>
            )}

            {/* 用户消息：右侧头像 */}
            {msg.type === 'user' && (
              <>
                <div className="message-content">
                  <div className="message-header">
                    <span className="message-sender">您</span>
                    <span className="message-time">{formatTime(msg.createdAt)}</span>
                  </div>
                  <div className="message-body">
                    <ReactMarkdown remarkPlugins={[remarkGfm]}>{msg.content}</ReactMarkdown>
                  </div>
                  <div className="message-actions">
                    <button
                      className={`message-copy-btn ${copiedId === msg.id ? 'copied' : ''}`}
                      onClick={() => handleCopyText(msg.id, msg.content)}
                    >
                      {copiedId === msg.id ? <Check size={14} /> : <Copy size={14} />}
                      <span>{copiedId === msg.id ? '已复制！' : '复制'}</span>
                    </button>
                  </div>
                </div>
                <div className="message-avatar">
                  <User size={18} />
                </div>
              </>
            )}
          </div>
        ))}

        {/* 加载状态 */}
        {(busy || loadingSessionDetail) && (
          <div className="message ai">
            <div className="message-avatar">
              <Bot size={18} />
            </div>
            <div className="message-content">
              <div className="message-header">
                <span className="message-sender">Carrier实验分析Agent - 准准</span>
                <span className="message-time">正在输入...</span>
              </div>
              <div className="message-body">
                <div className="loading-dots">
                  <div className="dot"></div>
                  <div className="dot"></div>
                  <div className="dot"></div>
                </div>
                <span style={{ marginLeft: '8px', fontSize: '13px', color: '#666' }}>
                  {loadingSessionDetail ? '正在加载会话...' : loadingLabel}
                </span>
              </div>
            </div>
          </div>
        )}
        <div ref={messagesEndRef} />
      </div>

      {/* 输入区域 */}
      <div className="chat-input-area">
        <div className="input-container">
          <input
            type="text"
            className="message-input"
            placeholder={activeSessionId
              ? '输入您的问题或指令...'
              : '请先完成一次分析，再进行追问'}
            value={chatInput}
            onChange={(e) => setChatInput(e.target.value)}
            disabled={busy || !activeSessionId}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                if (!busy && chatInput.trim()) {
                  handleChatSubmit(e);
                }
              }
            }}
            autoComplete="off"
          />
          <div className="input-actions">
            <button
              type="button"
              className="action-btn send-btn"
              onClick={handleChatSubmit}
              disabled={busy || !activeSessionId || !chatInput.trim()}
            >
              <Send size={16} />
              发送
            </button>
            {canRetryQuestion && (
              <button
                type="button"
                className="action-btn"
                onClick={handleRetryQuestion}
                disabled={busy}
              >
                <RotateCcw size={16} />
                重试上次追问
              </button>
            )}
            <button
              type="button"
              className="action-btn restart-btn"
              onClick={handleStartNewConversation}
              disabled={busy}
            >
              <RotateCcw size={16} />
              重新开始
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
