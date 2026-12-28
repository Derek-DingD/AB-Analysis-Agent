import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import AuthStatusIndicator from '../src/panels/AuthStatusIndicator';

afterEach(cleanup);

describe('model connection status', () => {
  it('explains which server-side configuration is missing', () => {
    render(<AuthStatusIndicator apiStatus={{ state: 'unconfigured', missingRequirements: ['AB_AGENT_API_KEY'] }} />);
    fireEvent.click(screen.getByRole('button', { name: '待配置' }));
    expect(screen.getByText(/AB_AGENT_API_KEY/)).toBeInTheDocument();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
  });

  it('requests verification of the server configuration', () => {
    const validateApi = vi.fn();
    render(<AuthStatusIndicator apiStatus={{ state: 'ready_to_validate' }} validateApi={validateApi} />);
    fireEvent.click(screen.getByRole('button', { name: '待验证' }));
    fireEvent.click(screen.getByRole('button', { name: '验证 API' }));
    expect(validateApi).toHaveBeenCalledOnce();
  });
});
