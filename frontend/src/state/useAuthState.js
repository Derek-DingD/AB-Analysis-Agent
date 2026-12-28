import { useState } from 'react';

export const DEFAULT_API_STATUS = {
  ok: false,
  state: 'unconfigured',
  message: '正在读取模型配置。',
  missingRequirements: [],
  nextAction: 'configure_model',
  providerHint: null,
  details: {},
};

export function useAuthState() {
  const [validatingApi, setValidatingApi] = useState(false);
  const [apiStatus, setApiStatus] = useState(DEFAULT_API_STATUS);
  return { validatingApi, setValidatingApi, apiStatus, setApiStatus };
}
