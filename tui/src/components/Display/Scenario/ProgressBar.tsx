import { Box, Text } from 'ink';
import React from 'react';
import { useTheme } from '../../../theme/ThemeContext';
import type { ProgressEvent } from '../../../types/scenario';
import { Spinner } from '../../ui/Spinner';

interface ProgressBarProps {
  event: ProgressEvent;
}

export const ProgressBar: React.FC<ProgressBarProps> = React.memo(({ event }) => {
  const { theme } = useTheme();

  const steps = event.steps;
  const activeIdx = steps.findIndex((s) => s.status === 'active');
  const lastIdx = steps.length - 1;
  const current = steps[activeIdx >= 0 ? activeIdx : lastIdx];
  const doneCount = steps.filter((s) => s.status === 'done').length;
  const isActive = current?.status === 'active';

  let icon = '·';
  let iconColor = theme.colors.text.dim;
  if (isActive) {
    iconColor = theme.colors.text.ethereal;
  } else if (current?.status === 'error') {
    icon = '✗';
    iconColor = theme.colors.status.error;
  } else if (steps.length > 0 && doneCount === steps.length) {
    icon = '';
    iconColor = theme.colors.status.success;
  }

  return (
    <Box flexDirection="row" width="100%" marginBottom={1} paddingX={1} alignItems="center">
      <Box width={2} flexShrink={0}>
        {isActive ? <Spinner color={theme.colors.text.ethereal} /> : <Text color={iconColor}>{icon}</Text>}
      </Box>
      <Text color={theme.colors.text.bright} wrap="truncate-end">
        {current?.label ?? event.label}
      </Text>
      {steps.length > 1 && (
        <Text color={theme.colors.text.muted}>
          {' '}
          {doneCount}/{steps.length}
        </Text>
      )}
      {typeof event.percent === 'number' && event.percent > 0 && event.percent < 100 && (
        <Text color={theme.colors.text.muted}> · {Math.round(event.percent)}%</Text>
      )}
    </Box>
  );
});

ProgressBar.displayName = 'ProgressBar';
