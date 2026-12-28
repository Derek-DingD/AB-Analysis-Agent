import { useState } from 'react';

export function useSessionState() {
  const [sessionList, setSessionList] = useState([]);
  const [activeSessionId, setActiveSessionId] = useState('');
  const [loadingSessions, setLoadingSessions] = useState(false);
  const [loadingSessionDetail, setLoadingSessionDetail] = useState(false);

  return {
    sessionList,
    setSessionList,
    activeSessionId,
    setActiveSessionId,
    loadingSessions,
    setLoadingSessions,
    loadingSessionDetail,
    setLoadingSessionDetail,
  };
}
