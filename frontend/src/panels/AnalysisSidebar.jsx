import { Upload, Database, ChartPie, Users, History, Printer, Mail, FlaskConical } from 'lucide-react';
import { TEMPLATE_PROMPTS } from '../constants/ui';

export default function AnalysisSidebar({
  // AnalysisPanel props
  selectedLocalFile,
  setSelectedLocalFile,
  localFiles,
  loadingLocalFiles,
  busy,
  handleAnalyzeLocal,
  fetchLocalFiles,
  fileInputRef,
  handleFileUpload,
  triggerFileInput,

  // PDF background description props
  pdfFileInputRef,
  selectedPdfFile,
  isUploadingPdf,
  triggerPdfFileInput,
  handlePdfUpload,
  clearPdfFile,

  // TemplatesPanel props
  activeSessionId,
  handleTemplateClick,
  openDesign,
  openBaselines,
  activeExperimentPlan,
  openPlanResultUpload,

  // SessionPanel props
  handleSaveReportAsPdf,
  handleShareViaEmail,
  canSaveReport,
}) {
  // 文件基础名显示
  const getDisplayFileName = (filePath) => {
    const basename = filePath.split('/').pop();
    return basename.replace(/^[0-9a-f]{32}_/, '');
  };

  // 找到对应的模板索引
  const getTemplateByLabel = (label) => {
    return TEMPLATE_PROMPTS.find(t => t.label === label);
  };

  return (
    <aside className="analysis-sidebar">
      {/* 数据管理模块 */}
      <div className="sidebar-module">
        <div className="module-header">
          <Database size={18} />
          <h2>数据管理</h2>
        </div>

        <div className="module-actions">
          {activeExperimentPlan && (
            <div className="workbench-link-state">
              <small>当前结果已关联方案</small>
              {activeExperimentPlan.title && <strong>{activeExperimentPlan.title} · v{activeExperimentPlan.version}</strong>}
            </div>
          )}
          {/* 上传数据按钮 */}
          <button
            className="module-btn"
            onClick={triggerFileInput}
            disabled={busy}
          >
            <Upload size={16} />
            <span>上传实验数据</span>
          </button>
          <button type="button" className="module-btn" onClick={openPlanResultUpload}
            disabled={busy || isUploadingPdf}>
            <Upload size={16} />
            <span>上传已确认实验结果</span>
          </button>

          {/* 上传 PDF 实验背景 */}
          <div style={{ display: 'flex', gap: '4px', width: '100%' }}>
            <button
              className="module-btn"
              onClick={triggerPdfFileInput}
              disabled={busy || isUploadingPdf}
              style={{ flex: 1 }}
              title="可选：上传 PDF 背景文件，大模型将自动参考其生成定制深度洞察"
            >
              <Upload size={16} />
              <span style={{ fontSize: '12px' }}>
                {isUploadingPdf ? '正在解析背景...' : selectedPdfFile ? `背景: ${selectedPdfFile.name.substring(0, 10)}...` : '上传实验背景 (PDF)'}
              </span>
            </button>
            {selectedPdfFile && (
              <button
                className="module-btn small"
                onClick={clearPdfFile}
                disabled={busy}
                style={{ width: '32px', minWidth: '32px', padding: 0 }}
                title="清除背景"
              >
                ✕
              </button>
            )}
          </div>

          {/* 保存为 PDF 按钮 */}
          <button
            className="module-btn"
            onClick={handleSaveReportAsPdf}
            disabled={busy || !canSaveReport}
          >
            <Printer size={16} />
            <span>导出 PDF</span>
          </button>

          {/* 发送邮件报告按钮 */}
          <button
            className="module-btn"
            onClick={handleShareViaEmail}
            disabled={busy || !canSaveReport}
          >
            <Mail size={16} />
            <span>发送邮件报告</span>
          </button>
        </div>

        {/* 隐藏的文件输入 */}
        <input
          type="file"
          ref={fileInputRef}
          onChange={handleFileUpload}
          accept=".xlsx,.xls,.csv"
          style={{ display: 'none' }}
        />
        <input
          type="file"
          ref={pdfFileInputRef}
          onChange={handlePdfUpload}
          accept=".pdf"
          style={{ display: 'none' }}
        />
      </div>

      {/* 洞察分析模块 */}
      <div className="sidebar-module">
        <div className="module-header">
          <ChartPie size={18} />
          <h2>洞察分析</h2>
        </div>

        <div className="module-actions">
          {/* 人群整体结论 */}
          <button
            className="module-btn"
            onClick={() => handleTemplateClick(getTemplateByLabel('人群整体结论'))}
            disabled={busy || !activeSessionId}
          >
            <Users size={16} />
            <span>人群整体结论</span>
          </button>

          {/* 细分人群结论 */}
          <button
            className="module-btn"
            onClick={() => handleTemplateClick(getTemplateByLabel('细分人群结论'))}
            disabled={busy || !activeSessionId}
          >
            <Users size={16} />
            <span>细分人群结论</span>
          </button>

          <button className="module-btn" onClick={openDesign} disabled={busy || !activeSessionId}>
            <FlaskConical size={16} />
            <span>设计下一轮</span>
          </button>
          <button
            className="module-btn"
            onClick={openBaselines}
            disabled={busy || !activeSessionId}
          >
            <History size={16} />
            <span>历史基线比对</span>
          </button>
        </div>
      </div>
    </aside>
  );
}
