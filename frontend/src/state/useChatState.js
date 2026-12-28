import { useState } from 'react';

import { createMessage, DEFAULT_GREETING } from '../constants/ui';

export function useChatState() {
  const [messages, setMessages] = useState([createMessage('ai', DEFAULT_GREETING)]);
  const [chatInput, setChatInput] = useState('');
  const [isChatting, setIsChatting] = useState(false);
  const [systemNotices, setSystemNotices] = useState([]);

  const [qaMode, setQaMode] = useState(false);
  const [qaStep, setQaStep] = useState(0);
  const [qaAnswers, setQaAnswers] = useState({});

  const appendMessage = (type, content) => {
    setMessages((prev) => [...prev, createMessage(type, content)]);
  };

  const pushSystemNotice = (level, content) => {
    setSystemNotices((prev) => [
      ...prev,
      {
        id: Date.now() + Math.random(),
        level,
        content: String(content || ''),
      },
    ]);
  };

  const resetMessagesToDefault = () => {
    setMessages([createMessage('ai', DEFAULT_GREETING)]);
  };

  return {
    messages,
    setMessages,
    chatInput,
    setChatInput,
    isChatting,
    setIsChatting,
    systemNotices,
    pushSystemNotice,
    appendMessage,
    resetMessagesToDefault,
    qaMode,
    setQaMode,
    qaStep,
    setQaStep,
    qaAnswers,
    setQaAnswers,
  };
}
