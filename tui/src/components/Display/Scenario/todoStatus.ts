import { Text } from 'ink';
import React from 'react';
import type { Theme } from '../../../theme/types';
import type { TodoStatus } from '../../../types/scenario';

export const TODO_SN_WIDTH = 4;

export const TODO_STATUS_WIDTH = 4;

export function todoStatusColor(status: TodoStatus, colors: Theme['colors']): string {
  switch (status) {
    case 'done':
      return colors.status.success;
    case 'in_progress':
      return colors.status.info;
    case 'blocked':
    case 'cancelled':
      return colors.status.error;
    default:
      return colors.text.dim;
  }
}

export interface TodoStatusGlyphProps {
  status: TodoStatus;
  colors: Theme['colors'];
  bracketColor?: string;
  spinner?: React.ReactNode;
}

export const TodoStatusGlyph: React.FC<TodoStatusGlyphProps> = ({ status, colors, bracketColor, spinner }) => {
  const bColor = bracketColor ?? colors.text.dim;
  if (spinner) {
    return React.createElement(
      Text,
      null,
      React.createElement(Text, { color: bColor }, '['),
      React.createElement(Text, { color: colors.status.info, bold: true }, spinner),
      React.createElement(Text, { color: bColor }, ']'),
    );
  }

  const char =
    status === 'done'
      ? '✓'
      : status === 'in_progress'
        ? '◐'
        : status === 'blocked' || status === 'cancelled'
          ? '✗'
          : ' ';

  const charColor = todoStatusColor(status, colors);

  return React.createElement(
    Text,
    null,
    React.createElement(Text, { color: bColor }, '['),
    React.createElement(Text, { color: charColor, bold: status !== 'todo' }, char),
    React.createElement(Text, { color: bColor }, ']'),
  );
};
