import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { ApprovalDialog } from '../src/features/workflow/ApprovalDialog';
import { createMockApprovalRequest } from '../src/mocks/fixtures';

describe('ApprovalDialog', () => {
  it('shows risk explanation before approval and supports explicit approve and reject', async () => {
    const user = userEvent.setup();
    const onApprove = vi.fn();
    const onReject = vi.fn();
    const onDismiss = vi.fn();
    const approval = createMockApprovalRequest(true);

    render(
      <ApprovalDialog
        approval={approval}
        isOpen={true}
        isSubmitting={false}
        onApprove={onApprove}
        onReject={onReject}
        onDismiss={onDismiss}
      />,
    );

    expect(screen.getByRole('alertdialog')).toBeInTheDocument();
    expect(screen.getByTestId('approval-risk-badge')).toHaveTextContent('Risk: HIGH');
    expect(screen.getByTestId('approval-risk-explanation')).toHaveTextContent(
      'Sends notifications to 42 enrolled peers',
    );

    await user.click(screen.getByTestId('btn-reject-approval'));
    expect(onReject).toHaveBeenCalledTimes(1);
    expect(onApprove).not.toHaveBeenCalled();

    await user.click(screen.getByTestId('btn-approve-approval'));
    expect(onApprove).toHaveBeenCalledTimes(1);
  });

  it('calls onDismiss without approving when Escape is pressed and traps Tab focus', async () => {
    const user = userEvent.setup();
    const onApprove = vi.fn();
    const onDismiss = vi.fn();
    const approval = createMockApprovalRequest(false);

    render(
      <ApprovalDialog
        approval={approval}
        isOpen={true}
        isSubmitting={false}
        onApprove={onApprove}
        onReject={vi.fn()}
        onDismiss={onDismiss}
      />,
    );

    const deferBtn = screen.getByTestId('btn-defer-approval');
    const approveBtn = screen.getByTestId('btn-approve-approval');

    approveBtn.focus();
    expect(document.activeElement).toBe(approveBtn);

    // Tabbing from last button wraps to first focusable inside dialog.
    await user.tab();
    expect(document.activeElement).toBe(deferBtn);

    // Shift+Tab from first wraps back to last button.
    await user.tab({ shift: true });
    expect(document.activeElement).toBe(approveBtn);

    await user.keyboard('{Escape}');
    expect(onDismiss).toHaveBeenCalledTimes(1);
    expect(onApprove).not.toHaveBeenCalled();
  });
});
