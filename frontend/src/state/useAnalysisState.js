import { useState } from 'react';

export function useAnalysisState() {
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [currentReport, setCurrentReport] = useState('');
  const [currentReportTitle, setCurrentReportTitle] = useState('');
  const [localFiles, setLocalFiles] = useState([]);
  const [selectedLocalFile, setSelectedLocalFile] = useState('');
  const [loadingLocalFiles, setLoadingLocalFiles] = useState(false);

  return {
    isAnalyzing,
    setIsAnalyzing,
    currentReport,
    setCurrentReport,
    currentReportTitle,
    setCurrentReportTitle,
    localFiles,
    setLocalFiles,
    selectedLocalFile,
    setSelectedLocalFile,
    loadingLocalFiles,
    setLoadingLocalFiles,
  };
}
